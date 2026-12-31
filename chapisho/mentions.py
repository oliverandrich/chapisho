# SPDX-License-Identifier: AGPL-3.0-or-later
"""Webmentions that a blog receives. See https://www.w3.org/TR/webmention/.

Another site tells that its page `source` links to an entry, `target`. A task visits the page,
since anybody can claim that. What it finds waits for an approval, unless the site trusts the host.
"""

from functools import cache
from http import HTTPStatus
from urllib.parse import unquote, urldefrag, urlsplit

from django.db.models import Q, QuerySet
from django.http import HttpResponse
from django.tasks import task
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from chapisho import addresses, content, outbound, page_cache
from chapisho.hosts import covering_hosts, normalize_host
from chapisho.microformats import MAX_URL, Description, describe
from chapisho.middleware import SiteRequest, find_domain
from chapisho.models import BlockedHost, Domain, Entry, HourlyCount, Mention, Post, Site

# Each message makes the server visit a page that a stranger chose. A limit for each source host
# would let anybody lock a host out, since the sender is not known.
PER_SITE_AND_HOUR = 200
# The worker does nothing else meanwhile.
SECONDS = 5
# Many people publish there, so the approval of one says nothing about the others.
SHARED_HOSTS = ("brid.gy", "medium.com", "telegra.ph")
PAGE_TYPES = {"text/html", "application/xhtml+xml"}
# Of different addresses of the blog on one page.
MAX_LOOKUPS = 100


def host_of(address: str) -> str:
    """The host of an http address, or an empty string for anything else."""

    try:
        parts = urlsplit(address)
        host = normalize_host(parts.hostname or "")
    except ValueError:
        return ""
    return host if parts.scheme in {"http", "https"} and len(host) <= 253 else ""


def is_shared(host: str) -> bool:
    return not set(SHARED_HOSTS).isdisjoint(covering_hosts(host))


def is_blocked(site: Site, *hosts: str) -> bool:
    covering = {each for host in hosts for each in covering_hosts(host)}
    return BlockedHost.objects.filter(site=site, host__in=covering).exists()


def is_usable(address: str) -> bool:
    # In bytes, since the index over the sources holds no longer ones.
    return not content.UNSTORABLE.search(address) and len(address.encode()) <= MAX_URL


def find_target(site: Site, target: str) -> Entry | None:
    """The public entry of `site` at the address `target`."""

    domain = find_domain(host_of(target))
    if domain is None or domain.site_id != site.pk:
        return None

    address = unquote(urlsplit(target).path).strip("/")
    if not address:
        return addresses.start_page(site)
    return addresses.find_entry(site, address) if is_usable(address) else None


@csrf_exempt
@require_POST
def receive(request: SiteRequest) -> HttpResponse:
    site = request.current_site
    source, target = (request.POST.get(name, "").strip() for name in ("source", "target"))
    if not (is_usable(source) and is_usable(target)):
        return refused("The addresses are too long or hold invalid characters.")

    host = host_of(source)
    if not host:
        return refused("The source is no address of a web page.")
    domain = find_domain(host)
    if domain and domain.site_id == site.pk:
        return refused("The source belongs to this blog.")

    if is_blocked(site, host):
        return refused("This blog accepts no webmentions from the source.")

    entry = find_target(site, target)
    if entry is None:
        return refused("The target is no post or page of this blog.")

    if not HourlyCount.admits(f"mentions of {site.pk}", PER_SITE_AND_HOUR):
        return answered("Too many webmentions. Try again later.", HTTPStatus.TOO_MANY_REQUESTS)

    field = "post" if isinstance(entry, Post) else "page"
    mention, _created = Mention.objects.update_or_create(
        site=site,
        source=urldefrag(source).url,
        **{field: entry},
        defaults={"requested_at": timezone.now()},
        create_defaults={"requested_at": timezone.now(), "target": target, "host": host},
    )
    check_mention.enqueue(mention.pk)
    return answered("Thank you. The link will be checked.", HTTPStatus.ACCEPTED)


def answered(message: str, status: HTTPStatus) -> HttpResponse:
    return HttpResponse(f"{message}\n", status=status, content_type="text/plain")


def refused(message: str) -> HttpResponse:
    return answered(message, HTTPStatus.BAD_REQUEST)


# Below all other tasks, since strangers decide how many there are and how long each one takes.
@task(priority=-20)
def check_mention(pk: int) -> None:
    """Visit the page and keep what it says, or delete the mention if its link is gone.

    One check answers every message that came before it. If another one comes meanwhile, the page
    may have changed, so this check writes nothing and the task of that message decides.

    Nobody can link to an entry in the trash, so its mentions wait for the restoration. Then
    prune_unchecked_mentions() repeats their checks.
    """

    kept = Mention.objects.filter(pk=pk).outside_trash()
    mention = kept.select_related("site", "post", "page").first()
    if mention is None or mention.requested_at is None:
        return

    same = kept.filter(requested_at=mention.requested_at)
    try:
        answer = outbound.request(mention.source, accept="text/html", seconds=SECONDS)
    except outbound.FAILURES:
        answer = None
    is_gone = answer and answer.status in {HTTPStatus.NOT_FOUND, HTTPStatus.GONE}
    if answer is None or (answer.status != HTTPStatus.OK and not is_gone):
        # The other site may only be down, so a mention that was checked before stays.
        same.filter(status=Mention.Status.NEW).delete()
        same.update(requested_at=None)
        return

    host = host_of(answer.url)
    # Somebody may have blocked the source after its message came.
    if is_blocked(mention.site, host_of(mention.source), host):
        with page_cache.dropping_pages(same):
            same.delete()
        return

    found = None if is_gone else read(answer, mention)
    if found is None:
        with page_cache.dropping_pages(same):
            remove(same)
        return

    if mention.status == Mention.Status.NEW and is_copy(mention, found, host):
        same.delete()
        return

    values = {name: getattr(found, name) for name in Description.__dataclass_fields__}
    with page_cache.dropping_pages(same):
        if trusts(mention.site, host):
            same.filter(status=Mention.Status.NEW).update(status=Mention.Status.SHOWN)
        else:
            # The approval was for the host that answered then, which may redirect elsewhere now.
            moved = Q(status=Mention.Status.SHOWN) & ~Q(host=host)
            unapproved = Q(status=Mention.Status.NEW) | moved
            same.filter(unapproved).update(status=Mention.Status.WAITING)
        same.update(**values, host=host, checked_at=timezone.now(), requested_at=None)


def remove(same: QuerySet[Mention]) -> None:
    """Delete the mention. A hidden one leaves its address, so that it cannot come back visible."""

    same.exclude(status=Mention.Status.HIDDEN).delete()
    empty = dict.fromkeys(("url", "author_name", "author_url", "title", "text"), "")
    same.update(**empty, published_at=None, requested_at=None)


def read(answer: outbound.Answer, mention: Mention) -> Description | None:
    if answer.headers.get_content_type() not in PAGE_TYPES or not is_usable(answer.url):
        return None

    # A redirect may lead to the blog itself, whose pages link to themselves.
    hosts = set(Domain.objects.filter(site=mention.site).values_list("host", flat=True))
    host = host_of(answer.url)
    if not host or host in hosts:
        return None

    lookups = 0

    # Any address of the entry counts. The one in the message comes from a stranger, who could
    # otherwise remove a mention by sending another address of the same entry.
    @cache
    def is_target(address: str) -> bool:
        nonlocal lookups
        if host_of(address) not in hosts or lookups >= MAX_LOOKUPS:
            return False
        lookups += 1
        return find_target(mention.site, address) == mention.entry

    return describe(
        answer.body, answer.headers, answer.url, lambda address: is_target(urldefrag(address).url)
    )


def is_copy(mention: Mention, found: Description, host: str) -> bool:
    """Whether the entry has this mention already, from another address of the same page."""

    others = Mention.objects.filter(post=mention.post_id, page=mention.page_id, host=host)
    others = others.exclude(pk=mention.pk).exclude(status=Mention.Status.NEW)
    others = others.filter(
        kind=found.kind, author_name=found.author_name, title=found.title, text=found.text
    )
    # Without a text, such as for likes, two people may look the same.
    return (others if found.text else others.filter(url=found.url)).exists()


def trusts(site: Site, host: str) -> bool:
    """Whether the site shows a mention from `host`, which somebody approved."""

    shown = Mention.objects.filter(
        site=site, host=host, status=Mention.Status.SHOWN, origin=Mention.Origin.WEBMENTION
    )
    return not is_shared(host) and shown.exists()
