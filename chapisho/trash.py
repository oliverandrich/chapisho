# SPDX-License-Identifier: AGPL-3.0-or-later
"""The studio's list of the posts and pages in the trash, and what people do with them there."""

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Value
from django.http import HttpRequest, HttpResponse, HttpResponseBadRequest
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views.decorators.http import require_POST

from chapisho.details import lock_site
from chapisho.lists import chosen, filtered, search_words, selected
from chapisho.models import Entry, Page, Post
from chapisho.publishing import changeable
from chapisho.rights import Access, Right, site_view
from chapisho.search import Search
from chapisho.studio import site_page
from chapisho.writing import PER_PAGE, entry_rows, trash_url

KINDS: dict[str, type[Entry]] = {"post": Post, "page": Page}


@site_view(Right.WRITE)
@filtered
def show_trash(request: HttpRequest, access: Access) -> HttpResponse:
    """Posts and pages in one list, those that came last first."""

    has_pages = access.may(Right.EDIT_OTHERS)
    kind = chosen(request, "kind", KINDS) if has_pages else ""
    query = search_words(request)
    search = Search(query, access.site.language)
    listed = {name: access.trashed(model) for name, model in KINDS.items() if kind in {"", name}}

    keys = [
        entries.filter(search.condition)
        .order_by()
        .annotate(model=Value(name))
        .values_list("trashed_at", "pk", "model")
        for name, entries in listed.items()
    ]
    found = keys[0].union(*keys[1:], all=True).order_by("-trashed_at", "-pk", "model")
    # Counting the entries apart from loading them would search all texts twice.
    page = Paginator(list(found), PER_PAGE).get_page(request.GET.get("page"))

    rows = {}
    for name, entries in listed.items():
        on_page = entries.filter(pk__in=[pk for _at, pk, model in page if model == name])
        shown = on_page.with_drafts().select_related("author", "site")
        for row in entry_rows(request, access, shown, search.passages(on_page)):
            rows[row.entry.pk, name] = row

    kinds = [("", _("Posts and pages")), ("post", _("Posts")), ("page", _("Pages"))]
    context = {
        "title": _("Trash"),
        "query": query,
        "selects": [("kind", _("Kind"), kind, kinds)] if has_pages else [],
        "is_filtered": bool(query or kind),
        "page": page,
        "rows": [rows[pk, model] for _at, pk, model in page if (pk, model) in rows],
        "kinds": Post.Kind,
        "shows_authors": has_pages,
        "days": Entry.TRASH_DAYS,
        "selection_url": reverse("change_trash", args=[access.site.slug], query=request.GET),
    }
    return site_page(request, access, "studio/trash.html", context)


@site_view(Right.WRITE)
@require_POST
@transaction.atomic
def change_trash(request: HttpRequest, access: Access) -> HttpResponse:
    """Brings the selected entries back, or deletes them for good."""

    action = request.POST.get("action")
    if action not in {"restore", "delete"}:
        return HttpResponseBadRequest("Unknown action.")

    lock_site(access)
    number = 0
    for name, model in KINDS.items():
        # A post and a page may have the same key, so the boxes name the kind too.
        entries = changeable(request, access, access.trashed(model), selected(request, f"{name}-"))
        number += len(entries)
        if action == "delete":
            model.everything.filter(pk__in=[entry.pk for entry in entries]).delete()
            continue

        for entry in entries:
            if entry.restore():
                text = _("“%(entry)s” has the address %(address)s now. The old one is taken.")
                messages.info(request, text % {"entry": entry, "address": entry.address})

    if number:
        if action == "delete":
            text = ngettext(
                "%(number)s entry is deleted.", "%(number)s entries are deleted.", number
            )
        else:
            text = ngettext("%(number)s entry is back.", "%(number)s entries are back.", number)
        messages.success(request, text % {"number": number})
    return redirect(trash_url(access.site, query=request.GET))
