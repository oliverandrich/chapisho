# SPDX-License-Identifier: AGPL-3.0-or-later
"""The preview image and the title of a video, which the server fetches once for the editor.

Readers get the image from the blog, so the provider learns nothing about them.
Every address is made from the number of the video. The server follows no other one,
which could lead into its own network.
"""

import json
import re
import time
from contextlib import suppress
from http.client import HTTPException
from typing import Any, cast
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import (
    HTTPDefaultErrorHandler,
    HTTPErrorProcessor,
    HTTPRedirectHandler,
    HTTPSHandler,
    OpenerDirector,
)

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, connection
from django.http import Http404, HttpRequest, JsonResponse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from chapisho import content, images
from chapisho.models import User
from chapisho.rights import Access, Right, site_view

MAX_BYTES = 5 * 1024 * 1024
# For all requests about one video together, and for the title, which is optional.
SECONDS = 10
TITLE_SECONDS = 3
TITLE_LENGTH = 200
# The largest one is missing for old videos.
YOUTUBE_IMAGES = ("maxresdefault", "sddefault", "hqdefault")
VIMEO_IMAGE = re.compile(r"https://i\.vimeocdn\.com/[\w./?=&%-]+", re.ASCII)

# What a request raises, and reading an answer that is no JSON object.
FAILURES = (OSError, HTTPException, ValueError)


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def build_opener() -> OpenerDirector:
    """An opener for HTTPS alone. The one of urllib also reads files and follows redirects."""

    director = OpenerDirector()
    for handler in (HTTPSHandler, HTTPDefaultErrorHandler, NoRedirects, HTTPErrorProcessor):
        director.add_handler(handler())
    return director


opener = build_opener()


def download(url: str, deadline: float) -> bytes:
    """The body behind `url`. Raises OSError if it is too large or arrives after `deadline`."""

    body = b""
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("The provider is too slow.")

    with opener.open(url, timeout=remaining) as response:
        # read() would wait for the whole part, however slowly it arrives.
        while part := response.read1(64 * 1024):
            body += part
            if len(body) > MAX_BYTES:
                raise OSError("The answer is too large.")
            if time.monotonic() > deadline:
                raise TimeoutError("The provider is too slow.")
    return body


def read_details(address: str, video: str, deadline: float) -> dict[str, Any]:
    """What the provider tells about a video, in the format of https://oembed.com."""

    query = urlencode({"format": "json", "width": 1280, "url": video})
    details = json.loads(download(f"{address}?{query}", deadline))
    if not isinstance(details, dict):
        raise ValueError("The details are no object.")
    return details


def fetch(url: str) -> tuple[str, bytes]:
    """The title and the preview image of the video at `url`. Raises one of FAILURES."""

    deadline = time.monotonic() + SECONDS
    for provider, _name, pattern in content.VIDEOS:
        if match := pattern.fullmatch(url):
            read = youtube if provider == "youtube" else vimeo
            return read(match, deadline)
    raise ValueError("This is no video of a known provider.")


def youtube(match: re.Match, deadline: float) -> tuple[str, bytes]:
    title = ""
    # The image alone is worth showing, such as for a video that may not be embedded.
    with suppress(*FAILURES):
        video = f"https://www.youtube.com/watch?v={match['video']}"
        limit = min(deadline, time.monotonic() + TITLE_SECONDS)
        title = clean_title(read_details("https://www.youtube.com/oembed", video, limit))

    for name in YOUTUBE_IMAGES:
        with suppress(HTTPError):
            return title, download(f"https://i.ytimg.com/vi/{match['video']}/{name}.jpg", deadline)
    raise OSError("The video has no image.")


def vimeo(match: re.Match, deadline: float) -> tuple[str, bytes]:
    video = f"https://vimeo.com/{match['video']}"
    if match["key"]:
        video = f"{video}/{match['key']}"
    details = read_details("https://vimeo.com/api/oembed.json", video, deadline)
    address = str(details.get("thumbnail_url"))
    if not VIMEO_IMAGE.fullmatch(address):
        raise ValueError("The image is at an unknown address.")
    return clean_title(details), download(address, deadline)


def clean_title(details: dict[str, Any]) -> str:
    title = details.get("title")
    if not isinstance(title, str):
        return ""
    return " ".join(content.UNSTORABLE.sub("", title).split())[:TITLE_LENGTH]


@site_view(Right.WRITE)
@require_POST
def load_video(request: HttpRequest, access: Access) -> JsonResponse:
    """Stores the preview image like an upload, and answers with what the block needs."""

    message = _("The preview image could not be loaded.")
    # A slow provider would keep the connection from other requests. The next query opens one.
    if not connection.in_atomic_block:
        connection.close()
    try:
        title, data = fetch(request.POST.get("url", ""))
        # A file name has no slash, and store() keeps the end of a long one.
        upload = SimpleUploadedFile(f"{title.replace('/', ' ')[:90] or 'video'}.jpg", data)
        image = images.store(access.site, cast(User, request.user), upload)
    except IntegrityError as error:
        raise Http404("The site or the account was deleted meanwhile.") from error
    except (*FAILURES, ValidationError):
        return JsonResponse({"message": message}, status=400)

    data = images.block_data(images.picture(image))
    return JsonResponse({"image": image.pk, "title": title} | data, status=201)
