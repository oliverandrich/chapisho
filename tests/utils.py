# SPDX-License-Identifier: AGPL-3.0-or-later
import io
import os
import re
import runpy
from html import unescape
from importlib import import_module
from pkgutil import iter_modules
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.tasks import Task
from django.urls import URLPattern, URLResolver, get_resolver, reverse
from django.utils.html import strip_tags
from environs import Env
from PIL import Image as Pillow

from chapisho import images, theme
from chapisho.models import Image, Site, User
from chapisho.rights import Access, Role

# manage.py sets it. settings.SETTINGS_MODULE is None under the test runner's override_settings.
SETTINGS_MODULE = os.environ["DJANGO_SETTINGS_MODULE"]
# The name of the project package, such as acme_shop.
PACKAGE = SETTINGS_MODULE.rpartition(".")[0]
SHIPPED_THEMES = tuple(theme.names())


def without_classes(html: str) -> str:
    """A page without the classes, which belong to the look of a theme."""

    return re.sub(r' class="[^"]*"', "", html)


def words_of_link(html: str, address: str) -> str:
    """The text of the only link to `address`."""

    [found] = re.findall(rf'<a [^>]*href="{re.escape(address)}"[^>]*>(.*?)</a>', html, re.DOTALL)
    return " ".join(unescape(strip_tags(found)).split())


def evaluate_settings(**environ: str) -> dict:
    """Evaluate the settings module against `environ` alone, without reading `.env`."""

    with mock.patch.dict(os.environ, environ, clear=True), mock.patch.object(Env, "read_env"):
        return runpy.run_module(SETTINGS_MODULE)


def site_patterns(resolver: URLResolver, prefix: str = ""):
    """The studio's URL patterns that name a site."""

    for pattern in resolver.url_patterns:
        route = prefix + str(pattern.pattern)
        if isinstance(pattern, URLResolver):
            yield from site_patterns(pattern, route)
        # An including pattern may name the site.
        elif isinstance(pattern, URLPattern) and "<slug:site>" in route:
            yield route, pattern


# The URLs about a site that every role may open. Contributors write posts, with images.
OPEN_TO_CONTRIBUTORS = {
    "site",
    "posts",
    "new_post",
    "new_link",
    "edit_post",
    "save_post",
    "lock_post",
    "locked_post",
    "take_post",
    "change_post",
    "change_posts",
    "trash",
    "change_trash",
    "preview_post",
    "versions_post",
    "version_post",
    "delete_version_post",
    "restore_version_post",
    "discard_post",
    "card_post",
    "upload_image",
    "load_embed",
    "read_markdown",
    "load_bookmark",
    "draw_diagram",
    "highlight_code",
    "check_code",
    "code_frame",
    "image",
    "media",
    "choose_images",
    "edit_image",
    "trash_images",
    "move_images",
    "media_view",
    "create_folder",
}


def site_urls(slug: str) -> list[tuple[str, str]]:
    """The name and the address of every studio page about the site `slug`."""

    urls = []
    for _route, pattern in site_patterns(get_resolver()):
        # The checks of the site and the role come first, so the object need not exist.
        others = dict.fromkeys(pattern.pattern.converters.keys() - {"site"}, 1)
        urls.append((pattern.name, reverse(pattern.name, kwargs={"site": slug, **others})))

    # A test that looks at none of them would pass.
    assert urls
    return urls


def image_file(
    size: tuple[int, int] = (40, 30),
    kind: str = "JPEG",
    *,
    frames: int = 1,
    mode: str = "RGB",
    red: int = 0,
    **options,
) -> SimpleUploadedFile:
    """An uploaded image. `options` go to Pillow, such as `exif`.

    Two of them are the same image to a site. Another `red` makes another one.
    """

    pictures = [
        Pillow.new("RGB", size, (red + index * 40, 90, 160)).convert(mode)
        for index in range(frames)
    ]
    if frames > 1:
        options = {"duration": 200, "save_all": True, "append_images": pictures[1:]} | options

    buffer = io.BytesIO()
    pictures[0].save(buffer, kind, **options)
    return SimpleUploadedFile(f"photo.{kind.lower()}", buffer.getvalue())


def stored_image(site: Site, user: User, upload: SimpleUploadedFile) -> Image:
    """The image that an upload of an editor stores."""

    return images.store(Access(site, user.pk, Role.EDITOR), upload)


def tasks_of_the_project() -> list[Task]:
    """Every task that a module of the project package defines."""

    package = import_module(PACKAGE)
    modules = [
        import_module(f"{PACKAGE}.{found.name}")
        for found in iter_modules(package.__path__)
        # These start a server or read the environment.
        if found.name not in ("asgi", "settings")
    ]
    found = {
        value.module_path: value
        for module in modules
        for value in vars(module).values()
        if isinstance(value, Task) and value.module_path.startswith(f"{PACKAGE}.")
    }
    return list(found.values())
