# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a post looks like on Mastodon, where a status has few characters and no HTML."""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from email.message import Message
from typing import Any

from chapisho import content
from chapisho.microformats import parse
from chapisho.models import Entry, Post
from chapisho.social_posts import parts_of

ADDRESS = re.compile(r"https?://[^\s()]+", re.IGNORECASE)
SCHEME = re.compile(r"^https?://", re.IGNORECASE)
# The end of a sentence, before a blank or a new line.
SENTENCE_END = re.compile(r"[.!?…][\"”“»«’')]*(?=\s)")
# A name without its server means somebody on the server of the blog's account.
LOCAL_NAME = re.compile(r"(?<![\w/@.])@(?=\w)(?![\w.-]+@[\w-]+\.\w)")
# Takes no room and keeps Mastodon from reading a name.
WORD_JOINER = "\u2060"
CODE = re.compile(r"<pre.*?</pre>", re.DOTALL)
QUOTE_SOURCE = re.compile(
    r"""(<figure class="quote">.*?)<figcaption>(.*?)</figcaption>""", re.DOTALL
)
# The rules of Mastodon, which hold for every server, also for one that admits more.
MAX_CHARACTERS = 500
MAX_IMAGES = 4
# What an address counts, whatever its length.
PER_ADDRESS = 23
# A post of these alone says everything on Mastodon too.
PLAIN = {"paragraph", "heading", "list", "quote", "quote-container", "horizontalrule"}
# The status of a note brings its images as well.
WITH_IMAGES = PLAIN | {"image", "gallery"}


@dataclass(frozen=True)
class StatusText:
    text: str
    # Their numbers, in order.
    images: list[int]
    # The address of the status that this one answers.
    answers: str = ""


def compose(
    post: Post,
    *,
    url: str,
    tags: Iterable[str],
    own: str = "",
    mention: str | None = None,
    is_public: bool = True,
) -> StatusText:
    """The status for a post: of what readers see, or of the working copy.

    `own` replaces the words and the hashtags. `mention` is the name of the person whom the post
    answers, as the server calls them, or empty if the server does not find their status.
    """

    title, state = post.title, post.content
    if is_public:
        title, state = post.public_title, post.public_content

    images = []
    if post.kind in {Post.Kind.NOTE, Post.Kind.PHOTO}:
        placed = content.placed_image_ids(state)
        images = [number for number, _title in content.shown_image_ids(state) if number in placed]
        images = list(dict.fromkeys(images))

    answered = None
    if post.kind != Post.Kind.LINK and post.reference_kind == Post.Reference.REPLY:
        answered = content.MASTODON.pattern.fullmatch(post.reference)
    if answered and mention is None:
        name = answered["author"]
        mention = name if "@" in name[1:] else f"{name}@{answered['host']}"
    is_answer = bool(answered and mention)

    links = [url]
    words = own.strip()
    if not words:
        words = LOCAL_NAME.sub(
            f"@{WORD_JOINER}", automatic_words(post, title, state, is_public=is_public)
        )
    elif url in words:
        links = []

    if post.kind in {Post.Kind.NOTE, Post.Kind.LINK} and not own.strip():
        kinds = {node.get("type") for node in content.root_nodes(state)}
        others = [post.reference] if post.reference and not is_answer else []
        shown = PLAIN if post.kind == Post.Kind.LINK else WITH_IMAGES
        is_whole = kinds <= shown and len(images) <= MAX_IMAGES
        # Mastodon shows a card for the first address alone.
        links = others if is_whole else [*others, url]
    elif post.kind == Post.Kind.LINK:
        links = [post.reference, *links]

    start = f"{mention} " if is_answer and mention not in words else ""
    names = [] if own.strip() else tags
    text = fitted(start, words, links, names)
    if text is None:
        # Readers find the rest on the blog.
        if url not in links:
            links = [*links, url]
        text = fitted(start, words, links, names, may_cut=True) or ""
    return StatusText(text, images[:MAX_IMAGES], post.reference if is_answer else "")


def automatic_words(post: Post, title: str, state: Any, *, is_public: bool) -> str:
    html = content.render(state, {})
    if post.kind == Post.Kind.ARTICLE:
        chosen = post.public_excerpt if is_public else post.excerpt
        return joined([title, chosen or content.teaser(html, Entry.EXCERPT_LENGTH)])

    text = plain_lines(html)
    if post.kind == Post.Kind.LINK:
        # The card shows the title of the other page.
        return text or title
    return joined([title, text])


def plain_lines(html: str) -> str:
    """The words with their paragraphs, and each address behind the words that lead there."""

    html = QUOTE_SOURCE.sub("\\1<p>\u2014 \\2</p>", html)
    html = content.CAPTION.sub("", html).replace("<li>", "<li>• ")
    html = CODE.sub(lambda match: match[0].replace("\n", "<br>"), html)
    words = []
    for part in parts_of(parse(html.encode(), Message())):
        text, url = part["text"], part["url"]
        if not url:
            words.append(text)
        elif SCHEME.sub("", text.strip()).rstrip("/") == SCHEME.sub("", url).rstrip("/"):
            words.append(url)
        else:
            words.append(f"{text} ({url})")
    return "".join(words).strip()


def fitted(
    start: str,
    words: str,
    links: list[str],
    tags: Iterable[str],
    *,
    may_cut: bool = False,
) -> str | None:
    """The whole status, or None if its words do not fit."""

    ending = joined(["\n".join(links), fitting_tags(tags)])
    room = MAX_CHARACTERS - weight(joined([start + "x", ending])) + 1
    if weight(words) > room:
        if not may_cut:
            return None
        words = cut(words, room)
    return joined([(start + words).strip(), ending])


def joined(parts: Iterable[str]) -> str:
    return "\n\n".join(part for part in parts if part)


def weight(text: str) -> int:
    """How many characters the server counts."""

    return len(ADDRESS.sub("x" * PER_ADDRESS, text))


def cut(text: str, room: int) -> str:
    """The first sentences that fit, or the first words if the sentences are long."""

    if weight(text) <= room:
        return text

    size = max(room, 0)
    while size:
        found = shortened(text, size)
        excess = weight(found) - room
        if excess <= 0:
            return found
        size = max(size - excess, 0)
    return ""


def shortened(text: str, size: int) -> str:
    # With the character behind it, which shows whether a sentence or a word ends there.
    ends = [match.end() for match in SENTENCE_END.finditer(text[: size + 1])]
    if ends and ends[-1] >= size / 2:
        return text[: ends[-1]]

    start = text[: size - 1]
    words = re.match(r"(.*\S)\s", text[:size], re.DOTALL)
    return f"{(words[1] if words else start).rstrip()}…"


def hashtag(name: str) -> str:
    """A tag as one word. Mastodon reads none that consists of digits."""

    words = re.findall(r"\w+", name)
    if len(words) > 1:
        words = [word[0].upper() + word[1:] for word in words]
    word = "".join(words)
    return "" if not word or word.isdecimal() else f"#{word}"


def fitting_tags(names: Iterable[str]) -> str:
    """The hashtags, which take a third of the room at most."""

    found = ""
    for tag in dict.fromkeys(filter(None, map(hashtag, names))):
        if len(found) + len(tag) < MAX_CHARACTERS // 3:
            found = f"{found} {tag}".strip()
    return found
