# SPDX-License-Identifier: AGPL-3.0-or-later
"""The studio's overview of uploaded images. One that a post or page shows cannot be deleted."""

from collections.abc import Collection
from urllib.parse import urlencode

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Func, JSONField, Q
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from chapisho import content, images
from chapisho.models import Entry, Page, Post, Site
from chapisho.rights import Access, Right, site_view
from chapisho.studio import site_page
from chapisho.writing import entry_url

PER_PAGE = 48


class ImageValues(Func):
    """Every value under the key `image`, one row each. PostgreSQL searches the stored content."""

    template = "jsonb_path_query(%(expressions)s, '$.root.children[*].**.image')"
    output_field = JSONField()


def uses(site: Site, numbers: Collection[int]) -> dict[int, list[Entry]]:
    """The posts and pages that show each of these images, in the working copy or to readers."""

    found: dict[int, list[Entry]] = {number: [] for number in numbers}
    for model in (Post, Page):
        entries = model.objects.filter(site=site)
        candidates = set()
        for field in ("content", "public_content"):
            rows = entries.annotate(value=ImageValues(field)).values_list("value", "pk").order_by()
            # Nodes that show no image may hold anything under this key.
            candidates.update(pk for value, pk in rows if type(value) is int and value in found)

        outside = Q(card_image__in=found) | Q(cover__image__in=found)
        outside |= Q(public_cover__image__in=found)
        candidates.update(entries.filter(outside).values_list("pk", flat=True))

        for entry in entries.select_related("site").in_bulk(candidates).values():
            # A draft has no public content.
            readers = content.with_cover(entry.public_content or {}, entry.public_cover)
            shown = entry.image_ids | content.image_ids(readers) | {entry.card_image_id}
            for number in shown & found.keys():
                found[number].append(entry)
    return found


@site_view(Right.WRITE)
def media(request: HttpRequest, access: Access) -> HttpResponse:
    found = access.images().select_related("uploaded_by")
    page = Paginator(found, PER_PAGE).get_page(request.GET.get("page"))
    used = uses(access.site, {image.pk for image in page})

    site = access.site
    shown_by_site = {site.picture_id, site.card_background_id if site.uses_background else None}
    rows = []
    for image in page:
        entries = used[image.pk]
        # The title of somebody else's draft stays hidden.
        links = [
            (entry.label, entry_url("edit", entry)) for entry in entries if access.may_edit(entry)
        ]
        rows.append(
            {
                "image": image,
                "picture": images.picture(image),
                "is_used": bool(entries) or image.pk in shown_by_site,
                "links": links,
            }
        )

    context = {"page": page, "rows": rows, "shows_people": access.may(Right.EDIT_OTHERS)}
    return site_page(request, access, "studio/media.html", context)


@site_view(Right.WRITE)
@require_POST
@transaction.atomic
def delete_image(request: HttpRequest, access: Access, pk: int) -> HttpResponse:
    # writing.save() locks the images it adds, so no post can add this one after the check.
    image = get_object_or_404(access.images().select_for_update(of=("self",)), pk=pk)
    if uses(access.site, {pk})[pk]:
        messages.error(request, _("A post or page shows this image, so it stays."))
    elif Site.objects.filter(picture=image).exists():
        messages.error(request, _("This is the picture of the site, so it stays."))
    elif Site.objects.filter(card_background=image, card_style="background").exists():
        messages.error(request, _("The preview images of the site show it, so it stays."))
    else:
        image.delete()
        messages.success(request, _("Deleted."))

    url = reverse("media", args=[access.site.slug])
    page = request.POST.get("page", "")
    return redirect(f"{url}?{urlencode({'page': page})}" if page else url)
