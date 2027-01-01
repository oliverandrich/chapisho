# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a link shows in a post: a video, the post of somebody else, a frame, or a card.

The server asks the other site once, for the editor. Readers get the images from the blog, so the
other site learns nothing about them before they ask for the original. A frame loads at once if
`Site.frames_wait` is off.
"""

import json
import re
import time
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field
from typing import Literal, NamedTuple
from urllib.parse import urlencode, urlsplit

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


def read_title(oembed: str, video: str) -> str:
    """The title that a provider tells in the format of https://oembed.com, or nothing."""

    query = urlencode({"format": "json", "url": video})
    try:
        body = outbound.download(f"{oembed}?{query}", time.monotonic() + TITLE_SECONDS)
        details = json.loads(body)
    except (*FAILURES, RecursionError):
        return ""

    title = details.get("title") if isinstance(details, dict) else None
    if not isinstance(title, str):
        return ""
    return " ".join(content.UNSTORABLE.sub("", title).split())[:TITLE_LENGTH]


@dataclass(frozen=True)
class Found:
    """What a link leads to. `kind` is the block that shows it."""

    kind: Literal["embed", "bookmark", "social-post"]
    url: str
    platform: str = ""
    title: str = ""
    description: str = ""
    site: str = ""
    # Those of a frame in the width of the text and of a phone, in pixels.
    height: int = 0
    narrow_height: int = 0
    # The preview image, if there is one.
    data: bytes = b""
    post: SocialPost | None = None
    # The images of the post by their addresses.
    files: dict[str, bytes] = field(default_factory=dict)


def vimeo_player(match: re.Match) -> str:
    # Without tracking, see https://developer.vimeo.com/player/sdk/embed.
    query = {"dnt": 1}
    # An unlisted video needs it.
    if match["key"]:
        query["h"] = match["key"]

    address = f"https://player.vimeo.com/video/{match['video']}?{urlencode(query)}"
    start = urlsplit(match.string).fragment
    return f"{address}#{start}" if re.fullmatch(r"t=[0-9hms]+", start) else address


def vimeo_title(match: re.Match) -> str:
    video = "/".join(filter(None, match.group("video", "key")))
    return read_title("https://vimeo.com/api/oembed.json", f"https://vimeo.com/{video}")


class FrameLink(NamedTuple):
    """A site whose links become frames, since its address tells the one of the frame."""

    name: str
    pattern: re.Pattern
    address: Callable[[re.Match], str]
    # The others tell none. The oEmbed of TikTok leaves it out, and that of Instagram needs a key.
    title: Callable[[re.Match], str] = lambda match: ""
    # Without them, the frame has the shape of a video.
    height: int = 0
    narrow_height: int = 0


# The editor gets the patterns, for links that somebody pastes into the text.
# A new site also belongs to the words of the block "Embed" in assets/js/editor/editor.mjs.
FRAME_LINKS = [
    FrameLink(
        "Vimeo",
        re.compile(
            r"https?://(?:www\.)?vimeo\.com/(?:channels/[\w-]+/)?(?P<video>\d+)(?!\w)"
            r"(?:(?:/|\?(?:\S*&)?h=)(?P<key>[0-9a-f]+))?(?!\w)\S*",
            re.ASCII,
        ),
        vimeo_player,
        vimeo_title,
    ),
    FrameLink(
        "TikTok",
        re.compile(
            r"https?://(?:www\.|m\.)?tiktok\.com/@[\w.-]+/video/(?P<video>\d+)(?:[/?#]\S*)?",
            re.ASCII,
        ),
        lambda match: f"https://www.tiktok.com/player/v1/{match['video']}",
        # Its videos stand upright.
        height=580,
        narrow_height=600,
    ),
    # Its pages ask for a login, and their frames do not.
    FrameLink(
        "Instagram",
        re.compile(
            r"https?://(?:www\.)?instagram\.com/(?:[\w.]+/)?(?P<kind>p|reel|tv)/(?P<post>[\w-]+)"
            r"(?:[/?#]\S*)?",
            re.ASCII,
        ),
        lambda match: f"https://www.instagram.com/{match['kind']}/{match['post']}/embed/captioned/",
    ),
]


def find_frame(url: str) -> Found | None:
    for link in FRAME_LINKS:
        if match := link.pattern.fullmatch(url):
            return Found(
                "embed",
                link.address(match),
                content.FRAME.key,
                link.title(match) or link.name,
                height=link.height,
                narrow_height=link.narrow_height,
            )
    return None


def fetch(url: str) -> Found:
    """Tell what `url` leads to. Raises one of FAILURES if its page does not answer."""

    if video := content.find_video(url):
        return fetch_video(url, video[1])
    if frame := find_frame(url):
        return frame
    if post := social_posts.fetch(url):
        files = social_posts.read_images(post)
        if post.parts or any(files.get(image.address) for image in post.images):
            return Found("social-post", post.url, post=post, files=files)

    deadline = time.monotonic() + bookmarks.SECONDS
    preview = bookmarks.read_page(url, deadline)
    # Such as a short link, which leads to a video of a provider.
    if video := content.find_video(preview.url):
        return fetch_video(preview.url, video[1])
    if frame := find_frame(preview.url):
        return frame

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


def fetch_video(url: str, match: re.Match) -> Found:
    """The title and the preview image of a video on YouTube, the one of `content.VIDEOS`.

    Requests go only to addresses made from the number of the video. No redirect is followed.
    """

    deadline = time.monotonic() + SECONDS
    # The image alone is worth showing, such as for a video that may not be embedded.
    video = f"https://www.youtube.com/watch?v={match['video']}"
    title = read_title("https://www.youtube.com/oembed", video)

    for name in YOUTUBE_IMAGES:
        with suppress(outbound.MissingError):
            address = f"https://i.ytimg.com/vi/{match['video']}/{name}.jpg"
            data = outbound.download(address, deadline, limit=MAX_BYTES)
            return Found("embed", url, title=title, data=data)
    raise OSError("The video has no image.")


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
        if found.platform == content.FRAME.key:
            # Apart, since the answer also holds the height of an image.
            details["heights"] = {"height": found.height, "narrowHeight": found.narrow_height}
    else:
        details |= {"description": found.description, "site": found.site}

    return JsonResponse(details | image, status=201 if image["image"] else 200)


def refusal(url: str) -> JsonResponse:
    if content.find_video(url):
        message = _("The preview image could not be loaded.")
    else:
        message = _("The page could not be loaded. You can write the title yourself.")
    return JsonResponse({"message": message}, status=400)
