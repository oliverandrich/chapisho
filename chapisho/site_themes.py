# SPDX-License-Identifier: AGPL-3.0-or-later
"""The themes of a site: those of Chapisho and those that somebody uploaded for it.

Every version of an uploaded theme is a folder below THEMES_ROOT, whose name is a hash of its
content. The address of its assets contains that name, so browsers and Caddy may keep them for good.
"""

import os
import re
import shutil
import time
from pathlib import Path

from django.conf import settings
from django.core.exceptions import SuspiciousFileOperation
from django.http import Http404, HttpRequest, HttpResponse
from django.utils._os import safe_join
from django.utils.cache import patch_cache_control
from django.views.decorators.http import require_safe

from chapisho import theme
from chapisho.models import Site, UploadedTheme

VERSION = re.compile(r"[0-9a-f]{32}")
# The assets of a theme. docker/compose-complete.yaml sends the same headers.
TYPES = {
    ".avif": "image/avif",
    ".css": "text/css; charset=utf-8",
    ".gif": "image/gif",
    ".ico": "image/x-icon",
    ".jpeg": "image/jpeg",
    ".jpg": "image/jpeg",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".png": "image/png",
    ".svg": "image/svg+xml",
    ".txt": "text/plain; charset=utf-8",
    ".webp": "image/webp",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
}
YEAR = 365 * 24 * 3600
# Finished pages and open browsers name a former version for a while.
KEPT_DAYS = 3


def folder_of(version: str) -> Path:
    return settings.THEMES_ROOT / version


def address_of(version: str) -> str:
    """Where the assets are, on every blog and in the studio."""

    return f"/theme/{version}/"


def read(version: str) -> theme.Theme:
    folder = folder_of(version)
    if not folder.is_dir():
        raise LookupError(f"The files of the theme {version} are missing.")
    return theme.read(folder, address_of(version))


def load(site: Site, name: str) -> theme.Theme:
    """The theme `name` as this site sees it. Raises LookupError for one that it does not have."""

    # A preview may show a version that nobody took over yet.
    if site.theme_version and name == site.theme:
        return read(site.theme_version)
    if name in theme.names():
        return theme.load(name)

    found = UploadedTheme.objects.filter(site=site, name=name).first()
    if found is None:
        raise LookupError(f"The site {site.slug} has no theme {name}.")
    return read(found.version)


def exists(site: Site, name: str) -> bool:
    return name in theme.names() or UploadedTheme.objects.filter(site=site, name=name).exists()


@require_safe
def theme_asset(request: HttpRequest, version: str, file: str) -> HttpResponse:
    """A file of an uploaded theme. In production, Caddy serves it."""

    kind = TYPES.get(Path(file).suffix.lower())
    if kind is None or not VERSION.fullmatch(version):
        raise Http404
    try:
        data = Path(safe_join(folder_of(version) / "assets", file)).read_bytes()
    except (OSError, SuspiciousFileOperation, ValueError) as error:
        raise Http404 from error

    response = HttpResponse(data, content_type=kind)
    patch_cache_control(response, public=True, max_age=YEAR, immutable=True)
    # The frame of a block for HTML has no origin, and loads a font only with this header.
    response["Access-Control-Allow-Origin"] = "*"
    # Somebody may open an SVG by its address, and a script in it would act for them.
    response["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; sandbox"
    return response


def prune() -> None:
    """Delete the versions that no site has any more, and the rest of broken uploads."""

    if not settings.THEMES_ROOT.exists():
        return

    versions = UploadedTheme.objects.values_list("version", "waiting")
    used = {version for pair in versions for version in pair}
    limit = time.time() - KEPT_DAYS * 24 * 3600
    for folder in settings.THEMES_ROOT.iterdir():
        if folder.name in used:
            # The days count from the last time that somebody used it.
            os.utime(folder)
        elif folder.stat().st_mtime < limit:
            shutil.rmtree(folder)
