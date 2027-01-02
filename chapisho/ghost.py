# SPDX-License-Identifier: AGPL-3.0-or-later
"""The export of a Ghost blog: its posts and pages, and their texts as blocks of the editor.

Ghost keeps a text as Lexical's JSON too. Its own nodes are those of
https://github.com/TryGhost/Koenig/tree/main/packages/kg-default-nodes/src/nodes.
The export names images by their addresses. importing.py loads them, and each link to them too.
"""

import json
import re
import zlib
from collections.abc import Callable, Iterator
from html import unescape
from typing import Any, Protocol
from urllib.parse import urljoin
from zipfile import BadZipFile, ZipFile

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import UploadedFile
from django.db import models
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from chapisho import content, custom_html, fragments, markdown_text
from chapisho.content import read
from chapisho.fragments import Node, element, link, paragraph, text

# Stands for the address of the blog in each link to itself.
PLACE = "__GHOST_URL__"
MAX_BYTES = 200 * 1024 * 1024
MAX_ENTRIES = 5000
# Where Ghost keeps uploads. A part like "size/w600/" names a smaller copy of an image.
FILES = re.compile(r"/content/(?:images|media|files)/")
COPY = re.compile(r"/content/images/size/[^/]+(?:/format/[^/]+)?/")
ADDRESS = re.compile(re.escape(PLACE) + r"""[^\s"'<>]*""")
IMAGE_IN_CODE = re.compile(r"""(?:https?://[^\s"'()<>,]+?)?/content/images/[^\s"'()<>,]+""")
FRAME_SOURCE = re.compile(r"""<iframe\b[^>]*?\ssrc=["']([^"']+)["']""", re.IGNORECASE)
FRAME_HEIGHT = re.compile(r"""<iframe\b[^>]*?\sheight=["']?(\d+)""", re.IGNORECASE)
CARD_IN_HTML = re.compile(
    r"<!--kg-card-begin: markdown-->(.*?)<!--kg-card-end: markdown-->", re.DOTALL
)
SIZES = {"wide": "wide", "full": "full"}
# They hold nothing for readers of the blog: forms and mails to members, and invisible characters.
DROPPED = {"email", "email-cta", "signup", "paywall", "zwnj"}


class Problem(models.TextChoices):
    """What a person should look at after the import. Each one may come with some words."""

    IMAGE = "image", gettext_lazy("An image could not be loaded")
    FILE = "file", gettext_lazy("The link still leads to a file on the old blog")
    EMBED = "embed", gettext_lazy("The link could not be embedded")
    LEFT_OUT = "left_out", gettext_lazy("A block was left out")
    CODE = "code", gettext_lazy("Code from the settings of the post was left out")
    MEMBERS = "members", gettext_lazy("Only members could read it, so it is a draft")
    FORMAT = (
        "format",
        gettext_lazy("Its text has an old format. Open and save it in Ghost, then import it again"),
    )
    FAILED = "failed", gettext_lazy("It could not be imported")


class Files(Protocol):
    """What loads the files of the old blog and the pages of others."""

    def image(self, address: str, alt: str) -> int:
        """The number of the stored image, or 0."""
        ...

    def address(self, image: int) -> str: ...

    def preview(self, address: str) -> int:
        """The same for the image of a card, which comes from any site."""
        ...

    def embed(self, url: str) -> Node | None:
        """The block for a video or a post of a known site, or None."""
        ...


def read_export(upload: UploadedFile) -> list[dict[str, Any]]:
    """The entries in the file, oldest first. Raises ValidationError for any other file."""

    try:
        found = json.loads(_export_of(upload))
        # The export of the API has no "db" around it.
        data = found["db"][0]["data"] if "db" in found else found["data"]
        entries = [_storable(entry) for entry in _entries(data)]
    except (ValueError, KeyError, IndexError, TypeError, AttributeError, RecursionError) as error:
        raise ValidationError(_("This is no export of Ghost.")) from error
    if len(entries) > MAX_ENTRIES:
        raise ValidationError(_("The export has too many posts."))
    return entries


def _export_of(upload: UploadedFile) -> bytes:
    """The JSON itself, or the one in the ZIP file with all data."""

    upload.seek(0)
    if not upload.read(4).startswith(b"PK"):
        upload.seek(0)
        return upload.read()

    try:
        with ZipFile(upload) as archive:
            names = [name for name in archive.namelist() if name.endswith(".json")]
            name = min(names, key=lambda each: (not each.endswith("export.json"), each.count("/")))
            with archive.open(name) as file:
                data = file.read(MAX_BYTES + 1)
    except (BadZipFile, NotImplementedError, RuntimeError, OSError, EOFError, zlib.error) as error:
        raise ValueError("The archive is damaged.") from error
    if len(data) > MAX_BYTES:
        raise ValidationError(_("The export is too large."))
    return data


def _storable(value: Any) -> Any:
    """The same without the characters that the database refuses."""

    if isinstance(value, str):
        return content.UNSTORABLE.sub("", value)
    if isinstance(value, dict):
        return {name: _storable(each) for name, each in value.items()}
    return [_storable(each) for each in value] if isinstance(value, list) else value


def _entries(data: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """What importing.py needs of each post and page, in plain values that JSON can store."""

    meta = {each["post_id"]: each for each in data.get("posts_meta") or []}
    tags = {each["id"]: each for each in data.get("tags") or []}
    mails = {each["id"]: each.get("email") or "" for each in data.get("users") or []}

    def related(name: str, key: str) -> dict[str, list[str]]:
        found: dict[str, list[str]] = {}
        for each in sorted(data.get(name) or [], key=lambda row: row.get("sort_order") or 0):
            found.setdefault(each["post_id"], []).append(each[key])
        return found

    tags_of, authors_of = related("posts_tags", "tag_id"), related("posts_authors", "author_id")
    posts = sorted(data["posts"], key=lambda post: post.get("published_at") or "9999")
    for post in posts:
        more = meta.get(post["id"], {})
        named = [tags[number] for number in tags_of.get(post["id"], []) if number in tags]
        code = (post.get("codeinjection_head"), post.get("codeinjection_foot"))
        yield {
            "is_page": post.get("type") == "page",
            "title": post.get("title") or "",
            "slug": post["slug"],
            "is_public": post.get("status") == "published",
            "for_members": (post.get("visibility") or "public") != "public",
            "published_at": post.get("published_at"),
            "updated_at": post.get("updated_at"),
            "excerpt": post.get("custom_excerpt") or "",
            "cover": {
                "src": post.get("feature_image") or "",
                "alt": more.get("feature_image_alt") or "",
                "caption": more.get("feature_image_caption") or "",
            },
            # Ghost never shows those whose name begins with a #.
            "tags": [
                {"name": tag["name"], "slug": tag["slug"]}
                for tag in named
                if (tag.get("visibility") or "public") == "public"
            ],
            "mails": [
                mails[number] for number in authors_of.get(post["id"], []) if number in mails
            ],
            "share_title": more.get("og_title") or more.get("meta_title") or "",
            "share_description": more.get("og_description") or more.get("meta_description") or "",
            "has_code": any((each or "").strip() for each in code),
            "lexical": post.get("lexical") or "",
            # Holds what became of the blocks with Markdown.
            "html": post.get("html") or "",
        }


class Translator:
    """Turns one text of Ghost into the editor's. `problems` names what a person should check."""

    def __init__(self, base: str, files: Files, html: str = "") -> None:
        # The address of the old blog.
        self.base = base.rstrip("/")
        self.files = files
        self.markdown = iter(CARD_IN_HTML.findall(html))
        self.problems: list[tuple[str, str]] = []
        self.blocks: dict[str, Callable[[Node], Iterator[Node]]] = {
            "paragraph": self.paragraph,
            "heading": self.heading,
            "extended-heading": self.heading,
            "quote": self.quote,
            "extended-quote": self.quote,
            "aside": self.quote,
            "list": self.listing,
            "horizontalrule": lambda node: iter([fragments.rule()]),
            "image": self.image,
            "gallery": self.gallery,
            "bookmark": self.bookmark,
            "codeblock": self.code,
            "code": self.code,
            "callout": self.callout,
            "toggle": self.toggle,
            "embed": self.embed,
            "html": self.html,
            "markdown": self.markdown_card,
            "button": lambda node: self.button(node, "buttonText", "buttonUrl"),
            "header": self.header,
            "product": self.product,
            "call-to-action": self.call_to_action,
            "video": lambda node: self.file(node, "fileName"),
            "audio": lambda node: self.file(node, "title"),
            "file": lambda node: self.file(node, "fileTitle"),
        }

    def problem(self, kind: Problem, words: str = "") -> None:
        self.problems.append((kind.value, words[:300]))

    def translate(self, lexical: str) -> dict[str, Any]:
        """The content of the editor. Raises ValueError for what is no text of Ghost."""

        nodes = content.root_nodes(json.loads(lexical))
        found = [block for node in nodes for block in self.block(node)]
        return {"root": element("root", found)}

    # Addresses.

    def target(self, url: str) -> str:
        """Where a link leads. One to the old blog becomes a path, which works on the new one."""

        url = url.strip()
        if FILES.search(url) and url.startswith((PLACE, self.base, "/")):
            # An image in a text comes along, but not one that is only the target of a link.
            self.problem(Problem.FILE, self.source(url))
            return self.source(url)
        return url.removeprefix(PLACE) or "/" if url.startswith(PLACE) else url

    def source(self, url: str) -> str:
        """The complete address of a file on the old blog, and of an image the largest copy."""

        return urljoin(f"{self.base}/", COPY.sub("/content/images/", url.replace(PLACE, self.base)))

    def own_html(self, html: str) -> str:
        """HTML inside of a block, with the addresses of links as above."""

        return ADDRESS.sub(lambda match: self.target(match[0]), html)

    def load(self, url: str, alt: str) -> int:
        if not url:
            return 0
        address = self.source(url)
        number = self.files.image(address, alt)
        if not number:
            self.problem(Problem.IMAGE, address)
        return number

    # Lines.

    def line(self, node: Node) -> list[Node]:
        """The words of a block."""

        found: list[Node] = []
        for child in content.children(node):
            kind = child.get("type")
            if kind in {"text", "extended-text", "code-highlight"}:
                found.append(text(read(child, "text", str, ""), read(child, "format", int, 0)))
            elif kind == "tab":
                found.append(text("\t"))
            elif kind == "linebreak":
                found.append(fragments.line_break())
            elif kind in {"link", "autolink", "at-link"}:
                inner, url = self.line(child), child.get("url")
                found += [link(self.target(url), inner)] if isinstance(url, str) and url else inner
            elif kind not in DROPPED:
                found += self.line(child)
        return found

    def fragment(self, html: str, *, is_inside: bool = False) -> list[Node]:
        return fragments.read(self.own_html(html), is_inside=is_inside)

    def caption(self, node: Node) -> str:
        return fragments.words(node.get("caption") or "")

    # Blocks.

    def block(self, node: Node) -> Iterator[Node]:
        kind = node.get("type")
        if kind in DROPPED:
            return
        if make := self.blocks.get(str(kind)):
            yield from make(node)
        else:
            self.problem(Problem.LEFT_OUT, str(kind))

    def paragraph(self, node: Node) -> Iterator[Node]:
        # Ghost ends each text with an empty one.
        if line := self.line(node):
            yield paragraph(*line)

    def heading(self, node: Node) -> Iterator[Node]:
        if line := self.line(node):
            yield fragments.heading(read(node, "tag", str, "h2"), line)

    def quote(self, node: Node) -> Iterator[Node]:
        if line := self.line(node):
            yield fragments.quote([paragraph(*line)])

    def listing(self, node: Node) -> Iterator[Node]:
        items = []
        for item in content.children(node):
            inner = [child for child in content.children(item) if child.get("type") == "list"]
            if inner:
                items += [[block] for child in inner for block in self.listing(child)]
            else:
                items.append([paragraph(*self.line(item))])
        yield fragments.listing(read(node, "tag", str, "ul"), items, read(node, "start", int, 1))

    def image(self, node: Node) -> Iterator[Node]:
        if number := self.load(node.get("src") or "", node.get("alt") or ""):
            size = SIZES.get(node.get("cardWidth") or "", "regular")
            shown = {"image": number, "caption": self.caption(node), "size": size}
            yield {"type": "image", "version": 1, **shown}

    def gallery(self, node: Node) -> Iterator[Node]:
        found = [
            {"image": number}
            for each in read(node, "images", list, [])
            if (number := self.load(each.get("src") or "", each.get("alt") or ""))
        ]
        if found:
            shown = {"images": found, "caption": self.caption(node)}
            yield {"type": "gallery", "version": 1, **shown}

    def bookmark(self, node: Node) -> Iterator[Node]:
        about = node.get("metadata") or {}
        words = {name: about.get(name) or "" for name in ("title", "description")}
        picture = about.get("thumbnail") or ""
        url = (node.get("url") or "").replace(PLACE, self.base)
        yield {
            **{"type": "bookmark", "version": 1, "url": url, **words},
            "site": about.get("publisher") or "",
            "image": self.files.preview(self.source(picture)) if picture else 0,
        }
        yield from self.below(node)

    def below(self, node: Node) -> Iterator[Node]:
        """The caption of a block that has none here."""

        if caption := self.caption(node):
            yield paragraph(text(caption, fragments.FORMATS["em"]))

    def code(self, node: Node) -> Iterator[Node]:
        source = node.get("code")
        yield fragments.code(
            content.code_text(node) if source is None else source, node.get("language") or ""
        )
        yield from self.below(node)

    def box(self, blocks: list[Node]) -> Iterator[Node]:
        if blocks:
            yield element("infobox", blocks, position="regular")

    def callout(self, node: Node) -> Iterator[Node]:
        blocks = self.fragment(node.get("calloutText") or "", is_inside=True)
        emoji = node.get("calloutEmoji")
        if emoji and blocks and blocks[0]["type"] == "paragraph":
            blocks[0]["children"].insert(0, text(f"{emoji} "))
        yield from self.box(blocks)

    def toggle(self, node: Node) -> Iterator[Node]:
        yield from self.title(node.get("heading") or "", "h3")
        yield from self.fragment(node.get("content") or "")

    def title(self, html: str, tag: str) -> Iterator[Node]:
        if words := fragments.words(html):
            yield fragments.heading(tag, [text(words)])

    def embed(self, node: Node) -> Iterator[Node]:
        url, html = node.get("url") or "", node.get("html") or ""
        title = (node.get("metadata") or {}).get("title") or ""
        frame = FRAME_SOURCE.search(html)
        source = unescape(frame[1]) if frame else ""
        if found := self.files.embed(url):
            yield found
        elif source and content.find_video(source, content.FRAME.key):
            height = FRAME_HEIGHT.search(html)
            yield {
                **{"type": "embed", "version": 1, "url": source, "image": 0, "size": "regular"},
                **{"platform": content.FRAME.key, "title": title},
                **{"height": int(height[1]) if height else 0, "narrowHeight": 0},
            }
        elif url:
            self.problem(Problem.EMBED, url)
            words = {"title": title, "description": "", "site": "", "image": 0}
            yield {"type": "bookmark", "version": 1, "url": url, **words}
        yield from self.below(node)

    def html(self, node: Node) -> Iterator[Node]:
        source, numbers = node.get("html") or "", []
        if fragments.is_table(source):
            yield from self.fragment(source)
            return

        def stored(match: re.Match[str]) -> str:
            address = self.source(match[0])
            if not address.startswith(f"{self.base}/"):
                return match[0]
            number = self.load(address, "")
            numbers.append(number)
            return self.files.address(number) if number else address

        source = IMAGE_IN_CODE.sub(stored, source.replace(PLACE, self.base))
        source = self.own_html(source.replace(f'href="{self.base}/', f'href="{PLACE}/'))
        if not source.strip():
            return
        if len(source) > custom_html.MAX_LENGTH:
            self.problem(Problem.LEFT_OUT, "html")
            return
        images = [{"image": number} for number in dict.fromkeys(numbers) if number]
        shown = {"html": source, "images": images, "size": "regular"}
        yield {"type": "html", "version": 1, **shown, "height": 0, "narrowHeight": 0}

    def markdown_card(self, node: Node) -> Iterator[Node]:
        """The HTML that Ghost made of it, which reads Markdown a little differently."""

        html = next(self.markdown, None)
        if html is None:
            html = markdown_text.to_html(node.get("markdown") or "")
        if "<img" in html or "<iframe" in html or fragments.odd_tables(html):
            yield from self.html({"html": html})
        else:
            yield from self.fragment(html)

    def button(self, node: Node, name: str, address: str) -> Iterator[Node]:
        words, url = fragments.words(node.get(name) or ""), node.get(address) or ""
        if words and url:
            yield paragraph(link(self.target(url), [text(words)]))

    def header(self, node: Node) -> Iterator[Node]:
        yield from self.image({"src": node.get("backgroundImageSrc")})
        yield from self.title(node.get("header") or "", "h2")
        yield from self.fragment(node.get("subheader") or "")
        yield from self.button(node, "buttonText", "buttonUrl")

    def product(self, node: Node) -> Iterator[Node]:
        yield from self.image({"src": node.get("productImageSrc")})
        yield from self.title(node.get("productTitle") or "", "h3")
        yield from self.fragment(node.get("productDescription") or "")
        yield from self.button(node, "productButton", "productUrl")

    def call_to_action(self, node: Node) -> Iterator[Node]:
        yield from self.image({"src": node.get("imageUrl")})
        button = self.button(node, "buttonText", "buttonUrl") if node.get("showButton") else ()
        words = self.fragment(node.get("textValue") or "", is_inside=True)
        yield from self.box([*words, *button])

    def file(self, node: Node, name: str) -> Iterator[Node]:
        """A link, since the blog stores no files but images."""

        address = self.source(node.get("src") or "")
        words = fragments.words(node.get(name) or "") or address.rpartition("/")[2]
        self.problem(Problem.FILE, address)
        yield paragraph(link(address, [text(words)]))
        yield from self.below(node)
