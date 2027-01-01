# SPDX-License-Identifier: AGPL-3.0-or-later
"""The studio's overview of uploaded images. One in use cannot be deleted.

Images that the server fetched from other sites belong to their blocks, so nobody sees them here.

A post or page uses the images it shows now, and those that readers saw in an earlier version.
"""

from collections import defaultdict
from collections.abc import Collection
from datetime import datetime, timedelta
from typing import Any

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Exists, OuterRef, Q, QuerySet
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from django.utils.functional import Promise
from django.utils.html import format_html
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy, ngettext, pgettext
from django.views.decorators.http import require_http_methods, require_POST

from chapisho import images
from chapisho.folders import back_to_media, by_folder
from chapisho.forms import ImageForm
from chapisho.lists import chosen, filtered, search_words, selected
from chapisho.models import Entry, Image, ImageUse, Page, Post, Site, containing_words
from chapisho.rights import Access, Right, site_view
from chapisho.studio import site_page
from chapisho.writing import entry_url, trash_url

PER_PAGE = 48
# How the page shows the images. The first one is the default.
VIEWS = ("large", "small", "list")
# The key in the session for somebody's choice of a view.
VIEW_KEY = "media.view"
# containing_words() looks for every word in any of these.
SEARCHED = ["name", "alt", "credit"]
USES = [("used", gettext_lazy("Used images")), ("unused", gettext_lazy("Unused images"))]
# The settings pages that choose an image for the site, and what they use it for.
SITE_USES = {
    "look_settings": gettext_lazy("Settings of the theme"),
    "card_settings": gettext_lazy("Background of the preview images"),
}

# What a use is called, and where to change it if the person may.
type Use = tuple[str | Promise, str | None]


def in_use(site: Site) -> Q:
    """The condition for the images that an entry or the site itself uses."""

    used = ImageUse.objects.filter(image=OuterRef("pk"))
    return Q(Exists(used)) | Q(pk__in=shown_by_site(site).keys())


def use_counts(numbers: Collection[int]) -> dict[int, int]:
    """How many posts and pages use each of these images. The others are left out."""

    found = ImageUse.objects.filter(image__in=numbers).values("image")
    # Only one of the two is there in each row.
    number = Count("post", distinct=True) + Count("page", distinct=True)
    return dict(found.annotate(number=number).values_list("image", "number"))


def uses(image: Image, *places: str) -> list[Entry]:
    """The posts and pages that show the image, now or in a published version.

    With `places`, only those that show it there. The trash may give an entry back, which then
    needs its images.
    """

    rows = ImageUse.objects.filter(image=image)
    if places:
        rows = rows.filter(place__in=places)
    posts = Post.everything.filter(pk__in=rows.values("post"))
    pages = Page.everything.filter(pk__in=rows.values("page"))
    return [
        *posts.with_drafts().select_related("site"),
        *pages.with_drafts().select_related("site"),
    ]


def shown_by_site(site: Site) -> dict[int, list[str]]:
    """The images that the site itself uses, each with the pages of SITE_USES that choose it."""

    found = defaultdict(list)
    # Also those of a theme that the blog may show again. Only an image is stored as a number.
    for values in site.theme_settings.values():
        for value in values.values() if isinstance(values, dict) else ():
            if type(value) is int:
                found[value].append("look_settings")
    if site.uses_background and site.card_background_id:
        found[site.card_background_id].append("card_settings")
    return found


def may_edit_texts(access: Access, image: Image) -> bool:
    """Whether the account may change what the blog says about an image it may use.

    A text of a published image is public at once. So it needs the right to change each place
    where readers see the image, or will see it on a planned date.
    """

    if access.may(Right.EDIT_OTHERS):
        return True
    if image.pk in shown_by_site(access.site):
        return False
    return not any(
        entry.status == Entry.Status.PUBLISHED
        and entry.trashed_at is None
        and not access.may_edit(entry)
        for entry in uses(image, ImageUse.Place.PUBLIC)
    )


def shown_image(image: Image, number: int, on_site: dict[int, list[str]]) -> dict[str, Any]:
    return {
        "image": image,
        "picture": images.picture(image),
        "use_count": number + len(on_site.get(image.pk, [])),
    }


def named_uses(
    access: Access, image: Image, entries: list[Entry], on_site: dict[int, list[str]]
) -> dict[str, Any]:
    """The uses of an image by name. The title of somebody else's draft stays hidden."""

    by_site: list[Use] = []
    for page in on_site.get(image.pk, []):
        url = reverse(page, args=[access.site.slug]) if access.may(Right.CHANGE_SITE) else None
        by_site.append((SITE_USES[page], url))

    present = uses(image, ImageUse.Place.WORKING, ImageUse.Place.PUBLIC)
    links = [
        use_link(entry, is_present=entry in present) for entry in entries if access.may_edit(entry)
    ]
    return {"uses": by_site + links, "hidden_uses": len(entries) - len(links)}


def use_link(entry: Entry, *, is_present: bool) -> Use:
    if entry.trashed_at is None:
        if is_present:
            return entry.label, entry_url("edit", entry)
        label = _("%(entry)s (in a version)") % {"entry": entry.label}
        return label, entry_url("versions", entry)

    # Nobody can open an entry in the trash.
    label = _("%(entry)s (trash)") % {"entry": entry.label}
    return label, trash_url(entry.site)


def uploads(access: Access) -> QuerySet[Image]:
    return access.images().filter(is_fetched=False)


@site_view(Right.WRITE)
@filtered
def media(request: HttpRequest, access: Access) -> HttpResponse:
    site, query = access.site, search_words(request)
    found = containing_words(uploads(access), query, SEARCHED)
    if use := chosen(request, "use", dict(USES)):
        found = found.filter(in_use(site) if use == "used" else ~in_use(site))

    found, folder_context = by_folder(request, site, found)
    found = found.select_related("uploaded_by", "folder")
    page = Paginator(found, PER_PAGE).get_page(request.GET.get("page"))
    numbers, on_site = use_counts([image.pk for image in page]), shown_by_site(site)
    rows = [shown_image(image, numbers.get(image.pk, 0), on_site) for image in page]

    # The form with the search would drop the folder otherwise.
    folder = {"folder": folder_context["folder_key"]} if folder_context["folder_key"] else {}
    context = {
        "title": _("Media"),
        "page": page,
        "rows": rows,
        **folder_context,
        "kept": list(folder.items()),
        "reset_url": reverse("media", args=[site.slug], query=folder),
        "may_edit_others": access.may(Right.EDIT_OTHERS),
        "query": query,
        "selects": [("use", pgettext("filter", "Use"), use, [("", _("All images")), *USES])],
        "is_filtered": bool(query or use),
        "view": request.session.get(VIEW_KEY, VIEWS[0]),
        "view_url": reverse("media_view", args=[site.slug], query=request.GET),
        "move_url": reverse("move_images", args=[site.slug], query=request.GET),
        "selection_url": reverse("trash_images", args=[site.slug], query=request.GET),
    }
    return site_page(request, access, "studio/media.html", context)


@site_view(Right.WRITE)
@require_http_methods(["GET", "POST"])
def edit_image(request: HttpRequest, access: Access, pk: int) -> HttpResponse:
    """The name and the texts of an image, in a dialog or as a page.

    `assets/js/editor/details.mjs` asks for JSON, and gets the image once it is saved.
    """

    image = get_object_or_404(access.images().select_related("uploaded_by"), pk=pk)
    is_locked = not may_edit_texts(access, image)
    form = ImageForm(request.POST or None, instance=image, is_locked=is_locked)
    if form.is_valid():
        form.save()
        if request.get_preferred_type(["text/html", "application/json"]) == "application/json":
            return JsonResponse(images.block_data(images.picture(image)))

        messages.success(request, _("Saved."))
        return back_to_media(request, access)

    # Outside of the dialog, a link or a form replaces the whole body.
    is_in_dialog = not request.headers.get("HX-Target", "body").startswith("body")
    entries, on_site = uses(image), shown_by_site(access.site)
    context = {
        "form": form,
        "is_locked": is_locked,
        "is_in_dialog": is_in_dialog,
        "row": shown_image(image, len(entries), on_site),
        **named_uses(access, image, entries, on_site),
        "may_edit_others": access.may(Right.EDIT_OTHERS),
        "save_url": request.get_full_path(),
        "back_url": reverse("media", args=[access.site.slug], query=request.GET),
    }
    response = site_page(request, access, "studio/image.html", context)
    if form.errors and is_in_dialog:
        # The form expects the list. This keeps the dialog open.
        response["HX-Retarget"] = response["HX-Reselect"] = "#image-details"
        response["HX-Reswap"] = "outerHTML"
    return response


@transaction.atomic
def prune_fetched(site: Site) -> None:
    """Delete the fetched images of the site that nothing has shown for a day.

    Until then, an undo in the editor may bring one back.
    """

    now = timezone.now()
    fetched = Image.objects.filter(site=site, is_fetched=True)
    # The daily task may begin a little earlier than the day before.
    lapsed = fetched.filter(unused_since__lt=now - timedelta(hours=23))
    # writing.save() waits for the lock, as for trash_images(). So it comes before the search.
    due = set(lapsed.select_for_update().values_list("pk", flat=True))

    is_used = in_use(Site.objects.get(pk=site.pk))
    fetched.filter(is_used, unused_since__isnull=False).update(unused_since=None)
    unused = fetched.exclude(is_used)
    unused.filter(pk__in=due).delete()
    unused.filter(unused_since=None).update(unused_since=now)


@transaction.atomic
def delete_trashed(site: Site, limit: datetime) -> None:
    """Delete the images of the site that lie in the trash since before the limit."""

    lapsed = Image.objects.filter(site=site, trashed_at__lt=limit)
    # A text that is being saved may bring one back. So the lock comes first.
    due = set(lapsed.select_for_update().values_list("pk", flat=True))
    lapsed.filter(pk__in=due).exclude(in_use(Site.objects.get(pk=site.pk))).delete()


@site_view(Right.WRITE)
@require_POST
@transaction.atomic
def trash_images(request: HttpRequest, access: Access) -> HttpResponse:
    """Moves the selected images into the trash, except those that somebody has used meanwhile."""

    # writing.save() locks the images it adds, so no post can add one of these after the check.
    found = uploads(access).filter(pk__in=selected(request)).select_for_update(of=("self",))
    chosen_images = list(found)
    is_used = in_use(Site.objects.get(pk=access.site.pk))
    known = Image.objects.filter(pk__in=[image.pk for image in chosen_images])
    unused = list(known.exclude(is_used).values_list("pk", flat=True))
    Image.objects.filter(pk__in=unused).trash()

    if number := len(unused):
        text = ngettext(
            '{number} image is in the <a href="{url}">trash</a>.',
            '{number} images are in the <a href="{url}">trash</a>.',
            number,
        )
        messages.success(request, format_html(text, number=number, url=trash_url(access.site)))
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
    found = containing_words(uploads(access), query, SEARCHED)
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
def choose_view(request: HttpRequest, access: Access) -> HttpResponse:
    """Remembers how somebody wants to see the images until the person signs out."""

    view = request.POST.get("view")
    request.session[VIEW_KEY] = view if view in VIEWS else VIEWS[0]
    return back_to_media(request, access)
