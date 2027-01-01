# SPDX-License-Identifier: AGPL-3.0-or-later
"""The studio's list of the posts, pages and images in the trash, and what to do with them."""

from typing import NamedTuple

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

from chapisho import images
from chapisho.content import Picture
from chapisho.details import lock_site
from chapisho.lists import chosen, filtered, search_words, selected
from chapisho.media import SEARCHED
from chapisho.models import (
    Entry,
    EntryQuerySet,
    Image,
    Page,
    Post,
    Trashable,
    TrashQuerySet,
    User,
    containing_words,
)
from chapisho.publishing import changeable
from chapisho.rights import Access, Right, site_view
from chapisho.search import Search
from chapisho.studio import site_page
from chapisho.writing import PER_PAGE, entry_rows, trash_url


def in_trash(access: Access) -> dict[str, TrashQuerySet]:
    """What the account sees in the trash, by kind."""

    found = {"post": access.trashed(Post)}
    if access.may(Right.EDIT_OTHERS):
        found["page"] = access.trashed(Page)
    return found | {"image": access.images_with_trash().trashed()}


class TrashRow(NamedTuple):
    """A post, a page or an image in the list."""

    item: Entry | Image
    # What its box sends. It names the kind, since each table counts for itself.
    key: str
    kind: str
    label: str
    thumbnail: Picture | None
    # Who wrote or uploaded it.
    person: User | None
    # The status that a restoration brings back. Empty for an image.
    state: str
    may_edit: bool
    passage: list[str]


def rows_of(
    request: HttpRequest, access: Access, name: str, found: TrashQuerySet, search: Search
) -> dict[int, TrashRow]:
    """The rows of one kind by their primary key."""

    if not isinstance(found, EntryQuerySet):
        return {
            image.pk: TrashRow(
                item=image,
                key=f"image-{image.pk}",
                kind=_("Image"),
                label=str(image),
                thumbnail=images.picture(image),
                person=image.uploaded_by,
                state="",
                may_edit=True,
                passage=[],
            )
            for image in found.select_related("uploaded_by")
        }

    shown = found.with_drafts().select_related("author", "site")
    return {
        row.entry.pk: TrashRow(
            item=row.entry,
            key=f"{name}-{row.entry.pk}",
            kind=_("Post") if name == "post" else _("Page"),
            label=row.label,
            thumbnail=row.thumbnail,
            person=row.entry.author,
            state=row.entry.state,
            may_edit=row.may_edit,
            passage=row.passage,
        )
        for row in entry_rows(request, access, shown, search.passages(found))
    }


@site_view(Right.WRITE)
@filtered
def show_trash(request: HttpRequest, access: Access) -> HttpResponse:
    """Posts, pages and images in one list, those that came last first."""

    listed = in_trash(access)
    kind = chosen(request, "kind", listed)
    names = {"post": _("Posts"), "page": _("Pages"), "image": _("Images")}
    kinds = [("", _("Every kind")), *((name, names[name]) for name in listed)]
    if kind:
        listed = {kind: listed[kind]}

    query = search_words(request)
    search = Search(query, access.site.language)
    keys = []
    for name, items in listed.items():
        if isinstance(items, EntryQuerySet):
            fitting = items.filter(search.condition)
        else:
            fitting = containing_words(items, query, SEARCHED)
        fitting = fitting.order_by().annotate(model=Value(name))
        keys.append(fitting.values_list("trashed_at", "pk", "model"))
    found = keys[0].union(*keys[1:], all=True).order_by("-trashed_at", "-pk", "model")
    # Counting the entries apart from loading them would search all texts twice.
    page = Paginator(list(found), PER_PAGE).get_page(request.GET.get("page"))

    rows = {}
    for name, items in listed.items():
        on_page = items.filter(pk__in=[pk for _at, pk, model in page if model == name])
        rows[name] = rows_of(request, access, name, on_page, search)

    context = {
        "title": _("Trash"),
        "query": query,
        "selects": [("kind", _("Kind"), kind, kinds)],
        "is_filtered": bool(query or kind),
        "page": page,
        "rows": [rows[model][pk] for _at, pk, model in page if pk in rows[model]],
        "has_images": bool(rows.get("image")),
        "kinds": Post.Kind,
        "shows_authors": access.may(Right.EDIT_OTHERS),
        "days": Trashable.TRASH_DAYS,
        "selection_url": reverse("change_trash", args=[access.site.slug], query=request.GET),
    }
    return site_page(request, access, "studio/trash.html", context)


@site_view(Right.WRITE)
@require_POST
@transaction.atomic
def change_trash(request: HttpRequest, access: Access) -> HttpResponse:
    """Brings the selected entries and images back, or deletes them for good."""

    action = request.POST.get("action")
    if action not in {"restore", "delete"}:
        return HttpResponseBadRequest("Unknown action.")

    lock_site(access)
    number = 0
    for name, listed in in_trash(access).items():
        keys = selected(request, f"{name}-")
        if isinstance(listed, EntryQuerySet):
            items = changeable(request, access, listed, keys)
        else:
            # writing.save() may bring one back meanwhile.
            items = list(listed.filter(pk__in=keys).select_for_update(of=("self",)))
        number += len(items)

        same = listed.filter(pk__in=[item.pk for item in items])
        if action == "delete":
            same.delete()
        elif name == "image":
            same.update(trashed_at=None)
        else:
            for entry in items:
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
