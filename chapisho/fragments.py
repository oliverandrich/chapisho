# SPDX-License-Identifier: AGPL-3.0-or-later
"""The editor's nodes, and simple HTML of another blog as such nodes.

It knows what people write in a text, not whole pages. Anything else leaves its words.
"""

import re
from collections.abc import Iterable, Iterator
from itertools import groupby
from typing import Any, NamedTuple

from chapisho import content
from chapisho.microformats import INLINE, UNREAD, Element, Reader

type Node = dict[str, Any]

FORMATS = {name: bit for bit, name in content.FORMATS.items()}
FORMATS |= {"b": 1, "i": 2, "del": 4, "strike": 4}
ALIGNMENT = re.compile(r"text-align:\s*(\w+)", re.IGNORECASE)
# No-break spaces stay.
BLANKS = re.compile(r"[ \t\r\n\f]+")


def element(kind: str, children: Iterable[Node], **fields: Any) -> Node:
    shape = {"direction": None, "format": "", "indent": 0, "version": 1}
    return {"type": kind, **shape, **fields, "children": [*children]}


def text(words: str, style: int = 0) -> Node:
    plain = {"detail": 0, "mode": "normal", "style": "", "version": 1}
    return {"type": "text", "text": words, "format": style, **plain}


def line_break() -> Node:
    return {"type": "linebreak", "version": 1}


def rule() -> Node:
    return {"type": "horizontalrule", "version": 1}


def paragraph(*children: Node) -> Node:
    return element("paragraph", children)


def heading(tag: str, children: Iterable[Node]) -> Node:
    return element("heading", children, tag=content.HEADINGS.get(tag, "h2"))


def quote(blocks: Iterable[Node]) -> Node:
    return element("quote-container", blocks)


def link(url: str, children: Iterable[Node]) -> Node:
    return element("link", children, url=url, rel=None, target=None, title=None)


def code(source: str, language: str = "") -> Node:
    """A block of code. The highlighter knows a language by its name in lower case."""

    lines: list[Node] = []
    for number, line in enumerate(source.strip("\n").split("\n")):
        lines += [line_break()] if number else []
        lines += [text(line)] if line else []
    name = language.strip().lower()
    return element("code", lines, language=name if content.LANGUAGE.fullmatch(name) else None)


def listing(tag: str, items: Iterable[list[Node]], start: int = 1) -> Node:
    """A list of items with the blocks inside each. Lexical gives a nested list its own item."""

    nodes: list[Node] = []
    for blocks in items:
        words: list[Node] = []
        for block in blocks:
            if block["type"] != "list":
                words += [line_break()] if words else []
                words += block.get("children", [])
        inner = [[block] for block in blocks if block["type"] == "list"]
        nodes += (element("listitem", children) for children in ([words] if words else []) + inner)

    for number, node in enumerate(nodes, start):
        node["value"] = number
    kind = "number" if tag == "ol" else "bullet"
    return element("list", nodes, listType=kind, start=start, tag=tag)


class Run(NamedTuple):
    """Words with one look. Without words, it is a line break."""

    words: str
    style: int
    url: str


def read(html: str, *, is_inside: bool = False) -> list[Node]:
    """The blocks of an HTML fragment. Inside of a box, there are fewer kinds."""

    return list(blocks(tree(html), is_inside=is_inside))


def words(html: str) -> str:
    """The HTML of a caption or a title as one plain line."""

    return words_of(*tree(html).children)


def words_of(*children: Element | str) -> str:
    return content.one_line("".join(run.words or " " for run in runs(*children)))


def tree(html: str) -> Element:
    reader = Reader()
    reader.feed(content.UNSTORABLE.sub("", html))
    reader.close()
    return reader.page


def blocks(parent: Element, *, is_inside: bool = False) -> Iterator[Node]:
    """The blocks of an element. `is_inside` leaves out what no quote, list or box may hold."""

    for is_line, group in groupby(parent.children, is_inline):
        if is_line:
            if line := nodes_of(tidy(runs(*group))):
                yield paragraph(*line)
            continue
        for child in group:
            yield from block(child, is_inside=is_inside)  # ty: ignore[invalid-argument-type]


def is_inline(child: Element | str) -> bool:
    return isinstance(child, str) or child.name in INLINE or child.name == "br"


def block(found: Element, *, is_inside: bool) -> Iterator[Node]:
    if found.name in UNREAD:
        return
    if found.name == "hr":
        if not is_inside:
            yield rule()
    elif found.name == "table" and not is_inside and (made := table(found)):
        yield made
    elif found.name == "pre":
        yield code("".join(each for each in found.walk() if isinstance(each, str)), language(found))
    elif found.name in content.HEADINGS:
        if line := nodes_of(tidy(runs(*found.children))):
            yield heading(found.name, line)
    elif found.name in {"ul", "ol"}:
        items = [list(blocks(each, is_inside=True)) for each in elements(found)]
        start = found.attributes.get("start", "")
        if any(items):
            yield listing(found.name, items, int(start) if start.isdecimal() else 1)
    elif found.name == "blockquote":
        if inner := list(blocks(found, is_inside=True)):
            yield quote(inner)
    else:
        yield from blocks(found, is_inside=is_inside)


def table(found: Element) -> Node | None:
    """A table of simple cells, or None for one that the editor could not show as it is."""

    if not is_simple(found):
        return None

    rows = rows_of(found)
    firsts = first_cells(rows)
    # A header column may begin below the header row.
    has_column = any(cell and cell.name == "th" for cell in firsts[1:])
    return element(
        "table",
        (
            element(
                "tablerow",
                (
                    table_cell(
                        cell,
                        is_top=row.is_head or number == 0,
                        is_first=has_column and cell is firsts[number],
                        height=row.height(cell),
                    )
                    for cell in row.cells
                ),
            )
            for number, row in enumerate(rows)
        ),
    )


def elements(parent: Element) -> list[Element]:
    return [each for each in parent.children if isinstance(each, Element)]


class Row(NamedTuple):
    is_head: bool
    cells: list[Element]
    # The rows from this one to the end of the head or the body.
    below: int

    def height(self, cell: Element) -> int:
        """How many rows the cell covers. A browser cuts it off at the end of its part."""

        return min(span(cell, "rowspan"), self.below)


def rows_of(found: Element) -> list[Row]:
    # A colgroup holds no cells.
    parts = [part for part in elements(found) if part.name != "colgroup"]
    result = []
    # Rows outside of a head or a body form one part, as long as they stand together.
    for name, group in groupby(parts, lambda part: "tr" if part.name == "tr" else id(part)):
        members = list(group)
        rows = members if name == "tr" else elements(members[0])
        kept: list[list[Element]] = []
        covered = 0
        for cells in map(elements, rows):
            # Every place of a row without cells may belong to those above.
            if cells or covered:
                kept.append(cells)
            covered = max([0, covered - 1, *(span(cell, "rowspan") - 1 for cell in cells)])

        is_head = members[0].name == "thead"
        result += [Row(is_head, cells, len(kept) - number) for number, cells in enumerate(kept)]
    return result


def first_cells(rows: list[Row]) -> list[Element | None]:
    """The cell of each row in the first column. A row below a merged cell has none there."""

    found: list[Element | None] = []
    covered = 0
    for row in rows:
        first = row.cells[0] if row.cells and not covered else None
        found.append(first)
        covered = row.height(first) - 1 if first else max(0, covered - 1)
    return found


def span(cell: Element, name: str) -> int:
    """How many rows or columns a cell covers, or 0 for a value that is no such number."""

    value = cell.attributes.get(name, "1").strip()
    number = int(value) if value.isascii() and value.isdecimal() and len(value) < 5 else 0
    return number if number <= content.MAX_SPAN else 0


def is_simple(found: Element) -> bool:
    """Whether the table has nothing but cells with words."""

    parts = {part.name for part in elements(found)}
    cells = [cell for row in rows_of(found) for cell in row.cells]
    return (
        bool(cells)
        and parts <= {"colgroup", "thead", "tbody", "tfoot", "tr"}
        and all(cell.name in {"td", "th"} and is_simple_cell(cell) for cell in cells)
    )


def is_simple_cell(cell: Element) -> bool:
    inside = {each.name for each in cell.walk() if isinstance(each, Element)}
    has_spans = all(span(cell, name) for name in ("colspan", "rowspan"))
    return has_spans and inside <= (INLINE - {"img"}) | {"br", "p", "div"}


def table_cell(cell: Element, *, is_top: bool, is_first: bool, height: int) -> Node:
    header = 0
    if cell.name == "th":
        header = content.HEADER_ROW * is_top + content.HEADER_COLUMN * is_first
        header = header or content.HEADER_ROW
    align = ALIGNMENT.search(cell.attributes.get("style", ""))
    name = align[1].lower() if align else cell.attributes.get("align", "")
    own = {"$": {"align": name}} if name in {"center", "right"} else {}
    spans = {"colSpan": span(cell, "colspan"), "rowSpan": height}
    # As Lexical stores it, without a span of one.
    spans = {name: value for name, value in spans.items() if value > 1}
    lines = list(blocks(cell)) or [paragraph()]
    return element("tablecell", lines, headerState=header, **spans, **own)


def odd_tables(html: str) -> bool:
    """Whether the HTML has a table that is more than its cells."""

    found = [each for each in tree(html).walk() if isinstance(each, Element)]
    return any(not is_simple(each) for each in found if each.name == "table")


def is_table(html: str) -> bool:
    """Whether the HTML is one simple table and nothing else."""

    found = only_element(html)
    return found is not None and found.name == "table" and is_simple(found)


def only_element(html: str) -> Element | None:
    """The element that the HTML consists of, or None if there is anything beside it."""

    parts = [each for each in tree(html).children if isinstance(each, Element) or each.strip()]
    return parts[0] if len(parts) == 1 and isinstance(parts[0], Element) else None


def language(pre: Element) -> str:
    """The language that Markdown and most other programs name in a class."""

    inside = [each for each in pre.walk() if isinstance(each, Element)]
    classes = [name for each in [pre, *inside] for name in each.classes]
    found = [name for name in classes if name.startswith("language-")]
    return found[0].removeprefix("language-") if found else ""


def runs(*children: Element | str, style: int = 0, url: str = "") -> Iterator[Run]:
    for child in children:
        if isinstance(child, str):
            yield Run(child, style, url)
        elif child.name == "br":
            yield Run("", 0, "")
        elif child.name not in UNREAD:
            look = style | FORMATS.get(child.name, 0)
            target = child.attributes.get("href", "").strip() if child.name == "a" else url
            yield from runs(*child.children, style=look, url=target)


def tidy(found: Iterable[Run]) -> list[Run]:
    """The runs with blanks as a browser shows them: one between words, and none at an edge."""

    line: list[Run] = []
    for run in found:
        is_start = not line or not line[-1].words
        words = BLANKS.sub(" ", run.words)
        if is_start or line[-1].words.endswith(" "):
            words = words.removeprefix(" ")
        if words or (not run.words and not is_start):
            line.append(run._replace(words=words))

    while line and not line[-1].words.strip(" "):
        line.pop()
    return [*line[:-1], line[-1]._replace(words=line[-1].words.rstrip(" "))] if line else []


def nodes_of(line: list[Run]) -> list[Node]:
    nodes: list[Node] = []
    for url, group in groupby(line, lambda run: run.url):
        inner = [text(run.words, run.style) if run.words else line_break() for run in group]
        nodes += [link(url, inner)] if url else inner
    return nodes
