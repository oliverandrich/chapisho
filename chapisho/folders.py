# SPDX-License-Identifier: AGPL-3.0-or-later
"""The folders of the media page. A site has one level of them, which its whole team sees."""

from django.contrib import messages
from django.db import transaction
from django.db.models import Count, QuerySet
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views.decorators.http import require_POST

from chapisho.forms import FolderForm
from chapisho.lists import chosen, selected
from chapisho.models import Folder, Image, Site, called, clean_name
from chapisho.rights import Access, Right, site_view


def by_folder(request: HttpRequest, site: Site, found: QuerySet[Image]) -> tuple[QuerySet, dict]:
    """The images in the folder that the address names, and the context for _folders.html."""

    folders = Folder.objects.filter(site=site)
    by_key = {str(folder.pk): folder for folder in folders}
    # What a search finds in each folder, whichever of them is open.
    counts = dict(found.order_by().values_list("folder").annotate(Count("pk")))

    row = [("", _("All"), sum(counts.values()))]
    row += [(key, folder.name, counts.get(folder.pk, 0)) for key, folder in by_key.items()]
    if folders:
        row.append(("none", _("No folder"), counts.get(None, 0)))

    if key := chosen(request, "folder", {"none", *by_key}):
        found = found.filter(folder=by_key.get(key))
    context = {
        "folders": folders,
        "folder_row": row,
        "folder_key": key,
        "folder": by_key.get(key),
    }
    return found, context


def back_to_media(request: HttpRequest, access: Access) -> HttpResponse:
    """A redirect to the media page as the person left it."""

    return redirect(reverse("media", args=[access.site.slug], query=request.GET))


def open_folder(access: Access, folder: Folder | None = None) -> HttpResponse:
    """A redirect to the media page, showing this folder or all images."""

    query = {"folder": folder.pk} if folder else None
    return redirect(reverse("media", args=[access.site.slug], query=query))


def saved(request: HttpRequest, folder: Folder) -> bool:
    """Gives the folder the name from the form, or tells what is wrong with it."""

    form = FolderForm(request.POST, instance=folder)
    if form.is_valid():
        form.save()
        return True

    messages.error(request, " ".join(map(str, form.errors["name"])))
    return False


@site_view(Right.WRITE)
@require_POST
@transaction.atomic
def create_folder(request: HttpRequest, access: Access) -> HttpResponse:
    # Two requests with the same name wait for each other, here and below.
    Site.objects.select_for_update(no_key=True).get(pk=access.site.pk)
    folder = Folder(site=access.site)
    return open_folder(access, folder if saved(request, folder) else None)


@site_view(Right.EDIT_OTHERS)
@require_POST
@transaction.atomic
def rename_folder(request: HttpRequest, access: Access, pk: int) -> HttpResponse:
    Site.objects.select_for_update(no_key=True).get(pk=access.site.pk)
    folder = get_object_or_404(Folder, site=access.site, pk=pk)
    if saved(request, folder):
        messages.success(request, _("Saved."))
    return open_folder(access, folder)


@site_view(Right.EDIT_OTHERS)
@require_POST
@transaction.atomic
def delete_folder(request: HttpRequest, access: Access, pk: int) -> HttpResponse:
    """Deletes the folder alone. Its images are in no folder then."""

    Site.objects.select_for_update(no_key=True).get(pk=access.site.pk)
    get_object_or_404(Folder, site=access.site, pk=pk).delete()
    messages.success(request, _("Deleted."))
    return open_folder(access)


@site_view(Right.WRITE)
@require_POST
@transaction.atomic
def move_images(request: HttpRequest, access: Access) -> HttpResponse:
    """Puts the selected images into a folder, into a new one or into none."""

    # Nobody can delete the folder, or create one with the same name, before the images are in it.
    Site.objects.select_for_update(no_key=True).get(pk=access.site.pk)
    folders = Folder.objects.filter(site=access.site)
    back = back_to_media(request, access)

    match request.POST.get("folder", ""):
        case "none":
            folder = None
        case "new":
            name = clean_name(request.POST.get("name", "").replace("\0", ""))
            folder = called(folders, name).first() or Folder(site=access.site)
            if folder.pk is None and not saved(request, folder):
                return back
        case key:
            folder = get_object_or_404(folders, pk=int(key) if key.isdecimal() else 0)

    number = access.images().filter(pk__in=selected(request)).update(folder=folder)
    if folder:
        text = ngettext(
            "%(number)s image is moved to “%(folder)s”.",
            "%(number)s images are moved to “%(folder)s”.",
            number,
        )
    else:
        text = ngettext(
            "%(number)s image is in no folder now.",
            "%(number)s images are in no folder now.",
            number,
        )
    messages.success(request, text % {"number": number, "folder": folder})
    return back
