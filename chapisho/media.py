# SPDX-License-Identifier: AGPL-3.0-or-later
"""The studio's overview of uploaded images. One in use cannot be deleted.

A post or page uses the images it shows now, and those that readers saw in an earlier version.
"""

from collections import defaultdict
from collections.abc import Collection
from typing import Any
from urllib.parse import urlencode

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Func, JSONField, Q
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy, ngettext, pgettext
from django.views.decorators.http import require_http_methods, require_POST

from chapisho import content, images, versions
from chapisho.folders import back_to_media, by_folder
from chapisho.forms import ImageForm
from chapisho.lists import chosen, filtered, search_words, selected, with_filters, with_query
from chapisho.models import Entry, Image, Page, Post, Site, containing_words
from chapisho.rights import Access, Right, site_view
from chapisho.studio import site_page
from chapisho.writing import TRASH, entry_url, list_url

PER_PAGE = 48
# The key in the session for somebody's choice of small tiles.
SMALL_TILES_KEY = "media.small_tiles"
# containing_words() looks for every word in any of these.
SEARCHED = ["name", "alt", "credit"]
USES = [("used", gettext_lazy("Used images")), ("unused", gettext_lazy("Unused images"))]


class ImageValues(Func):
    """Every value under the key `image`, one row each. PostgreSQL searches the stored content."""

    template = "jsonb_path_query(%(expressions)s, '$.root.children[*].**.image')"
    output_field = JSONField()


# The numbers of the images that may be in use, each with its entries.
type References = dict[int, set[tuple[type[Post | Page], int]]]


def references(site: Site) -> References:
    """Every number that a post or page of the site holds for an image.

    Nodes that show no image may hold one too. uses() reads the entries to be sure.
    """

    found: References = defaultdict(set)
    for model in (Post, Page):
        # The trash may give an entry back, which then needs its images.
        entries = model.everything.filter(site=site).order_by()
        for value in (
            ImageValues("content"),
            ImageValues("public_content"),
            "card_image",
            "cover__image",
            "public_cover__image",
        ):
            for number, pk in entries.values_list(value, "pk").iterator():
                if type(number) is int:
                    found[number].add((model, pk))

    for key, numbers in versions.kept_images(site).items():
        for number in numbers:
            found[number].add(key)
    return found


def shown_now(entry: Entry) -> set[int]:
    """The images in the working copy, in what readers see, and the preview image."""

    # A draft has no public content.
    readers = content.with_cover(entry.public_content or {}, entry.public_cover)
    card = {entry.card_image_id} if entry.card_image_id else set()
    return entry.image_ids | content.image_ids(readers) | card


def uses(
    site: Site, numbers: Collection[int], known: References | None = None
) -> dict[int, list[Entry]]:
    """The posts and pages that show each of these images, now or in a published version.

    `known` saves a second search if the caller has the references already.
    """

    found: dict[int, list[Entry]] = {number: [] for number in numbers}
    if not found:
        return found

    known = references(site) if known is None else known
    candidates = set().union(*(known.get(number, ()) for number in found))
    entries: list[Post | Page] = []
    for model in (Post, Page):
        keys = [pk for other, pk in candidates if other is model]
        entries += model.everything.select_related("site").in_bulk(keys).values()

    # After the entries: a save meanwhile moves an image from its entry into a version.
    kept = versions.kept_images(site)
    for entry in entries:
        shown = shown_now(entry) | kept.get((type(entry), entry.pk), set())
        for number in shown & found.keys():
            found[number].append(entry)
    return found


def shown_by_site(site: Site) -> set[int | None]:
    """The picture of the site, and the background of its preview images."""

    return {site.picture_id, site.card_background_id if site.uses_background else None}


def shown_image(
    access: Access, image: Image, entries: list[Entry], on_site: set[int | None]
) -> dict[str, Any]:
    """An image with its uses. The title of somebody else's draft stays hidden."""

    return {
        "image": image,
        "picture": images.picture(image),
        "is_used": bool(entries) or image.pk in on_site,
        "links": [use_link(entry, image) for entry in entries if access.may_edit(entry)],
    }


def use_link(entry: Entry, image: Image) -> tuple[str, str]:
    if entry.trashed_at is None:
        if image.pk in shown_now(entry):
            return entry.label, entry_url("edit", entry)
        label = _("%(entry)s (in a version)") % {"entry": entry.label}
        return label, entry_url("versions", entry)

    # Nobody can open an entry in the trash.
    label = _("%(entry)s (trash)") % {"entry": entry.label}
    return label, with_query(list_url(entry.site, type(entry)), f"status={TRASH}")


@site_view(Right.WRITE)
@filtered
def media(request: HttpRequest, access: Access) -> HttpResponse:
    site, query = access.site, search_words(request)
    found = containing_words(access.images(), query, SEARCHED)
    known, on_site = references(site), shown_by_site(site)
    if use := chosen(request, "use", dict(USES)):
        is_used = Q(pk__in=(known.keys() | on_site) - {None})
        found = found.filter(is_used if use == "used" else ~is_used)

    found, folder_context = by_folder(request, site, found)
    found = found.select_related("uploaded_by", "folder")
    page = Paginator(found, PER_PAGE).get_page(request.GET.get("page"))
    used = uses(site, {image.pk for image in page}, known)
    rows = [shown_image(access, image, used[image.pk], on_site) for image in page]

    # The form with the search would drop the folder otherwise.
    folder = {"folder": folder_context["folder_key"]} if folder_context["folder_key"] else {}
    context = {
        "title": _("Media"),
        "page": page,
        "rows": rows,
        **folder_context,
        "kept": list(folder.items()),
        "reset_url": with_query(request.path, urlencode(folder)),
        "may_edit_others": access.may(Right.EDIT_OTHERS),
        "query": query,
        "selects": [("use", pgettext("filter", "Use"), use, [("", _("All images")), *USES])],
        "is_filtered": bool(query or use),
        "has_small_tiles": request.session.get(SMALL_TILES_KEY, False),
        "tiles_url": with_filters(request, reverse("media_tiles", args=[site.slug])),
        "move_url": with_filters(request, reverse("move_images", args=[site.slug])),
        "selection_url": with_filters(request, reverse("delete_images", args=[site.slug])),
    }
    return site_page(request, access, "studio/media.html", context)


@site_view(Right.WRITE)
@require_http_methods(["GET", "POST"])
def edit_image(request: HttpRequest, access: Access, pk: int) -> HttpResponse:
    """The name and the texts of an image, in a dialog or as a page.

    `assets/js/editor/details.mjs` asks for JSON, and gets the image once it is saved.
    """

    image = get_object_or_404(access.images().select_related("uploaded_by"), pk=pk)
    form = ImageForm(request.POST or None, instance=image)
    if form.is_valid():
        form.save()
        if request.get_preferred_type(["text/html", "application/json"]) == "application/json":
            return JsonResponse(images.block_data(images.picture(image)))

        messages.success(request, _("Saved."))
        return back_to_media(request, access)

    # Outside of the dialog, a link or a form replaces the whole body.
    is_in_dialog = not request.headers.get("HX-Target", "body").startswith("body")
    context = {
        "form": form,
        "is_in_dialog": is_in_dialog,
        "row": shown_image(access, image, uses(access.site, [pk])[pk], shown_by_site(access.site)),
        "may_edit_others": access.may(Right.EDIT_OTHERS),
        "save_url": with_filters(request, request.path),
        "back_url": with_filters(request, reverse("media", args=[access.site.slug])),
    }
    response = site_page(request, access, "studio/image.html", context)
    if form.errors and is_in_dialog:
        # The form expects the list. This keeps the dialog open.
        response["HX-Retarget"] = response["HX-Reselect"] = "#image-details"
        response["HX-Reswap"] = "outerHTML"
    return response


@site_view(Right.WRITE)
@require_POST
@transaction.atomic
def delete_images(request: HttpRequest, access: Access) -> HttpResponse:
    """Deletes the selected images, except those that somebody has used meanwhile."""

    # writing.save() locks the images it adds, so no post can add one of these after the check.
    found = access.images().filter(pk__in=selected(request)).select_for_update(of=("self",))
    chosen_images = list(found)
    used = uses(access.site, {image.pk for image in chosen_images})
    on_site = shown_by_site(Site.objects.get(pk=access.site.pk))

    unused = [each for each in chosen_images if not used[each.pk] and each.pk not in on_site]
    Image.objects.filter(pk__in=[image.pk for image in unused]).delete()

    if number := len(unused):
        text = ngettext("%(number)s image is deleted.", "%(number)s images are deleted.", number)
        messages.success(request, text % {"number": number})
    if number := len(chosen_images) - len(unused):
        text = ngettext(
            "%(number)s image is in use and stays.",
            "%(number)s images are in use and stay.",
            number,
        )
        messages.error(request, text % {"number": number})
    return back_to_media(request, access)


@site_view(Right.WRITE)
def choose_images(request: HttpRequest, access: Access) -> HttpResponse:
    """The images that picker.mjs offers in the editor."""

    query = search_words(request)
    found = containing_words(access.images(), query, SEARCHED)
    found, context = by_folder(request, access.site, found)
    page = Paginator(found, PER_PAGE).get_page(request.GET.get("page"))
    context |= {
        "page": page,
        "rows": [{"image": image, "picture": images.picture(image)} for image in page],
        "is_searched": bool(query),
    }
    return render(request, "studio/_picker_images.html", context)


@site_view(Right.WRITE)
@require_POST
def choose_tiles(request: HttpRequest, access: Access) -> HttpResponse:
    """Remembers the size of the tiles until the person signs out."""

    request.session[SMALL_TILES_KEY] = request.POST.get("tiles") == "small"
    return back_to_media(request, access)
