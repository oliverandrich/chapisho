# SPDX-License-Identifier: AGPL-3.0-or-later
"""The export of a Ghost blog: its posts and pages, and their texts as blocks of the editor.

Ghost keeps a text as Lexical's JSON too. Its own nodes are those of
https://github.com/TryGhost/Koenig/tree/main/packages/kg-default-nodes/src/nodes.
The export names images by their addresses. importing.py loads them, and each link to them too.
"""

import json
import re
from collections.abc import Callable, Iterator
from html import unescape
from typing import Any
from urllib.parse import urljoin

from chapisho import content, fragments, markdown_text, old_blogs
from chapisho.content import read
from chapisho.fragments import Node, element, link, paragraph, text
from chapisho.old_blogs import Files, Problem

# Stands for the address of the blog in each link to itself.
PLACE = "__GHOST_URL__"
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


def read_entries(files: list[bytes]) -> list[dict[str, Any]]:
    """The entries of the export, oldest first. Raises ValueError or another error of UNREADABLE."""

    found = json.loads(files[0])
    # The export of the API has no "db" around it.
    return list(_entries(found["db"][0]["data"] if "db" in found else found["data"]))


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
        lexical, html = post.get("lexical") or "", post.get("html") or ""
        is_public = post.get("status") == "published"
        for_members = is_public and (post.get("visibility") or "public") != "public"
        is_old = html.strip() and not lexical
        yield {
            # Nothing but a line of the report comes of an entry with these.
            "refusal": [Problem.FORMAT.value, ""] if is_old else [],
            "is_page": post.get("type") == "page",
            "title": post.get("title") or "",
            "slug": post["slug"],
            "key": post["slug"],
            "paths": [],
            "is_public": is_public,
            "hidden": Problem.MEMBERS.value if for_members else "",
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
            "text": lexical,
            # Holds what became of the blocks with Markdown.
            "html": html,
        }


class Translator(old_blogs.Translator):
    """Turns the JSON of one text."""

    image_in_code = IMAGE_IN_CODE

    def __init__(self, base: str, files: Files, data: dict[str, Any]) -> None:
        super().__init__(base, files, data)
        self.markdown = iter(CARD_IN_HTML.findall(data["html"]))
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

    def translate(self, source: str) -> dict[str, Any]:
        nodes = content.root_nodes(json.loads(source))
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
        return urljoin(f"{self.base}/", COPY.sub("/content/images/", url.replace(PLACE, self.base)))

    def own_html(self, html: str) -> str:
        html = html.replace(f'href="{self.base}/', f'href="{PLACE}/')
        return ADDRESS.sub(lambda match: self.target(match[0]), html)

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
        yield from self.below(self.caption(node))

    def code(self, node: Node) -> Iterator[Node]:
        source = node.get("code")
        yield fragments.code(
            content.code_text(node) if source is None else source, node.get("language") or ""
        )
        yield from self.below(self.caption(node))

    def callout(self, node: Node) -> Iterator[Node]:
        blocks = self.fragment(node.get("calloutText") or "", is_inside=True)
        emoji = node.get("calloutEmoji")
        if emoji and blocks and blocks[0]["type"] == "paragraph":
            blocks[0]["children"].insert(0, text(f"{emoji} "))
        yield from self.box(blocks)

    def toggle(self, node: Node) -> Iterator[Node]:
        yield from self.title(node.get("heading") or "", "h3")
        yield from self.fragment(node.get("content") or "")

    def embed(self, node: Node) -> Iterator[Node]:
        title, html = (node.get("metadata") or {}).get("title") or "", node.get("html") or ""
        frame, height = FRAME_SOURCE.search(html), FRAME_HEIGHT.search(html)
        yield from self.embedded(
            node.get("url") or "",
            title,
            frame=unescape(frame[1]) if frame else "",
            height=int(height[1]) if height else 0,
        )
        yield from self.below(self.caption(node))

    def html(self, node: Node) -> Iterator[Node]:
        yield from self.custom((node.get("html") or "").replace(PLACE, self.base))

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
        yield self.file_link(node.get("src") or "", fragments.words(node.get(name) or ""))
        yield from self.below(self.caption(node))
