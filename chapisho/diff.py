# SPDX-License-Identifier: AGPL-3.0-or-later
"""The differences between two texts, as HTML with <ins> and <del>.

It compares the rendered blocks. What the editor rewrites in its JSON without an effect for
readers is therefore no difference.
"""

import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import NamedTuple

from django.utils.safestring import SafeString, mark_safe

from chapisho.content import RenderedBlock

# The renderer escapes every angle bracket of a text and of an attribute.
PIECE = re.compile(r"(?P<tag><[^>]*>)|(?P<space>\s+)|(?P<word>(?:&#?\w+;|[\w'’])+|.)", re.DOTALL)
LINE = "<br>"
LINK = re.compile(r'<a href="([^"]*)"')
LINE_TAG = re.compile(
    r"</?(?:p|li|ul|ol|blockquote|figure|figcaption|br|h[1-6]|table|thead|tbody|tr|th|td)\b"
)

# How much two blocks must have in common to count as one that changed.
SIMILARITY = 0.5
# Beyond these, a rewritten text would keep the server busy. It counts as replaced then.
MAX_PAIRS = 10_000
MAX_WORD_PAIRS = 4_000_000


class Word(NamedTuple):
    text: str
    # What separates it from the word before: nothing, a space or a line break.
    gap: str


@dataclass
class Part:
    """A block of the comparison: same, added, removed, changed or restyled."""

    kind: str
    html: SafeString
    # The addresses of the links that differ, since no reader sees them in the text.
    old_links: list[SafeString] = field(default_factory=list)
    new_links: list[SafeString] = field(default_factory=list)


def words(html: str) -> list[Word]:
    found, gap = [], ""
    for piece in PIECE.finditer(html):
        if piece["word"]:
            found.append(Word(piece["word"], gap))
            gap = ""
        elif piece["space"]:
            gap = gap or " "
        elif LINE_TAG.match(piece["tag"]):
            gap = LINE
    return found


def struck(removed: list[Word]) -> str:
    first, *others = removed
    return f"<del>{first.text}{''.join(word.gap + word.text for word in others)}</del>"


def mark_words(old: str, new: str) -> SafeString:
    """The HTML of `new` with the words that `old` lacks marked, and the removed ones in between."""

    before, after = words(old), words(new)
    if not after:
        return mark_safe(struck(before) if before else "")

    added: set[int] = set()
    # What stands in front of a word, and what follows it.
    leading: dict[int, str] = {}
    trailing: dict[int, str] = {}
    texts = [word.text for word in before], [word.text for word in after]
    for kind, i, i_end, j, j_end in SequenceMatcher(None, *texts, autojunk=False).get_opcodes():
        if kind == "equal":
            continue

        added.update(range(j, j_end))
        if i == i_end:
            continue

        gap = before[i_end].gap if i_end < len(before) else LINE
        begins_line = before[i].gap == LINE and gap != LINE
        if j == j_end and j > 0 and not begins_line:
            trailing[j - 1] = before[i].gap + struck(before[i:i_end])
        else:
            leading[j] = struck(before[i:i_end]) + (" " if j < j_end else gap)

    return mark_safe("".join(marked(new, added, leading, trailing)))


def marked(
    html: str, added: set[int], leading: dict[int, str], trailing: dict[int, str]
) -> Iterator[str]:
    """The pieces of the HTML. Neighbouring words share an <ins>, which never holds a tag.

    Removed words stand outside the links and formats around their neighbour.
    """

    number, is_open = 0, False
    # A space after a new word, the elements that begin before a word, and what follows one.
    space = opened = after = ""
    for piece in PIECE.finditer(html):
        tag = piece["tag"] or ""
        is_inline = bool(tag) and not LINE_TAG.match(tag)
        if piece["space"] and is_open:
            space = piece["space"]
            continue

        if is_open and not (piece["word"] and number in added):
            yield "</ins>"
            is_open = False
        if is_inline and tag.startswith("</"):
            yield space + opened + tag
            space = opened = ""
            continue

        yield after + space
        after = space = ""
        if is_inline:
            opened += tag
            continue
        if not piece["word"]:
            yield opened + piece[0]
            opened = ""
            continue

        yield leading.get(number, "") + opened
        opened = ""
        if number in added and not is_open:
            yield "<ins>"
            is_open = True
        yield piece["word"]
        after = trailing.get(number, "")
        number += 1
    if is_open:
        yield "</ins>"
    yield after + space + opened


def compare_blocks(old: list[RenderedBlock], new: list[RenderedBlock]) -> list[Part]:
    parts: list[Part] = []
    keys = [block.key for block in old], [block.key for block in new]
    for kind, i, i_end, j, j_end in SequenceMatcher(None, *keys, autojunk=False).get_opcodes():
        if kind == "equal":
            parts += [Part("same", block.html) for block in new[j:j_end]]
        else:
            parts += compare_changed(old[i:i_end], new[j:j_end])
    return parts


def compare_changed(old: list[RenderedBlock], new: list[RenderedBlock]) -> Iterator[Part]:
    i = j = 0
    for i_pair, j_pair in [*pairs(old, new), (len(old), len(new))]:
        yield from (Part("removed", block.html) for block in old[i:i_pair])
        yield from (Part("added", block.html) for block in new[j:j_pair])
        if i_pair < len(old):
            yield compare_texts(old[i_pair].html, new[j_pair].html)
        i, j = i_pair + 1, j_pair + 1


def compare_texts(old: SafeString, new: SafeString) -> Part:
    links = [[mark_safe(url) for url in LINK.findall(html)] for html in (old, new)]
    old_links = [url for url in links[0] if url not in links[1]]
    new_links = [url for url in links[1] if url not in links[0]]
    is_same = [word.text for word in words(old)] == [word.text for word in words(new)]
    if is_same and not old_links and not new_links:
        return Part("restyled", new)
    return Part("changed", mark_words(old, new), old_links, new_links)


def pairs(old: list[RenderedBlock], new: list[RenderedBlock]) -> list[tuple[int, int]]:
    """The blocks that are versions of each other, in the order of both texts."""

    if not old or not new or len(old) * len(new) > MAX_PAIRS:
        return []

    counts = [
        [Counter(word.text for word in words(block.html)) if block.is_text else None for block in x]
        for x in (old, new)
    ]
    # best[i][j] is the most that the blocks from i and j on have in common.
    likeness = [[similarity(a, b) for b in counts[1]] for a in counts[0]]
    best = [[0.0] * (len(new) + 1) for _row in range(len(old) + 1)]
    for i in reversed(range(len(old))):
        for j in reversed(range(len(new))):
            together = likeness[i][j] + best[i + 1][j + 1] if likeness[i][j] else 0.0
            best[i][j] = max(together, best[i + 1][j], best[i][j + 1])

    found, i, j = [], 0, 0
    while i < len(old) and j < len(new):
        if best[i][j] == best[i + 1][j]:
            i += 1
        elif best[i][j] == best[i][j + 1]:
            j += 1
        else:
            found.append((i, j))
            i, j = i + 1, j + 1
    return found


def similarity(old: Counter[str] | None, new: Counter[str] | None) -> float:
    """The share of common words, or 0 for blocks that are not worth a comparison."""

    if not old or not new or old.total() * new.total() > MAX_WORD_PAIRS:
        return 0.0
    share = 2 * (old & new).total() / (old.total() + new.total())
    return share if share >= SIMILARITY else 0.0
