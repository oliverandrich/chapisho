# SPDX-License-Identifier: AGPL-3.0-or-later
"""The icon of a site: in the tab of a browser, in feeds, in the studio and in themes.

It is a small file of its own and none of the media, since a browser loads it with each blog.
"""

import io
from functools import partial

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import transaction
from django.http import Http404, HttpResponse, HttpResponseRedirect
from django.views.decorators.http import require_safe
from PIL import Image as Pillow
from PIL import ImageOps

from chapisho import cards
from chapisho.middleware import SiteRequest
from chapisho.models import Site

# What Android asks for, and enough for an iPhone and for 72 pixels in a theme on a sharp screen.
SIDE = 192


def square(data: bytes) -> bytes:
    """The middle of an image as a PNG, which Safari needs. A logo stays transparent."""

    with Pillow.open(io.BytesIO(data)) as image:
        colors = cards.in_srgb(image)
        colors.putalpha(image.convert("RGBA").getchannel("A"))
        # Heads are above the middle more often than below.
        icon = ImageOps.fit(colors, (SIDE, SIDE), centering=(0.5, 0.4))
    buffer = io.BytesIO()
    icon.save(buffer, "PNG", optimize=True)
    return buffer.getvalue()


@transaction.atomic
def change(site: Site, file: ContentFile | None) -> None:
    # Of two uploads at once, the second one deletes the file of the first.
    present = Site.objects.select_for_update().get(pk=site.pk)
    former = present.icon.name
    if file:
        present.icon.save("icon.png", file, save=False)
    else:
        present.icon = ""
    present.save(update_fields=["icon"])

    if former:
        transaction.on_commit(partial(default_storage.delete, former))


def delete_with_site(sender, instance: Site, **_kwargs) -> None:
    """Receives post_delete."""

    if instance.icon.name:
        transaction.on_commit(partial(default_storage.delete, instance.icon.name))


@require_safe
def favicon(request: SiteRequest) -> HttpResponse:
    """Safari asks for /favicon.ico whatever the page links. Temporary, as the file changes."""

    icon = request.current_site.icon
    if not icon:
        raise Http404
    return HttpResponseRedirect(icon.url)
