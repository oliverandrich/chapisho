# SPDX-License-Identifier: AGPL-3.0-or-later
"""A post on Mastodon, Bluesky or X, read once for the editor.

The blog keeps its words as plain text with links, never the HTML of the other site, and copies of
its images. The answers come from strangers, so nothing in them is trusted.
"""

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from email.message import Message
from functools import partial
from typing import Any, Literal
from urllib.parse import quote, urlencode

from chapisho import bookmarks, content
from chapisho.microformats import INLINE, UNREAD, Element, find, parse, text_of
from chapisho.outbound import FAILURES, download
from chapisho.rights import Access

SECONDS = 10
# For all images together, which load at the same time.
IMAGE_SECONDS = 15
# As many as a post on Mastodon or Bluesky usually has.
MAX_IMAGES = 4
NAME_LENGTH = 100
# With the names of its emojis, which Mastodon does not count.
MAX_NAME = 2000
MAX_EMOJIS = 100
TITLE_LENGTH = 200
# Longer ones are articles. They get a link card.
TEXT_LENGTH = 10_000
SPACES = re.compile(r"\s+")
# See https://docs.bsky.app/docs/advanced-guides/moderation.
SENSITIVE = {"porn", "sexual", "nudity", "graphic-media"}


@dataclass(frozen=True)
class PostImage:
    """An image of a post, or the preview image of its video."""

    address: str
    alt: str = ""
    kind: Literal["image", "video"] = "image"


@dataclass(frozen=True)
class LinkPreview:
    """The page that a post recommends."""

    url: str
    title: str
    image: str = ""


@dataclass(frozen=True)
class SocialPost:
    """The fields of the block. `parts` have a text and the address it links to, or ""."""

    url: str
    provider: str
    name: str
    handle: str
    published: str
    parts: list[dict[str, str]]
    warning: str = ""
    avatar: str = ""
    images: list[PostImage] = field(default_factory=list)
    # Whether its author hides the images until somebody asks for them.
    is_sensitive: bool = False
    preview: LinkPreview | None = None


def fetch(url: str) -> SocialPost | None:
    """The post at `url`, or None for any other page and for a post that not everybody may read."""

    found = content.find_post(url)
    if found is None:
        return None

    provider, match = found
    try:
        post = READERS[provider.key](match, time.monotonic() + SECONDS)
    except (*FAILURES, RecursionError, LookupError, TypeError, AttributeError):
        # The last four come from an answer of another shape.
        return None

    length = sum(len(part["text"]) for part in post.parts)
    return post if (post.parts or post.images) and length <= TEXT_LENGTH else None


def read_images(post: SocialPost) -> dict[str, bytes]:
    """The files of the images that a post names, by their addresses. Broken ones are left out."""

    addresses = {post.avatar, *(image.address for image in post.images)}
    if post.preview:
        addresses.add(post.preview.image)
    addresses.discard("")
    if not addresses:
        return {}

    read = partial(bookmarks.read_image, deadline=time.monotonic() + IMAGE_SECONDS)
    with ThreadPoolExecutor(max_workers=len(addresses)) as pool:
        files = dict(zip(addresses, pool.map(read, addresses), strict=True))
    return {address: data for address, data in files.items() if data}


def store(access: Access, post: SocialPost, files: dict[str, bytes]) -> dict[str, Any]:
    """Stores the images like uploads. Returns the fields of the block, and what the images show."""

    pictures: dict[int, dict[str, Any]] = {}
    is_incomplete = False

    def number(address: str, alt: str = "") -> int:
        nonlocal is_incomplete
        data = files.get(address, b"")
        stored = bookmarks.store_image(access, f"{post.name} {post.handle}", data, alt=alt)
        found = stored.pop("image")
        if found:
            pictures[found] = stored
        elif address:
            is_incomplete = True
        return found

    images = [
        {"image": found, "kind": image.kind}
        for image in post.images
        if (found := number(image.address, image.alt))
    ]
    avatar = number(post.avatar)
    preview = post.preview or LinkPreview("", "")
    # Images of the post leave no room for the one of the page.
    link_image = 0 if images else number(preview.image)
    return {
        "url": post.url,
        "provider": post.provider,
        "name": post.name,
        "handle": post.handle,
        "published": post.published,
        "warning": post.warning,
        "parts": post.parts,
        "avatar": avatar,
        "images": images,
        "hidden": "images" if post.is_sensitive and images else "",
        "link": preview.url,
        "linkTitle": preview.title,
        "linkImage": link_image,
        "pictures": pictures,
        "isIncomplete": is_incomplete,
    }


def mastodon(match: re.Match, deadline: float, *, is_origin: bool = False) -> SocialPost:
    """Any server may have such an address. Only one with the API of Mastodon answers."""

    host = match["host"]
    status = json.loads(download(f"https://{host}/api/v1/statuses/{match['post']}", deadline))
    origin = content.MASTODON.pattern.fullmatch(status["url"])
    if origin is None:
        raise ValueError("The post has no address of Mastodon.")
    if origin["host"] != host and not is_origin:
        # The server shows the post of another one.
        return mastodon(origin, deadline, is_origin=True)
    if status["visibility"] not in {"public", "unlisted"}:
        raise ValueError("The post is not public.")

    account = status["account"]
    handle = f"@{account['username']}"
    return SocialPost(
        url=f"https://{origin['host']}/{origin['author']}/{origin['post']}",
        provider="mastodon",
        name=line(name_of(account)) or handle,
        handle=line(handle),
        published=line(status["created_at"]),
        parts=parts_of(parse(status["content"].encode("utf-8", "ignore"), Message())),
        warning=content.fitting_line(status["spoiler_text"], 500),
        avatar=account.get("avatar_static") or "",
        images=[
            PostImage(
                image["url"] if image["type"] == "image" else image["preview_url"],
                description(image.get("description")),
                "image" if image["type"] == "image" else "video",
            )
            # Others are sounds, and files that the server does not know.
            for image in status.get("media_attachments") or []
            if image["type"] in {"image", "video", "gifv"}
        ][:MAX_IMAGES],
        is_sensitive=bool(status.get("sensitive")),
        preview=preview_of(status.get("card") or {}, "url", "image"),
    )


def name_of(account: dict[str, Any]) -> str:
    """What an account on Mastodon calls itself, without the images that only its server knows."""

    # Each emoji reads the whole name, and strangers decide about both.
    name = account["display_name"][:MAX_NAME]
    for emoji in account["emojis"][:MAX_EMOJIS]:
        name = name.replace(f":{emoji['shortcode']}:", "")
    return name


def bluesky(match: re.Match, deadline: float) -> SocialPost:
    # It refuses a post whose author shows it only to people who signed in. It also names the
    # number of the account, which stays when the handle changes.
    query = urlencode({"url": match[0]})
    oembed = json.loads(download(f"https://embed.bsky.app/oembed?{query}", deadline))
    found = re.search(r'data-bluesky-uri="at://(did:[\w.:%-]+)/', oembed["html"], re.ASCII)
    if found is None:
        raise ValueError("The post has no author.")

    # The text of the first answer has lost its links.
    did, key = found[1], match["post"]
    query = urlencode({"uris": f"at://{did}/app.bsky.feed.post/{key}"})
    address = f"https://public.api.bsky.app/xrpc/app.bsky.feed.getPosts?{query}"
    post = json.loads(download(address, deadline))["posts"][0]
    author, record = post["author"], post["record"]
    embed = post.get("embed") or {}
    # A post that quotes another one keeps its own images one level deeper.
    media = embed.get("media") or embed
    images = [
        PostImage(image["fullsize"], description(image.get("alt")))
        for image in media.get("images") or []
    ]
    if media.get("playlist") and media.get("thumbnail"):
        images = [PostImage(media["thumbnail"], description(media.get("alt")), "video")]
    handle = line(f"@{author['handle']}")
    return SocialPost(
        url=f"https://bsky.app/profile/{did}/post/{key}",
        provider="bluesky",
        name=line(author.get("displayName") or "") or handle,
        handle=handle,
        published=line(record["createdAt"]),
        parts=parts_of_bluesky(record["text"], record.get("facets") or []),
        avatar=author.get("avatar") or "",
        images=images[:MAX_IMAGES],
        is_sensitive=any(label["val"] in SENSITIVE for label in post.get("labels") or []),
        preview=preview_of(media.get("external") or {}, "uri", "thumb"),
    )


def description(text: str | None) -> str:
    return content.fitting_line(text or "", content.COVER_TEXT_LENGTH)


def preview_of(card: dict[str, Any], url: str, image: str) -> LinkPreview | None:
    """The page that a post links to. `url` and `image` name the fields of the provider."""

    title = content.fitting_line(card.get("title") or "", TITLE_LENGTH)
    address = safe_address(card.get(url) or "")
    return LinkPreview(address, title, card.get(image) or "") if title and address else None


def safe_address(url: str) -> str:
    """The address of a web page that the database can store, or an empty string."""

    return url if content.host_name(url) and not content.UNSTORABLE.search(url) else ""


def parts_of_bluesky(text: str, facets: list[dict[str, Any]]) -> list[dict[str, str]]:
    """See https://docs.bsky.app/docs/advanced-guides/post-richtext. Positions count bytes."""

    encoded = text.encode("utf-8", "ignore")
    found = Parts()
    position = 0
    for facet in sorted(facets, key=lambda each: each["index"]["byteStart"]):
        start, end = facet["index"]["byteStart"], facet["index"]["byteEnd"]
        url = next(filter(None, map(address_of, facet["features"])), "")
        if url and position <= start < end <= len(encoded):
            found.add(encoded[position:start].decode("utf-8", "ignore"))
            found.add(encoded[start:end].decode("utf-8", "ignore"), url)
            position = end
    found.add(encoded[position:].decode("utf-8", "ignore"))
    return found.finished()


def address_of(feature: dict[str, str]) -> str:
    if "uri" in feature:
        return feature["uri"]
    if "did" in feature:
        return f"https://bsky.app/profile/{quote(feature['did'], safe=':')}"
    return f"https://bsky.app/hashtag/{quote(feature['tag'])}" if "tag" in feature else ""


def x(match: re.Match, deadline: float) -> SocialPost:
    query = urlencode(
        {"url": f"https://x.com/i/status/{match['post']}", "omit_script": 1, "dnt": 1}
    )
    oembed = json.loads(download(f"https://publish.x.com/oembed?{query}", deadline))
    page = parse(oembed["html"].encode("utf-8", "ignore"), Message())
    words = find(page, "p")
    if words is None:
        raise ValueError("The post has no words.")
    # Such as "March 18, 2025", behind the words.
    elements = (each for each in page.walk() if isinstance(each, Element))
    *_others, link = (each for each in elements if each.name == "a")
    date = datetime.strptime(text_of(link, NAME_LENGTH), "%B %d, %Y")

    parts = parts_of(words)
    for part in parts:
        if part["url"].startswith("https://x.com/"):
            # What follows only tells X where its reader comes from.
            part["url"] = part["url"].partition("?")[0]

    handle = oembed["author_url"].rpartition("/")[2]
    if not re.fullmatch(r"\w+", handle, re.ASCII):
        raise ValueError("The post has no author.")
    return SocialPost(
        url=f"https://x.com/{handle}/status/{match['post']}",
        provider="x",
        name=line(oembed["author_name"]) or f"@{handle}",
        handle=f"@{handle}",
        published=date.date().isoformat(),
        parts=parts,
    )


READERS = {"mastodon": mastodon, "bluesky": bluesky, "x": x}


def line(text: str) -> str:
    return content.fitting_line(text, NAME_LENGTH)


class Parts:
    """Collects the text of a post. Two pieces with the same link become one."""

    def __init__(self) -> None:
        # The address of each link, or "", with its texts. Joined at the end, since adding to a
        # text copies all of it.
        self.found: list[tuple[str, list[str]]] = []

    def add(self, text: str, url: str = "") -> None:
        text = content.UNSTORABLE.sub("", text)
        url = safe_address(url)
        if self.found and self.found[-1][0] == url:
            self.found[-1][1].append(text)
        elif text:
            self.found.append((url, [text]))

    def finished(self) -> list[dict[str, str]]:
        """The pieces, without blanks at both ends."""

        parts = [{"text": "".join(texts), "url": url} for url, texts in self.found]
        for part in parts[:1]:
            part["text"] = part["text"].lstrip()
        for part in parts[-1:]:
            part["text"] = part["text"].rstrip()
        return [part for part in parts if part["text"]]


def parts_of(root: Element) -> list[dict[str, str]]:
    """The words of an HTML element, with a blank line between its paragraphs."""

    found = Parts()
    # Set between two paragraphs, and written before the next word.
    is_new_paragraph = False

    def visit(element: Element, url: str) -> None:
        nonlocal is_new_paragraph
        for child in element.children:
            if isinstance(child, str):
                text = SPACES.sub(" ", child)
                if is_new_paragraph and text.strip():
                    if found.found:
                        found.add("\n\n")
                    is_new_paragraph = False
                if not is_new_paragraph:
                    found.add(text, url)
            elif child.name == "br":
                found.add("\n", url)
            # Mastodon hides the start and the end of a long address.
            elif child.name in UNREAD or "invisible" in child.classes:
                continue
            else:
                is_new_paragraph |= child.name not in INLINE
                visit(child, child.attributes.get("href", "") if child.name == "a" else url)
                if "ellipsis" in child.classes:
                    found.add("…", url)
                is_new_paragraph |= child.name not in INLINE

    visit(root, "")
    return found.finished()
