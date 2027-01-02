# SPDX-License-Identifier: AGPL-3.0-or-later
"""Markdown as blocks of the editor. Nothing keeps the Markdown itself."""

from django.utils.html import format_html
from markdown_it import MarkdownIt
from markdown_it.token import Token

from chapisho import content, fragments
from chapisho.fragments import Node

# Characters. A novel has more, but nobody pastes one.
MAX_LENGTH = 200_000


# By default, the parser drops what is nested deeper than 20 levels, without a word.
PARSER = MarkdownIt("commonmark", {"maxNesting": 200}).enable(["table", "strikethrough"])


def to_html(source: str) -> str:
    """Includes the HTML of the source as it is, so nobody may see the result unchecked."""

    return PARSER.render(source)


def blocks(source: str) -> list[Node]:
    """Raises ContentError for what the blog could not show."""

    tokens = PARSER.parse(source)
    for token in tokens:
        link_images(token.children or [])

    html = PARSER.renderer.render(tokens, PARSER.options, {})
    found = [drawn(node) for node in fragments.read(html)]
    content.render({"root": {"type": "root", "children": found}}, {})
    return found


def link_images(line: list[Token]) -> None:
    """The blog shows no images of other servers, so a link leads to each, or its own one stays."""

    is_linked = False
    for token in line:
        if token.type in {"link_open", "link_close"}:
            is_linked = token.type == "link_open"
        elif token.type == "image":
            address = token.attrGet("src")
            words = token.content or address
            form = "{1}" if is_linked else '<a href="{0}">{1}</a>'
            token.type, token.content = "html_inline", format_html(form, address, words)


def drawn(node: Node) -> Node:
    """A diagram instead of code in the language of one."""

    if node["type"] != "code" or node["language"] != "mermaid":
        return node
    code = content.code_text(node)
    return {
        "type": "diagram",
        "version": 1,
        "code": code,
        "caption": "",
        "alt": "",
        "size": "regular",
    }
