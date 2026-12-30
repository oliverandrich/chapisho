# SPDX-License-Identifier: AGPL-3.0-or-later
"""The studio's lists of received webmentions and of blocked sites.

mentions.py receives and checks them.
"""

from collections import Counter
from collections.abc import Iterable
from typing import NamedTuple

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Count
from django.http import HttpRequest, HttpResponse, HttpResponseBadRequest, QueryDict
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views.decorators.http import require_POST

from chapisho import page_cache
from chapisho.hosts import covering_hosts
from chapisho.lists import chosen, filtered, search_words, selected
from chapisho.mentions import is_shared
from chapisho.models import BlockedHost, Mention, MentionQuerySet, Site, containing_words
from chapisho.rights import Access, Right, site_view
from chapisho.studio import site_page
from chapisho.writing import entry_url

PER_PAGE = 50
Status = Mention.Status
# The pages with rows of mentions. The form of a row names its own.
BACK = {"site", "mentions", "decided_mentions"}
DECIDED = [(each.value, each.label) for each in (Status.SHOWN, Status.HIDDEN)]


class Row(NamedTuple):
    mention: Mention
    entry_url: str
    change_url: str
    # What a block of the site would name, or an empty string if nobody can block it.
    block_host: str
    # How many mentions the block would delete.
    block_count: int


def mention_rows(
    site: Site, mentions: Iterable[Mention], query: QueryDict | None = None
) -> list[Row]:
    """`query` holds the filters of the list, so that a decision leads back to them."""

    mentions = list(mentions)
    counts = counts_by_host(site) if mentions else Counter()
    rows = []
    for mention in mentions:
        change_url = reverse("change_mention", args=[site.slug, mention.pk], query=query)
        host = mention.person or blockable(mention.host)
        rows.append(
            Row(
                mention,
                entry_url("edit", mention.entry),
                change_url,
                host,
                counts[host],
            )
        )
    return rows


def blockable(host: str) -> str:
    """`host`, or an empty string if its block would shut out many people.

    Bridgy, for example, passes on whole networks.
    """

    return "" if is_shared(host) else host


def counts_by_host(site: Site) -> Counter[str]:
    """The number of checked mentions from each host and all hosts below it, and of each person."""

    found = Mention.objects.filter(site=site).checked().order_by()
    counts = Counter()
    for host, number in found.values_list("host").annotate(Count("pk")):
        for covering in covering_hosts(host):
            counts[covering] += number
    people = found.exclude(person="").values_list("person").annotate(Count("pk"))
    counts.update(dict(people))
    return counts


def block(site: Site, host: str) -> None:
    """Refuse a site, or a person on Mastodon."""

    found = Mention.objects.filter(site=site)
    found = found.filter(person=host) if host.startswith("@") else found.from_host(host)
    with page_cache.dropping_pages(found):
        BlockedHost.objects.get_or_create(site=site, host=host)
        found.delete()


@site_view(Right.EDIT_OTHERS)
@filtered
def mentions(request: HttpRequest, access: Access) -> HttpResponse:
    """What waits for an approval."""

    found = Mention.objects.filter(site=access.site)
    context = {
        "title": _("Reactions to check"),
        "back": "mentions",
        "is_waiting": True,
        "hides_status": True,
        # The template calls it only if nothing waits.
        "has_any": found.checked().exists,
    }
    return listing(request, access, found.waiting(), context)


@site_view(Right.EDIT_OTHERS)
@filtered
def decided_mentions(request: HttpRequest, access: Access) -> HttpResponse:
    """What somebody decided on, and what came from a site approved before."""

    found = Mention.objects.filter(site=access.site, status__in=dict(DECIDED)).outside_trash()
    if status := chosen(request, "status", dict(DECIDED)):
        found = found.filter(status=status)
    selects = [("status", _("Status"), status, [("", _("Every status")), *DECIDED])]
    context = {"title": _("Checked reactions"), "back": "decided_mentions"}
    return listing(request, access, found, context, selects)


def listing(
    request: HttpRequest,
    access: Access,
    found: MentionQuerySet,
    context: dict,
    selects: Iterable[tuple] = (),
) -> HttpResponse:
    query = search_words(request)
    found = found.containing(query)
    if kind := chosen(request, "kind", Mention.Kind.values):
        found = found.filter(kind=kind)
    if origin := chosen(request, "origin", Mention.Origin.values):
        found = found.filter(origin=origin)

    page = Paginator(found.with_entries(), PER_PAGE).get_page(request.GET.get("page"))
    kinds = ("kind", _("Kind"), kind, [("", _("Every kind")), *Mention.Kind.choices])
    origins = ("origin", _("Origin"), origin, [("", _("Every origin")), *Mention.Origin.choices])
    selects = [*selects, kinds, origins]
    context |= {
        "query": query,
        "selects": selects,
        "is_filtered": bool(query or any(select[2] for select in selects)),
        "page": page,
        "rows": mention_rows(access.site, page, request.GET),
        "selection_url": reverse("change_mentions", args=[access.site.slug], query=request.GET),
    }
    return site_page(request, access, "studio/mentions.html", context)


@site_view(Right.EDIT_OTHERS)
@require_POST
def change_mention(request: HttpRequest, access: Access, pk: int) -> HttpResponse:
    found = Mention.objects.filter(site=access.site).checked()
    mention = get_object_or_404(found, pk=pk)
    # A check may run at the same time, so only the status is written.
    same = Mention.objects.filter(pk=pk)

    with page_cache.dropping_pages(same):
        match request.POST.get("action"):
            # A hidden one without an address is empty, since its page no longer links here.
            case "show" if mention.url:
                same.update(status=Status.SHOWN)
                message = _("Readers see it now. New reactions from %(host)s appear at once.")
                # An approval says nothing about other people there. One of a favourite neither.
                is_reply = mention.kind == Mention.Kind.REPLY
                if not is_reply if mention.person else is_shared(mention.host):
                    message = _("Readers see it now.")
                messages.success(request, message % {"host": mention.person or mention.host})
            case "hide":
                same.update(status=Status.HIDDEN)
                messages.success(request, _("Hidden. Readers do not see it any more."))
            case "delete":
                same.discard()
                messages.success(request, _("Deleted."))
            case "block" if host := mention.person or blockable(mention.host):
                block(access.site, host)
                message = _(
                    "Blocked %(host)s. Earlier reactions are deleted, and new ones are refused."
                )
                messages.success(request, message % {"host": host})
            case _other:
                return HttpResponseBadRequest()

    return back_to_list(request, access)


@site_view(Right.EDIT_OTHERS)
@require_POST
def change_mentions(request: HttpRequest, access: Access) -> HttpResponse:
    """Decides on the selected mentions at once."""

    found = Mention.objects.filter(site=access.site, pk__in=selected(request)).checked()
    with page_cache.dropping_pages(found):
        match request.POST.get("action"):
            case "show":
                # One without an address is empty, since its page no longer links here.
                number = found.exclude(url="").update(status=Status.SHOWN)
                text = ngettext(
                    "Readers see %(number)s reaction now.",
                    "Readers see %(number)s reactions now.",
                    number,
                )
                if empty := found.filter(url="").count():
                    stays = ngettext(
                        "%(number)s webmention stays hidden, since its page no longer links here.",
                        "%(number)s webmentions stay hidden, since their pages no longer link"
                        " here.",
                        empty,
                    )
                    messages.error(request, stays % {"number": empty})
            case "hide":
                number = found.update(status=Status.HIDDEN)
                text = ngettext(
                    "%(number)s reaction is hidden.", "%(number)s reactions are hidden.", number
                )
            case "delete":
                number = found.discard()
                text = ngettext(
                    "%(number)s reaction is deleted.",
                    "%(number)s reactions are deleted.",
                    number,
                )
            case _other:
                return HttpResponseBadRequest()

    if number:
        messages.success(request, text % {"number": number})
    return back_to_list(request, access)


def back_to_list(request: HttpRequest, access: Access) -> HttpResponse:
    back = request.POST.get("back")
    name = back if back in BACK else "mentions"
    return redirect(reverse(name, args=[access.site.slug], query=request.GET))


@site_view(Right.EDIT_OTHERS)
@filtered
def blocked_hosts(request: HttpRequest, access: Access) -> HttpResponse:
    query = search_words(request)
    found = containing_words(BlockedHost.objects.filter(site=access.site), query, ["host"])
    page = Paginator(found, PER_PAGE).get_page(request.GET.get("page"))
    rows = [
        (block, reverse("lift_block", args=[access.site.slug, block.pk], query=request.GET))
        for block in page
    ]
    context = {
        "title": _("Blocked sites"),
        "query": query,
        "is_filtered": bool(query),
        "page": page,
        "rows": rows,
    }
    return site_page(request, access, "studio/blocked_hosts.html", context)


@site_view(Right.EDIT_OTHERS)
@require_POST
def lift_block(request: HttpRequest, access: Access, pk: int) -> HttpResponse:
    found = get_object_or_404(BlockedHost, site=access.site, pk=pk)
    found.delete()
    message = _("The blog accepts reactions from %(host)s again.")
    messages.success(request, message % {"host": found.host})
    return redirect(reverse("blocked_hosts", args=[access.site.slug], query=request.GET))
