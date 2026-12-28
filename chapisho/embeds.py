# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a link shows in a post: a video that plays in place, the post of somebody else, or a card.

The server asks the other site once, for the editor. Readers get the image from the blog, so the
other site learns nothing about them before they ask for the original.
"""

import json
import re
import time
from contextlib import suppress
from dataclasses import dataclass, field
from typing import Any, Literal
from urllib.parse import urlencode

from django.http import HttpRequest, JsonResponse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from chapisho import bookmarks, content, outbound, social_posts
from chapisho.outbound import FAILURES
from chapisho.rights import Access, Right, site_view
from chapisho.social_posts import SocialPost

MAX_BYTES = 5 * 1024 * 1024
# For all requests about one video together, and for the title, which is optional.
SECONDS = 10
TITLE_SECONDS = 3
TITLE_LENGTH = 200
# The largest one is missing for old videos.
YOUTUBE_IMAGES = ("maxresdefault", "sddefault", "hqdefault")
VIMEO_IMAGE = re.compile(r"https://i\.vimeocdn\.com/[\w./?=&%-]+", re.ASCII)


def read_details(address: str, video: str, deadline: float) -> dict[str, Any]:
    """What the provider tells about a video, in the format of https://oembed.com."""

    query = urlencode({"format": "json", "width": 1280, "url": video})
    details = json.loads(outbound.download(f"{address}?{query}", deadline))
    if not isinstance(details, dict):
        raise ValueError("The details are no object.")
    return details


@dataclass(frozen=True)
class Found:
    """What a link leads to. `kind` is the block that shows it."""

    kind: Literal["embed", "bookmark", "social-post"]
    url: str
    platform: str = ""
    title: str = ""
    description: str = ""
    site: str = ""
    # The preview image, if there is one.
    data: bytes = b""
    post: SocialPost | None = None
    # The images of the post by their addresses.
    files: dict[str, bytes] = field(default_factory=dict)


def fetch(url: str) -> Found:
    """Tell what `url` leads to. Raises one of FAILURES if its page does not answer."""

    if video := content.find_video(url):
        return fetch_video(url, *video)
    if post := social_posts.fetch(url):
        files = social_posts.read_images(post)
        if post.parts or any(files.get(image.address) for image in post.images):
            return Found("social-post", post.url, post=post, files=files)

    deadline = time.monotonic() + bookmarks.SECONDS
    preview = bookmarks.read_page(url, deadline)
    # Such as a short link, which leads to a video of a provider.
    if video := content.find_video(preview.url):
        return fetch_video(preview.url, *video)

    data = bookmarks.read_image(preview.image, deadline)
    platform = preview.platform.lower()
    if platform == content.PEERTUBE.key and content.find_video(preview.url, platform):
        return Found("embed", preview.url, platform, preview.title, data=data)

    return Found(
        "bookmark",
        url,
        title=preview.title,
        description=preview.description,
        site=preview.site,
        data=data,
    )


def fetch_video(url: str, provider: content.Provider, match: re.Match) -> Found:
    """The title and the preview image of a video of one of `content.VIDEOS`.

    Requests go only to addresses made from the number of the video, and to Vimeo's server for
    images. No redirect is followed.
    """

    if provider.key == "tiktok":
        # Its oEmbed names neither a title nor an image. The rest of the address tells who
        # shared the link.
        address = f"https://www.tiktok.com/{match['author']}/video/{match['video']}"
        return Found("embed", address, title=match["author"])

    deadline = time.monotonic() + SECONDS
    title, data = READERS[provider.key](match, deadline)
    return Found("embed", url, title=title, data=data)


def youtube(match: re.Match, deadline: float) -> tuple[str, bytes]:
    title = ""
    # The image alone is worth showing, such as for a video that may not be embedded.
    with suppress(*FAILURES):
        video = f"https://www.youtube.com/watch?v={match['video']}"
        limit = min(deadline, time.monotonic() + TITLE_SECONDS)
        title = clean_title(read_details("https://www.youtube.com/oembed", video, limit))

    for name in YOUTUBE_IMAGES:
        with suppress(outbound.MissingError):
            address = f"https://i.ytimg.com/vi/{match['video']}/{name}.jpg"
            return title, outbound.download(address, deadline, limit=MAX_BYTES)
    raise OSError("The video has no image.")


def vimeo(match: re.Match, deadline: float) -> tuple[str, bytes]:
    video = f"https://vimeo.com/{match['video']}"
    if match["key"]:
        video = f"{video}/{match['key']}"
    details = read_details("https://vimeo.com/api/oembed.json", video, deadline)
    address = str(details.get("thumbnail_url"))
    if not VIMEO_IMAGE.fullmatch(address):
        raise ValueError("The image is at an unknown address.")
    return clean_title(details), outbound.download(address, deadline, limit=MAX_BYTES)


READERS = {"youtube": youtube, "vimeo": vimeo}


def clean_title(details: dict[str, Any]) -> str:
    title = details.get("title")
    if not isinstance(title, str):
        return ""
    return " ".join(content.UNSTORABLE.sub("", title).split())[:TITLE_LENGTH]


@site_view(Right.WRITE)
@require_POST
def load_embed(request: HttpRequest, access: Access) -> JsonResponse:
    """Stores the preview image like an upload, and answers with what the block needs."""

    url = request.POST.get("url", "")
    outbound.release_connection()
    try:
        found = fetch(url)
    except FAILURES:
        return refusal(url)

    if found.post:
        fields = social_posts.store(access, found.post, found.files)
        status = 201 if fields["pictures"] else 200
        return JsonResponse({"type": found.kind} | fields, status=status)

    image = bookmarks.store_image(access, found.title, found.data)
    if found.data and not image["image"] and content.find_video(url):
        return refusal(url)

    details = {"type": found.kind, "url": found.url, "title": found.title}
    if found.kind == "embed":
        details["platform"] = found.platform
    else:
        details |= {"description": found.description, "site": found.site}

    return JsonResponse(details | image, status=201 if image["image"] else 200)


def refusal(url: str) -> JsonResponse:
    if content.find_video(url):
        message = _("The preview image could not be loaded.")
    else:
        message = _("The page could not be loaded. You can write the title yourself.")
    return JsonResponse({"message": message}, status=400)
