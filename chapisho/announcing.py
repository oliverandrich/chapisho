# SPDX-License-Identifier: AGPL-3.0-or-later
"""Webmentions that a blog sends to the pages its posts and pages link to.

A schedule compares what readers see with what was sent. No request does this, since nothing
runs at the moment when a planned post appears. A link that was removed and a post that was
withdrawn are sent once more, so that the other site can delete its mention.
"""

import re
from collections.abc import Iterable
from datetime import timedelta
from email.message import Message
from http import HTTPStatus

from django.db import transaction
from django.db.models import F, Q
from django.tasks import task
from django.utils import timezone

from chapisho import blog, content, outbound
from chapisho.mentions import PAGE_TYPES, find_target, host_of, is_usable
from chapisho.microformats import Element, base_of, join, parse
from chapisho.models import Domain, Entry, EntryQuerySet, Page, Post, SentMention
from chapisho.studio import blog_url

# Of one entry.
MAX_TARGETS = 100
# In one run of the schedule.
MAX_ENTRIES = 100
MAX_MESSAGES = 200
# Before each repetition. After the last one the other site gets no more messages.
WAITS = (timedelta(hours=1), timedelta(hours=6), timedelta(hours=24))
# One address and its parameters in a Link header.
HEADER_LINK = re.compile(r'<([^<>]*)>((?:[^<>,"]|"[^"]*")*)')
RELATIONS = re.compile(r';\s*rel\s*=\s*(?:"([^"]*)"|([^\s;,"]+))', re.IGNORECASE)


@task(priority=-10)
def announce_links() -> None:
    """Find what changed for readers since the last run, and send what is due."""

    for model in (Post, Page):
        changed = open_entries(model).filter(site__domains__is_primary=True)
        changed = changed.exclude(announced_at=F("public_updated_at"))
        for pk in changed.order_by("public_updated_at").values_list("pk", flat=True)[:MAX_ENTRIES]:
            note_links(model, pk)
    note_withdrawals()

    now = timezone.now()
    due = SentMention.objects.filter(due_at__lte=now).order_by("due_at")
    for pk, tries in due.values_list("pk", "tries")[:MAX_MESSAGES]:
        # The next repetition, unless the task ends this one before.
        repeated = now + WAITS[tries] if tries < len(WAITS) else None
        SentMention.objects.filter(pk=pk).update(due_at=repeated, tries=F("tries") + 1)
        send_mention.enqueue(pk)


def open_entries(model: type[Post] | type[Page]) -> EntryQuerySet:
    """What everybody can read. Other sites cannot open those of a blog with a password."""

    return model.objects.all().public().filter(site__password="")


@transaction.atomic
def note_links(model: type[Post] | type[Page], pk: int) -> None:
    """Plan a message to each page that the entry links to or linked to before."""

    found = open_entries(model).select_for_update(of=("self",), skip_locked=True)
    entry = found.select_related("site").filter(pk=pk).first()
    source = blog_url(entry.site, blog.entry_path(entry)) if entry else None
    if entry is None or source is None:
        return

    field = str(model._meta.model_name)
    targets = foreign_links(entry)
    now = timezone.now()
    before = SentMention.objects.filter(**{field: entry})
    gone = before.exclude(target__in=targets)
    gone.update(is_linked=False, is_withdrawn=False, due_at=now, tries=0)
    known = before.filter(target__in=targets)
    known.update(is_linked=True, is_withdrawn=False, due_at=now, tries=0)

    # The other sites know the entry by the address it had then, which mostly still leads to it.
    for old in set(before.values_list("source", flat=True)) - {source}:
        if find_target(entry.site, old) != entry:
            before.filter(source=old).update(source=source)

    names = set(known.values_list("target", flat=True))
    new = [target for target in targets if target not in names]
    room = max(MAX_TARGETS - len(names), 0)
    # The page that the post answers comes first, and always gets its message.
    if isinstance(entry, Post) and entry.reference in new[:1]:
        room = max(room, 1)
    SentMention.objects.bulk_create(
        SentMention(site=entry.site, source=source, target=target, due_at=now, **{field: entry})
        for target in new[:room]
    )
    model.objects.filter(pk=pk).update(announced_at=F("public_updated_at"))


def note_withdrawals() -> None:
    """Plan a message about each entry that readers saw and no longer see."""

    visible = Q(post__in=open_entries(Post)) | Q(page__in=open_entries(Page))
    sent = SentMention.objects.filter(is_withdrawn=False).exclude(visible)
    # Once the blog loses its password, note_links() tells the other sites again.
    for model in (Post, Page):
        numbers = sent.values(str(model._meta.model_name))
        model.everything.filter(pk__in=numbers).update(announced_at=None)
    sent.update(is_withdrawn=True, due_at=timezone.now(), tries=0)


def foreign_links(entry: Entry) -> list[str]:
    """The pages of other sites that the entry refers or links to, each once."""

    own = set(Domain.objects.filter(site=entry.site).values_list("host", flat=True))
    first = [entry.reference] if isinstance(entry, Post) and entry.reference else []
    links = dict.fromkeys([*first, *content.links(entry.public_content)])
    return [url for url in links if is_usable(url) and host_of(url) and host_of(url) not in own]


@task(priority=-10)
def send_mention(pk: int) -> None:
    """Tell one page about the link. The schedule repeats this if the other site is down."""

    mention = SentMention.objects.filter(pk=pk).first()
    if mention is None:
        return

    # A change meanwhile sets a new date, and with it another message.
    same = SentMention.objects.filter(pk=pk, due_at=mention.due_at)
    try:
        endpoint = find_endpoint(mention.target)
        if endpoint:
            data = {"source": mention.source, "target": mention.target}
            answer = outbound.request(endpoint, data=data, is_cut=True)
            if is_busy(answer):
                return
    except outbound.FAILURES:
        return

    # Only a withdrawn entry is remembered without a link: its address answers with 410.
    same.filter(is_linked=False, is_withdrawn=False).delete()
    same.update(due_at=None)


def is_busy(answer: outbound.Answer) -> bool:
    return answer.status == HTTPStatus.TOO_MANY_REQUESTS or answer.status >= 500


def find_endpoint(target: str) -> str | None:
    """Where the page at `target` takes webmentions, from its headers or its HTML."""

    # A long page or file names the endpoint at its start.
    answer = outbound.request(target, accept="text/html", is_cut=True)
    if is_busy(answer):
        raise OSError("The page is not available.")

    # An empty address means the page itself.
    address = from_headers(answer.headers)
    if address is not None:
        return join(answer.url, address)
    if answer.headers.get_content_type() not in PAGE_TYPES:
        return None

    page = parse(answer.body, answer.headers)
    elements = [each for each in page.walk() if isinstance(each, Element)]
    address = from_elements(elements)
    return None if address is None else join(base_of(elements, answer.url), address)


def from_headers(headers: Message) -> str | None:
    for header in headers.get_all("Link", []):
        for link in HEADER_LINK.finditer(header):
            relations = RELATIONS.search(link[2])
            if relations and "webmention" in (relations[1] or relations[2]).lower().split():
                return outbound.as_utf8(link[1].strip())
    return None


def from_elements(elements: Iterable[Element]) -> str | None:
    for element in elements:
        relations = element.attributes.get("rel", "").lower().split()
        if element.name in {"a", "link"} and "webmention" in relations:
            if "href" in element.attributes:
                return element.attributes["href"].strip()
    return None
