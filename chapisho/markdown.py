# SPDX-License-Identifier: AGPL-3.0-or-later
"""The content of posts and pages as Markdown, which machines read more easily than HTML.

It admits the same nodes as the HTML of content.py. Every text is escaped, so it shows as written.
"""

import re
import unicodedata
from collections.abc import Callable, Iterator, Mapping
from contextlib import suppress
from itertools import groupby
from typing import Any
from urllib.parse import quote, urljoin

from chapisho.content import (
    HEADINGS,
    LANGUAGE,
    MAX_DEPTH,
    SAFE_URL,
    VIDEOS,
    ContentError,
    Picture,
    credits_of,
    children,
    code_text,
    gallery_items,
    image_id,
    read,
    read_bookmark,
    root_nodes,
)

TEXT_BLOCKS = {"paragraph", "heading", "quote", "list", "code"}
NEWLINE = re.compile(r"\r\n?|\n")
SPECIAL = re.compile(r"[\\`*_\[\]<>&~|]")
# Characters that begin a heading, a list, a divider or a table at the start of a line.
LINE_START = re.compile(r"[#+=-]|:(?=-)|\d+(?=[.)])")
# Bits of Lexical's text format. Markdown has no signs for the others, such as underlined text.
STRIKE = 4
MARKS = {STRIKE: "~~", 1: "**", 2: "*"}
CODE = 16

SIGNS = sum(MARKS) | CODE
LARGEST_NUMBER = 999_999_999

# A piece of text and those of its formats that Markdown knows.
type Run = tuple[str, int]


def escape(text: str) -> str:
    return SPECIAL.sub(r"\\\g<0>", " ".join(re.split(r"[\r\n]+", text)))


def fence(text: str, shortest: int) -> str:
    """More backticks than `text` has in a row."""

    longest = max((len(found) for found in re.findall("`+", text)), default=0)
    return "`" * max(shortest, longest + 1)


def code_block(code: str, language: str) -> str:
    ticks = fence(code, 3)
    return f"{ticks}{language}\n{code}\n{ticks}"


def code_span(text: str) -> str:
    text = " ".join(re.split(r"[\r\n]+", text))
    ticks = fence(text, 1)
    space = " " if text.startswith("`") or text.endswith("`") else ""
    return f"{ticks}{space}{text}{space}{ticks}"


def is_word(character: str) -> bool:
    """Whether Markdown takes the character for a part of a word, neither a blank nor a sign."""

    return bool(character.strip()) and unicodedata.category(character)[0] not in "PS"


def marked(runs: list[Run]) -> str:
    """The runs with their marks, except where Markdown would show a mark as a character."""

    # Neighbours with the same signs are one run, such as underlined words among bold ones.
    merged = [
        ("".join(text for text, _style in group), style)
        for style, group in groupby((run for run in runs if run[0]), lambda run: run[1])
    ]

    line, ends_marked = "", False
    for number, (text, style) in enumerate(merged):
        core = text.strip()
        if not core:
            line, ends_marked = line + escape(text), False
            continue

        # A blank at an edge moves out of the marks, which would not work next to it.
        before, after = text[: text.index(core[0])], text[len(text.rstrip()) :]
        previous = "" if before else line[-1:]
        following = "" if after or number + 1 == len(merged) else merged[number + 1][0][0]
        # The marks of two neighbours would become one row of signs.
        may_mark = before or not ends_marked
        is_code = bool(style & CODE and may_mark)
        # Between a word and another sign, a mark shows as a character.
        has_inner_signs = is_code or (style & STRIKE and style & ~STRIKE)
        if (is_word(previous) and (has_inner_signs or not is_word(core[0]))) or (
            is_word(following) and (has_inner_signs or not is_word(core[-1]))
        ):
            may_mark = False

        marks = "".join(mark for bit, mark in MARKS.items() if style & bit) if may_mark else ""
        shown = code_span(core) if is_code else escape(core)
        line += f"{escape(before)}{marks}{shown}{marks[::-1]}{escape(after)}"
        ends_marked = bool(marks or is_code) and not after
    return line


def escape_start(line: str) -> str:
    """A line that shows its first characters, instead of beginning a list or a heading."""

    found = LINE_START.match(line)
    if found is None:
        return line
    # Only the sign behind the number of a list can be escaped.
    split = found.end() if found[0].isdecimal() else 0
    return f"{line[:split]}\\{line[split:]}"


def lines_of(text: str) -> str:
    """The lines of a block, without empty ones, which would end it."""

    lines = (line.strip() for line in text.split("\n"))
    return "\\\n".join(escape_start(line) for line in lines if line)


def stack(blocks: list[str]) -> str:
    """The blocks of a list item. A list that starts with 1 and holds a word needs no blank line."""

    text = ""
    for block in blocks:
        gap = "\n" if re.match(r"(?:[-*]|1[.)]) \S", block) else "\n\n"
        text += f"{gap}{block}" if text else block
    return text


def heading(text: str, level: int) -> str:
    """A heading of a line of Markdown, or nothing without a word."""

    text = " ".join(text.split())
    # A number sign at the end would belong to the marks of the heading.
    words = text.rstrip("#")
    signs = "\\#" * (len(text) - len(words))
    return f"{'#' * level} {words}{signs}" if text else ""


def indent(text: str, first: str, others: str) -> str:
    lines = text.split("\n")
    return "\n".join([first + lines[0], *(others + line if line else "" for line in lines[1:])])


def indent_quote(text: str) -> str:
    return "\n".join(f"> {line}".rstrip() for line in text.split("\n")) if text else ""


class MarkdownRenderer:
    """Writes blocks, which a blank line separates. `base` completes the addresses."""

    def __init__(self, pictures: Mapping[int, Picture], base: str):
        self.pictures = pictures
        self.base = base
        self.media: dict[str, Callable[[dict], str]] = {
            "horizontalrule": lambda node: "---",
            "image": self.images,
            "gallery": self.images,
            "embed": self.video,
            "diagram": self.diagram,
            "bookmark": self.bookmark,
        }

    def address(self, url: str) -> str:
        with suppress(ValueError):
            url = urljoin(self.base, url)
        # Such characters would end the link, and an entity would become its character.
        url = re.sub(r"[\s\x00-\x1f\x7f<>()\\]", lambda found: quote(found[0]), url)
        return re.sub(r"&(?=#?\w+;)", "&amp;", url)

    def loose(self, nodes: list[dict], depth: int, *, in_link: bool) -> Iterator[dict]:
        """The nodes of a line, with the text of each link that cannot be one in its place."""

        if depth > MAX_DEPTH:
            raise ContentError("The content is nested too deeply.")

        for node in nodes:
            if node.get("type") not in {"link", "autolink"}:
                yield node
                continue

            can_be_one = not in_link and SAFE_URL.match(read(node, "url", str, ""))
            if can_be_one and self.inline(children(node), depth + 1, in_link=True).strip():
                yield node
            else:
                yield from self.loose(children(node), depth + 1, in_link=in_link)

    def inline(self, nodes: list[dict], depth: int, *, in_link: bool = False) -> str:
        """The nodes of a line. A line break is a newline, as are the edges of pasted blocks."""

        line = ""
        found = self.loose(nodes, depth, in_link=in_link)
        for is_text, group in groupby(found, lambda node: node.get("type") in {"text", "tab"}):
            if is_text:
                line += marked(
                    [
                        (read(node, "text", str, ""), read(node, "format", int, 0) & SIGNS)
                        for node in group
                    ]
                )
                continue

            for node in group:
                kind = node.get("type")
                if kind == "linebreak":
                    line += "\n"
                elif kind in {"link", "autolink"}:
                    link = self.link(node, depth)
                    # An exclamation mark would turn the link into an image.
                    if link[0] == "[" and line.endswith("!"):
                        line = f"{line[:-1]}\\!"
                    line += link
                elif kind in TEXT_BLOCKS or kind == "listitem":
                    line += f"\n{self.inline(children(node), depth + 1, in_link=in_link)}\n"
                else:
                    raise ContentError(f"Unexpected node {kind!r}.")
        return line

    def link(self, node: dict, depth: int) -> str:
        text = self.inline(children(node), depth + 1, in_link=True)
        core = " ".join(text.split())
        before, after = (" " if edge.isspace() else "" for edge in (text[0], text[-1]))
        return f"{before}[{core}]({self.address(read(node, 'url', str, ''))}){after}"

    def flow(self, node: dict, depth: int) -> list[str]:
        """The blocks of a node that may hold loose lines too."""

        blocks = []
        for is_block, group in groupby(
            children(node), lambda child: child.get("type") in TEXT_BLOCKS
        ):
            if is_block:
                blocks += self.sequence(list(group), depth + 1)
            else:
                blocks.append(lines_of(self.inline(list(group), depth + 1)))
        return [block for block in blocks if block]

    def sequence(self, nodes: list[dict], depth: int, *, media: bool = False) -> Iterator[str]:
        """The blocks that show something. Two lists in a row get different signs.

        Only the top level holds `media`, as in the HTML.
        """

        previous, was_second = None, False
        for node in nodes:
            tag = node.get("tag") if node.get("type") == "list" else None
            is_second = tag is not None and tag == previous and not was_second
            if media and node.get("type") in self.media:
                text = self.media[node["type"]](node)
            else:
                text = self.block(node, depth, is_second=is_second)
            if text:
                previous, was_second = tag, is_second
                yield text

    def block(self, node: dict, depth: int, *, is_second: bool) -> str:
        if depth > MAX_DEPTH:
            raise ContentError("The content is nested too deeply.")

        kind = node.get("type")
        if kind == "paragraph":
            return lines_of(self.inline(children(node), depth))
        if kind == "heading":
            return self.heading(node, depth)
        if kind == "quote":
            return indent_quote("\n\n".join(self.flow(node, depth)))
        if kind == "list":
            return self.listing(node, depth, is_second=is_second)
        if kind == "code":
            return self.code(node)
        raise ContentError(f"Unexpected node {kind!r}.")

    def heading(self, node: dict, depth: int) -> str:
        tag = HEADINGS.get(read(node, "tag", str, ""))
        if tag is None:
            raise ContentError("Unknown heading.")

        return heading(self.inline(children(node), depth), int(tag[1]))

    def code(self, node: dict) -> str:
        code, language = NEWLINE.sub("\n", code_text(node)), node.get("language")
        known = isinstance(language, str) and LANGUAGE.fullmatch(language)
        return code_block(code, language if known else "")

    def listing(self, node: dict, depth: int, *, is_second: bool) -> str:
        tag = read(node, "tag", str, "")
        if tag not in {"ul", "ol"}:
            raise ContentError("Unknown list.")

        items: list[list[str]] = []
        for item in children(node):
            if item.get("type") != "listitem":
                raise ContentError(f"Unexpected node {item.get('type')!r} in a list.")

            inner = children(item)
            blocks = self.flow(item, depth)
            # Lexical puts a nested list into an item of its own.
            if items and inner and all(child.get("type") == "list" for child in inner):
                items[-1] += blocks
            else:
                items.append(blocks)

        start = read(node, "start", int, 1)
        if not 0 <= start <= LARGEST_NUMBER - len(items):
            start = 1

        lines = []
        for number, item in enumerate(items, start):
            # A row of signs without a word would become a divider.
            if not item:
                continue

            if tag == "ul":
                sign = "* " if is_second else "- "
            else:
                sign = f"{number}) " if is_second else f"{number}. "
            lines.append(indent(stack(item), sign, " " * len(sign)))
        return "\n".join(lines)

    def image(self, node: dict) -> str:
        picture = self.pictures.get(image_id(node))
        if picture is None:
            return ""
        return f"![{escape(picture.alt)}]({self.address(picture.src)})"

    def video(self, node: dict) -> str:
        url = read(node, "url", str, "")
        if not SAFE_URL.match(url):
            return ""
        names = (name for _provider, name, pattern in VIDEOS if pattern.fullmatch(url))
        name = next(names, "")
        if name and (title := read(node, "title", str, "")):
            name = f"{name}: {escape(title)}"
        return f"[{name or escape(url)}]({self.address(url)})"

    def bookmark(self, node: dict) -> str:
        found = read_bookmark(node)
        if found is None:
            return ""

        url, title, others = found
        link = f"[{escape(title)}]({self.address(url)})"
        return lines_of("\n".join([link, *map(escape, others)]))

    def diagram(self, node: dict) -> str:
        code = NEWLINE.sub("\n", read(node, "code", str, "").strip())
        caption = lines_of(escape(read(node, "caption", str, "")))
        block = code_block(code, "mermaid") if code else ""
        return f"{block}\n\n{caption}" if block and caption else block

    def images(self, node: dict) -> str:
        """An image or a gallery with its caption and the credits."""

        items = gallery_items(node) if node["type"] == "gallery" else [node]
        images = "\n".join(image for item in items if (image := self.image(item)))
        names = [
            f"[{escape(name)}]({self.address(url)})" if url else escape(name)
            for name, url in credits_of(items, self.pictures)
        ]
        caption = escape(read(node, "caption", str, ""))
        below = lines_of(" · ".join(part for part in [caption, *names] if part))
        return f"{images}\n\n{below}" if images and below else images


def markdown(content: Any, pictures: Mapping[int, Picture], base: str) -> str:
    """The Markdown of an editor state. Raises ContentError for anything else."""

    blocks = MarkdownRenderer(pictures, base).sequence(root_nodes(content), 0, media=True)
    return "\n\n".join(block for block in blocks if block)
