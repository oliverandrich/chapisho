# SPDX-License-Identifier: AGPL-3.0-or-later
"""The studio's lists of received webmentions. mentions.py receives and checks them."""

from collections.abc import Iterable
from typing import NamedTuple

from django.contrib import messages
from django.core.paginator import Paginator
from django.http import HttpRequest, HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from chapisho.lists import chosen, filtered, search_words, with_filters, with_query
from chapisho.mentions import is_shared
from chapisho.models import Mention, MentionQuerySet, Site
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


def mention_rows(site: Site, mentions: Iterable[Mention], query: str = "") -> list[Row]:
    """`query` holds the filters of the list, so that a decision leads back to them."""

    rows = []
    for mention in mentions:
        change_url = reverse("change_mention", args=[site.slug, mention.pk])
        rows.append(Row(mention, entry_url("edit", mention.entry), with_query(change_url, query)))
    return rows


@site_view(Right.EDIT_OTHERS)
@filtered
def mentions(request: HttpRequest, access: Access) -> HttpResponse:
    """What waits for an approval."""

    found = Mention.objects.filter(site=access.site)
    context = {
        "title": _("Webmentions to check"),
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

    found = Mention.objects.filter(site=access.site, status__in=dict(DECIDED))
    if status := chosen(request, "status", dict(DECIDED)):
        found = found.filter(status=status)
    selects = [("status", _("Status"), status, [("", _("Every status")), *DECIDED])]
    context = {"title": _("Checked webmentions"), "back": "decided_mentions"}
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

    page = Paginator(found.with_entries(), PER_PAGE).get_page(request.GET.get("page"))
    kinds = ("kind", _("Kind"), kind, [("", _("Every kind")), *Mention.Kind.choices])
    selects = [*selects, kinds]
    context |= {
        "query": query,
        "selects": selects,
        "is_filtered": bool(query or any(select[2] for select in selects)),
        "page": page,
        "rows": mention_rows(access.site, page, request.GET.urlencode()),
    }
    return site_page(request, access, "studio/mentions.html", context)


@site_view(Right.EDIT_OTHERS)
@require_POST
def change_mention(request: HttpRequest, access: Access, pk: int) -> HttpResponse:
    found = Mention.objects.filter(site=access.site).checked()
    mention = get_object_or_404(found, pk=pk)
    # A check may run at the same time, so only the status is written.
    same = Mention.objects.filter(pk=pk)

    match request.POST.get("action"):
        # A hidden one without an address is empty, since its page no longer links here.
        case "show" if mention.url:
            same.update(status=Status.SHOWN)
            message = _("Readers see it now. New mentions from %(host)s appear at once.")
            if is_shared(mention.host):
                message = _("Readers see it now.")
            messages.success(request, message % {"host": mention.host})
        case "hide":
            same.update(status=Status.HIDDEN)
            messages.success(request, _("Hidden. Readers do not see it any more."))
        case "delete":
            same.delete()
            messages.success(request, _("Deleted."))
        case _other:
            return HttpResponseBadRequest()

    back = request.POST.get("back")
    name = back if back in BACK else "mentions"
    return redirect(with_filters(request, reverse(name, args=[access.site.slug])))
