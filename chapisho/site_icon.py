# SPDX-License-Identifier: AGPL-3.0-or-later
"""The icon of a site: in the tab of a browser, in feeds, in the studio and in themes.

It has small files of its own and is none of the media, since a browser loads it with each blog.
"""

import io
from functools import partial

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import transaction
from django.http import Http404, HttpResponse, HttpResponseRedirect
from django.views.decorators.http import require_safe
from markupsafe import Markup
from PIL import Image as Pillow
from PIL import ImageOps

from chapisho import cards
from chapisho.middleware import SiteRequest
from chapisho.models import Site

# The largest one that web apps and JSON Feed ask for. All others are made from it.
SIDE = 512
# Android asks for it, and it is enough for 72 pixels in a theme on a sharp screen.
MEDIUM = Site.MEDIUM_ICON
# The home screen of an iPhone.
APPLE = 180
# The tab of a browser and a feed reader, on a sharp screen.
SMALL = Site.SMALL_ICON


def square(data: bytes) -> bytes:
    """The middle of an image as a PNG, which Safari needs. A logo stays transparent."""

    with Pillow.open(io.BytesIO(data)) as image:
        colors = cards.in_srgb(image)
        colors.putalpha(image.convert("RGBA").getchannel("A"))
        # Heads are above the middle more often than below.
        side = min(SIDE, *colors.size)
        return png(ImageOps.fit(colors, (side, side), centering=(0.5, 0.4)))


def png(image: Pillow.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, "PNG", optimize=True)
    return buffer.getvalue()


def smaller(icon: Pillow.Image, side: int) -> Pillow.Image:
    """A copy with this side. A smaller icon keeps its own."""

    side = min(side, icon.width)
    return icon.resize((side, side), Pillow.Resampling.LANCZOS)


def on_white(icon: Pillow.Image) -> Pillow.Image:
    """An iPhone puts black behind a transparent icon."""

    ground = Pillow.new("RGB", icon.size, "white")
    ground.paste(icon, mask=icon.getchannel("A"))
    return ground


def store(site: Site, file: ContentFile) -> None:
    """Writes the files of all sizes. The caller saves the site."""

    with Pillow.open(file) as icon:
        icon.load()
    site.icon.save("icon.png", file, save=False)
    site.icon_side = icon.width

    copies = {side: smaller(icon, side) for side in (MEDIUM, APPLE, SMALL)}
    copies[APPLE] = on_white(copies[APPLE])
    for side, copy in copies.items():
        default_storage.save(site.icon_name(side), ContentFile(png(copy)))


def delete_files(site: Site) -> None:
    """Deletes the files of the present icon once the transaction is through."""

    if not site.icon:
        return

    # All sizes of an old icon are the same file.
    for name in {str(site.icon), *map(site.icon_name, (MEDIUM, APPLE, SMALL))}:
        transaction.on_commit(partial(default_storage.delete, name))


@transaction.atomic
def change(site: Site, file: ContentFile | None) -> None:
    # Of two uploads at once, the second one deletes the files of the first.
    present = Site.objects.select_for_update(no_key=True).get(pk=site.pk)
    delete_files(present)
    if file:
        store(present, file)
    else:
        present.icon, present.icon_side = "", None
    present.save(update_fields=["icon", "icon_side"])


def delete_with_site(sender, instance: Site, **_kwargs) -> None:
    """Receives post_delete."""

    delete_files(instance)


def head_links(site: Site) -> list[Markup]:
    """What tells a browser about the icon."""

    if not site.icon:
        return []

    link = '<link rel="icon" type="image/png" sizes="{width}x{height}" href="{src}">'
    links = [Markup(link).format(**site.icon_image(side)) for side in (SMALL, MEDIUM)]
    apple = '<link rel="apple-touch-icon" href="{src}">'
    links.append(Markup(apple).format(**site.icon_image(APPLE)))
    # All sizes of an old icon are the same file.
    return list(dict.fromkeys(links))


@require_safe
def favicon(request: SiteRequest) -> HttpResponse:
    """Safari asks for /favicon.ico whatever the page links. Temporary, as the file changes."""

    site = request.current_site
    if not site.icon:
        raise Http404
    return HttpResponseRedirect(site.small_icon_url)
