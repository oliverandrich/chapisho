# SPDX-License-Identifier: AGPL-3.0-or-later
"""The content of posts and pages: Lexical's JSON, as the editor saves it, and its HTML.

The JSON comes from a browser, so nothing in it is trusted. Only the node types below are
admitted, every text is escaped, and an image is known by its number alone.
"""

import html
import re
import textwrap
import unicodedata
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from itertools import groupby, takewhile
from typing import Any, NamedTuple
from urllib.parse import urlsplit

from django.core.validators import URLValidator
from django.utils.dateparse import parse_date, parse_datetime
from django.utils.formats import date_format
from django.utils.html import escape, format_html, format_html_join, strip_tags
from django.utils.safestring import SafeString, mark_safe
from django.utils.text import Truncator
from django.utils.timezone import is_aware, localtime
from django.utils.translation import gettext as _

from chapisho import custom_html
from chapisho.diagrams import Diagrams
from chapisho.highlighting import Highlighter

# Deeper than any list somebody writes, and far below Python's recursion limit.
MAX_DEPTH = 30

# Characters of the HTML of one entry, without its images. A long novel has as many.
MAX_HTML = 1_000_000

# Bits of Lexical's text format. Others, such as upper case, have no element.
FORMATS = {1: "strong", 2: "em", 4: "s", 8: "u", 16: "code", 32: "sub", 64: "sup", 128: "mark"}

# The title of the entry is the page's only h1.
HEADINGS = {"h1": "h2", "h2": "h2", "h3": "h3", "h4": "h4", "h5": "h5", "h6": "h6"}

# The widths of an image or a video, and how wide a browser shows it.
# "auto" lets current ones measure.
SIZES = {
    "regular": "auto, (min-width: 768px) 720px, 100vw",
    "wide": "auto, (min-width: 1068px) 1020px, 100vw",
    "full": "auto, 100vw",
}

# The classes of a box. A theme lets the text flow around one at a side.
POSITIONS = {"regular", "left", "right"}

# The classes of a table, which may also be as wide as an image.
PLACES = POSITIONS | {"wide"}
# Bits of Lexical for a cell in the row or in the column with the headers.
HEADER_ROW, HEADER_COLUMN = 1, 2
# HTML allows a cell to cover no more columns.
MAX_SPAN = 1000

BOOKMARK_SIZES = "auto, (min-width: 768px) 260px, 100vw"
AVATAR_SIZES = "44px"
# The keys that hold the number of an image.
IMAGE_KEYS = ("image", "avatar", "linkImage")

# An allow-list from the first character on: browsers skip blanks inside "java script:".
SAFE_URL = re.compile(r"(?:https?://|mailto:|/|#)", re.IGNORECASE)
UNSTORABLE = re.compile("[\0\ud800-\udfff]")
# Django's own fields admit FTP too.
check_page_url = URLValidator(schemes=["http", "https"])
LANGUAGE = re.compile(r"[a-z0-9+#-]+")


class Provider(NamedTuple):
    """A site with videos or posts. `pattern` finds the number of one in its address."""

    key: str
    name: str
    pattern: re.Pattern


VIDEOS = [
    Provider(
        "youtube",
        "YouTube",
        re.compile(
            r"https?://(?:(?:www\.|m\.)?youtube\.com/(?:watch\?(?:\S*&)?v=|(?:shorts|live|embed)/)"
            r"|youtu\.be/)(?!videoseries|live_stream)(?P<video>[\w-]{11})(?![\w-])\S*",
            re.ASCII,
        ),
    ),
]
# Its host goes into the policy of a page.
SERVER = r"https://(?P<host>[a-z0-9.-]+(?::\d+)?)"
# Anybody may run a server for it, and any other site may have such an address. The editor
# therefore stores that the page is one of PeerTube.
PEERTUBE = Provider(
    "peertube",
    "PeerTube",
    re.compile(
        SERVER + r"/(?:w|videos/watch)/(?P<video>[\w-]+)(?:[;?#]\S*)?",
        re.ASCII | re.IGNORECASE,
    ),
)
# The iframe of any other site, from its embed code. The address is the one of the frame itself.
FRAME = Provider(
    "frame",
    "",
    re.compile(
        SERVER + r"(?:[/?#]\S*)?",
        re.ASCII | re.IGNORECASE,
    ),
)
SERVERS = {provider.key: provider for provider in (PEERTUBE, FRAME)}


# Any server may have such an address, as for PeerTube.
MASTODON = Provider(
    "mastodon",
    "Mastodon",
    re.compile(
        SERVER + r"/(?P<author>@[\w.-]+(?:@[\w.-]+)?)/(?P<post>\d+)"
        r"(?:[/?#]\S*)?",
        re.ASCII | re.IGNORECASE,
    ),
)
POSTS = [
    Provider(
        "x",
        "X",
        re.compile(
            r"https?://(?:www\.|mobile\.)?(?:x|twitter)\.com/(?:i/web|\w+)/status/(?P<post>\d+)"
            r"(?:[/?#]\S*)?",
            re.ASCII,
        ),
    ),
    Provider(
        "bluesky",
        "Bluesky",
        re.compile(
            r"https://bsky\.app/profile/(?P<author>[\w.:%-]+)/post/(?P<post>\w+)(?:[/?#]\S*)?",
            re.ASCII,
        ),
    ),
    MASTODON,
]


def find_post(url: str) -> tuple[Provider, re.Match] | None:
    """The provider of the post that `url` may lead to, or None for any other page."""

    for provider in POSTS:
        if match := provider.pattern.fullmatch(url):
            return provider, match
    return None


def find_video(url: str, platform: str = "") -> tuple[Provider, re.Match] | None:
    """The provider of the video at `url`, or None for any other page."""

    for provider in [SERVERS[platform]] if platform else VIDEOS:
        if match := provider.pattern.fullmatch(url):
            return provider, match
    return None


class ContentError(ValueError):
    """The content is no state of the editor."""


class TooLongError(ContentError):
    """The content is longer than a page may show."""


@dataclass(frozen=True)
class Picture:
    """What a page needs to show an uploaded image. `srcset` is empty without variants."""

    src: str
    width: int
    height: int
    srcset: str = ""
    alt: str = ""
    credit: str = ""
    credit_url: str = ""
    # When the description or the credit changed last.
    texts_changed_at: datetime | None = None


def read[T](node: dict, name: str, kind: type[T], default: T) -> T:
    value = node.get(name, default)
    # True is an int to Python, but no number to the editor.
    if not isinstance(value, kind) or isinstance(value, bool):
        raise ContentError(f"{name} of {node.get('type')} is {type(value).__name__}.")
    # Half a character pair fits neither into a page nor, like NUL, into the database.
    if isinstance(value, str) and UNSTORABLE.search(value):
        raise ContentError(f"{name} of {node.get('type')} holds an invalid character.")
    return value


def one_line(text: str) -> str:
    """The text without line breaks, and in NFC, since containing_words() finds no other one."""

    return " ".join(unicodedata.normalize("NFC", text).split())


def fitting_line(text: str, length: int) -> str:
    """The text of a stranger as one line that a column of `length` can store."""

    # Truncator does not count combining characters, but the database does.
    return Truncator(one_line(UNSTORABLE.sub("", text))).chars(length)[:length]


def image_id(node: dict, name: str = "image") -> int:
    """The number of the image `node` names, or 0 while nobody chose one."""

    number = read(node, name, int, 0)
    if not 0 <= number < 2**63:
        raise ContentError("No image can have this number.")
    return number


def read_size(node: dict) -> str:
    size = read(node, "size", str, "regular")
    if size not in SIZES:
        raise ContentError(f"Unknown size of {node.get('type')}.")
    return size


def host_name(url: str) -> str:
    """The host of a web page without "www.", or an empty string for any other address."""

    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
    except ValueError:
        return ""
    return host.removeprefix("www.") if parts.scheme in {"http", "https"} else ""


def read_bookmark(node: dict) -> tuple[str, str, list[str]] | None:
    """The address, the title and the other words of a card, or None without a web page."""

    url = read(node, "url", str, "").strip()
    title, description, site = (
        read(node, name, str, "").strip() for name in ("title", "description", "site")
    )
    # Checked in any case, since the image counts as used.
    image_id(node)
    host = host_name(url)
    if not host:
        return None

    # Without a title, the name of the site stands there once.
    site = site or host
    others = [description, site] if title else [description]
    return url, title or site, [part for part in others if part]


def read_position(node: dict) -> str:
    position = read(node, "position", str, "regular")
    if position not in POSITIONS:
        raise ContentError("Unknown position of a box.")

    return position


def read_span(cell: dict, name: str) -> int:
    """How many columns or rows a cell covers."""

    return max(1, min(read(cell, name, int, 1), MAX_SPAN))


def own_state(node: dict, name: str) -> str:
    """What the editor adds to a node of Lexical, which has no field for it."""

    state = node.get("$")
    value = state.get(name) if isinstance(state, dict) else None
    return value if isinstance(value, str) else ""


def sized(name: str, size: str) -> str:
    """The classes of a figure or a box. The regular size or position has none of its own."""

    return name if size == "regular" else f"{name} {size}"


def children(node: dict) -> list[dict]:
    nodes = read(node, "children", list, [])
    if not all(isinstance(child, dict) for child in nodes):
        raise ContentError(f"{node.get('type')} holds something that is no node.")
    return nodes


def root_nodes(content: Any) -> list[dict]:
    if content == {}:
        return []

    root = content.get("root") if isinstance(content, dict) else None
    if not isinstance(root, dict) or root.get("type") != "root":
        raise ContentError("The content has no root.")
    return children(root)


# Blocks that a pasted page may leave inside of a line or of code. Each one is a line of its own.
LINES = {
    "code",
    "paragraph",
    "heading",
    "quote",
    "quote-container",
    "quote-source",
    "list",
    "listitem",
}


def code_text(node: dict, depth: int = 0) -> str:
    if depth > MAX_DEPTH:
        raise ContentError("The content is nested too deeply.")

    lines: list[str] = []
    is_open = False
    for child in children(node):
        kind = child.get("type")
        if kind in LINES:
            lines.append(code_text(child, depth + 1))
            is_open = False
            continue

        if not is_open:
            lines.append("")
            is_open = True
        if kind == "linebreak":
            lines.append("")
        elif kind in {"text", "tab", "code-highlight"}:
            lines[-1] += read(child, "text", str, "")
        elif kind in {"link", "autolink"}:
            lines[-1] += code_text(child, depth + 1)
        else:
            raise ContentError(f"Unexpected node {kind!r} in code.")
    return "\n".join(lines)


def join(parts: Iterator[SafeString]) -> SafeString:
    return format_html_join("", "{}", ((part,) for part in parts))


def element(tag: str, content: str) -> SafeString:
    """An element around `content`. `tag` comes from this module, never from the JSON."""

    return format_html("<{}>{}</{}>", mark_safe(tag), content, mark_safe(tag))


class Part(NamedTuple):
    """A post of a series, as the box of another one names it."""

    title: str
    url: str
    is_current: bool = False


@dataclass(frozen=True)
class SeriesBox:
    """The series of a post. The content stores the place of the box alone."""

    name: str
    url: str
    # Whether a content without the box gets it as its last block.
    is_at_end: bool
    parts: Sequence[Part] = ()


class Renderer:
    def __init__(
        self,
        pictures: Mapping[int, Picture],
        *,
        on_page: bool = False,
        in_studio: bool = False,
        series: SeriesBox | None = None,
        credit_label: str | None = None,
    ):
        self.series = series
        self.credit_label = _("Photo:") if credit_label is None else credit_label
        self.pictures = pictures
        self.in_studio = in_studio
        self.on_page = on_page
        self.highlighter = Highlighter() if on_page else None
        self.diagrams = Diagrams() if on_page else None
        self.text_blocks: dict[str, Callable[[dict, int], SafeString]] = {
            "paragraph": self.paragraph,
            "heading": self.heading,
            "quote": self.quote,
            # What the editor makes of each quote since it can hold several paragraphs.
            "quote-container": self.quote,
            # Read by quote(). Anywhere else it is a line like others.
            "quote-source": self.paragraph,
            "list": self.listing,
            "code": self.code,
        }
        self.blocks = self.text_blocks | {
            "horizontalrule": lambda node, depth: mark_safe("<hr>"),
            "image": self.image,
            "gallery": self.gallery,
            "embed": self.video,
            "diagram": self.diagram,
            "html": self.custom_html,
            "bookmark": self.bookmark,
            "social-post": self.social_post,
            "infobox": self.infobox,
            "series": self.series_box,
            "table": self.table,
        }
        self.inlines: dict[str, Callable[[dict, int], SafeString]] = {
            "text": self.text,
            "tab": self.text,
            "linebreak": lambda node, depth: mark_safe("<br>"),
            "link": self.link,
            "autolink": self.link,
        }

    def render(self, nodes: list[dict], admitted: dict, depth: int) -> SafeString:
        if depth > MAX_DEPTH:
            raise ContentError("The content is nested too deeply.")

        for node in nodes:
            if read(node, "type", str, "") not in admitted:
                raise ContentError(f"Unexpected node {node.get('type')!r}.")
        return join(admitted[node["type"]](node, depth + 1) for node in nodes)

    def inline(self, node: dict, depth: int) -> SafeString:
        """The children of a line. Blocks among them, from a pasted page, become lines of it."""

        if depth > MAX_DEPTH:
            raise ContentError("The content is nested too deeply.")

        lines, open_line = [], []
        for child in children(node):
            if child.get("type") in LINES:
                lines += [join(iter(open_line)), self.inline(child, depth + 1)]
                open_line = []
            else:
                open_line.append(self.render([child], self.inlines, depth))
        lines.append(join(iter(open_line)))
        return format_html_join(mark_safe("<br>"), "{}", ((line,) for line in lines if line))

    def flow(self, node: dict, depth: int, wrapper: str = "") -> SafeString:
        """The children of a block that may hold others. `wrapper` encloses its loose lines."""

        parts = []
        nodes = children(node)
        for is_block, group in groupby(nodes, lambda child: child.get("type") in self.text_blocks):
            html = self.render(list(group), self.text_blocks if is_block else self.inlines, depth)
            parts.append(element(wrapper, html) if wrapper and not is_block and html else html)
        return join(iter(parts))

    def text(self, node: dict, depth: int) -> SafeString:
        html = format_html("{}", read(node, "text", str, ""))
        style = read(node, "format", int, 0)
        for bit, tag in FORMATS.items():
            if style & bit:
                html = element(tag, html)
        return html

    def link(self, node: dict, depth: int) -> SafeString:
        content, url = self.inline(node, depth), read(node, "url", str, "")
        if not SAFE_URL.match(url):
            return content
        return format_html('<a href="{}">{}</a>', url, content)

    def paragraph(self, node: dict, depth: int) -> SafeString:
        content = self.inline(node, depth)
        return element("p", content) if content else content

    def heading(self, node: dict, depth: int) -> SafeString:
        tag = HEADINGS.get(read(node, "tag", str, ""))
        if tag is None:
            raise ContentError("Unknown heading.")
        return element(tag, self.inline(node, depth))

    def quote(self, node: dict, depth: int) -> SafeString:
        *lines, last = children(node) or [{}]
        source = self.inline(last, depth) if last.get("type") == "quote-source" else ""
        text = self.flow({"children": lines}, depth, wrapper="p") if source else ""
        if not text:
            return element("blockquote", self.flow(node, depth, wrapper="p"))

        # HTML keeps the source out of the <blockquote>, which holds nothing but the quoted words.
        return self.figure("quote", element("blockquote", text), source)

    def infobox(self, node: dict, depth: int) -> SafeString:
        position = read_position(node)
        content = self.flow(node, depth, wrapper="p")
        if not content:
            return content
        return format_html('<aside class="{}">{}</aside>', sized("infobox", position), content)

    def series_box(self, node: dict, depth: int) -> SafeString:
        """The parts of the series, or a link to it where no CSS of a theme applies."""

        position = read_position(node)
        if self.in_studio:
            return element("p", _("Box with the parts of the series"))
        if self.series is None:
            return mark_safe("")
        if not self.on_page:
            text = _("Series: {name}").replace("{name}", self.series.name)
            return format_html('<p class="series"><a href="{}">{}</a></p>', self.series.url, text)

        parts = (
            format_html('<li aria-current="true">{}</li>', part.title or _("Untitled"))
            if part.is_current
            else format_html('<li><a href="{}">{}</a></li>', part.url, part.title or _("Untitled"))
            for part in self.series.parts
        )
        return format_html(
            '<nav class="{}" aria-label="{}"><p>{} <a href="{}">{}</a></p><ol>{}</ol></nav>',
            sized("series", position),
            *(_("Series"), _("Series"), self.series.url, self.series.name),
            join(parts),
        )

    def code(self, node: dict, depth: int) -> SafeString:
        code = code_text(node)
        is_wide = own_state(node, "size") == "wide"
        classes = mark_safe(' class="wide"' if is_wide else "")

        language = node.get("language")
        if not isinstance(language, str) or not LANGUAGE.fullmatch(language):
            return format_html("<pre{}><code>{}</code></pre>", classes, code)

        colored = self.highlighter.highlight(code, language) if self.highlighter else None
        template = '<pre{}><code class="language-{}">{}</code></pre>'
        return format_html(template, classes, language, code if colored is None else colored)

    def listing(self, node: dict, depth: int) -> SafeString:
        tag = read(node, "tag", str, "")
        if tag not in {"ul", "ol"}:
            raise ContentError("Unknown list.")

        items: list[SafeString] = []
        for item in children(node):
            if item.get("type") != "listitem":
                raise ContentError(f"Unexpected node {item.get('type')!r} in a list.")

            inner = children(item)
            content = self.flow(item, depth)
            # Lexical puts a nested list into an item of its own, which would show two markers.
            if items and inner and all(child["type"] == "list" for child in inner):
                items[-1] = format_html("{}{}", items[-1], content)
            else:
                items.append(content)

        html = join(element("li", item) for item in items)
        start = read(node, "start", int, 1)
        if tag == "ol" and start != 1:
            return format_html('<ol start="{}">{}</ol>', str(start), html)
        return element(tag, html)

    def table(self, node: dict, depth: int) -> SafeString:
        rows = self.parts(node, "tablerow")
        place = own_state(node, "place")
        # Only the first rows can stand in the head.
        height = len(list(takewhile(is_header_row, rows)))
        # A browser cuts a cell off that reaches from the head into the body.
        if any(
            number + read_span(cell, "rowSpan") > height
            for number, row in enumerate(rows[:height])
            for cell in children(row)
        ) and height < len(rows):
            height = 0
        html = join(
            element(
                tag,
                join(
                    self.table_row(row, depth, below=len(group) - number)
                    for number, row in enumerate(group)
                ),
            )
            for tag, group in (("thead", rows[:height]), ("tbody", rows[height:]))
            if group
        )
        if not strip_tags(html).strip():
            return mark_safe("")
        return self.figure(
            sized("table", place if place in PLACES else "regular"), element("table", html), ""
        )

    def table_row(self, row: dict, depth: int, *, below: int) -> SafeString:
        """`below` counts the rows that a cell can cover, with its own."""

        cells = self.parts(row, "tablecell")
        return element("tr", join(self.cell(cell, depth, below=below) for cell in cells))

    def cell(self, node: dict, depth: int, *, below: int) -> SafeString:
        header, align = read(node, "headerState", int, 0), own_state(node, "align")
        attributes = mark_safe("")
        if header:
            scope = "col" if header & HEADER_ROW else "row"
            attributes = format_html(' scope="{}"', scope)
        spans = (
            ("colspan", read_span(node, "colSpan")),
            ("rowspan", min(read_span(node, "rowSpan"), below)),
        )
        for name, span in spans:
            if span > 1:
                attributes += format_html(' {}="{}"', name, str(span))
        if align in {"center", "right"}:
            # Works in feed readers too, which drop classes, and in themes without a rule for it.
            attributes += format_html(' align="{}"', align)
        tag = mark_safe("th" if header else "td")
        return format_html("<{}{}>{}</{}>", tag, attributes, self.inline(node, depth), tag)

    def parts(self, node: dict, kind: str) -> list[dict]:
        found = children(node)
        if any(child.get("type") != kind for child in found):
            raise ContentError(f"Unexpected node in a {node.get('type')}.")
        return found

    def picture(
        self, node: dict, sizes: str, *, is_described: bool = True, name: str = "image"
    ) -> SafeString | None:
        """The image `node` names, or None if the site has none with this number.

        `sizes` tells the browser how wide it will be. Without `is_described`, the words beside
        the image say enough.
        """

        picture = self.pictures.get(image_id(node, name))
        if picture is None:
            return None

        image = format_html(
            '<img src="{}" width="{}" height="{}" alt="{}" loading="lazy" decoding="async">',
            picture.src,
            str(picture.width),
            str(picture.height),
            picture.alt if is_described else "",
        )
        if not picture.srcset:
            return image
        return format_html(
            '<picture><source type="image/avif" srcset="{}" sizes="{}">{}</picture>',
            picture.srcset,
            sizes,
            image,
        )

    def caption(self, node: dict, items: list[dict]) -> str:
        """The caption of a node, and the credits of the images it shows."""

        names = [
            format_html('<a href="{}">{}</a>', url, name) if url else name
            for name, url in credits_of(items, self.pictures)
        ]
        caption = read(node, "caption", str, "")
        if not names:
            return caption

        shown = format_html_join(" · ", "{}", ((name,) for name in names))
        if self.credit_label:
            shown = format_html("{} {}", self.credit_label, shown)
        credit = format_html('<small class="credit">{}</small>', shown)
        return format_html("{} · {}", caption, credit) if caption else credit

    def figure(self, classes: str, content: SafeString, caption: str) -> SafeString:
        if caption:
            content = format_html("{}<figcaption>{}</figcaption>", content, caption)
        return format_html('<figure class="{}">{}</figure>', classes, content)

    def image(self, node: dict, depth: int) -> SafeString:
        size, caption = read_size(node), self.caption(node, [node])
        picture = self.picture(node, SIZES[size])
        if picture is None:
            return mark_safe("")
        return self.figure(sized("image", size), picture, caption)

    def gallery(self, node: dict, depth: int) -> SafeString:
        items = gallery_items(node)
        caption = self.caption(node, items)
        pictures = [self.picture(item, SIZES["regular"]) for item in items]
        found = [picture for picture in pictures if picture is not None]
        if not found:
            return mark_safe("")
        return self.figure("gallery wide", element("div", join(iter(found))), caption)

    def video(self, node: dict, depth: int) -> SafeString:
        url, platform = read(node, "url", str, ""), read(node, "platform", str, "")
        title, size = read(node, "title", str, ""), read_size(node)
        height, narrow_height = read(node, "height", int, 0), read(node, "narrowHeight", int, 0)
        if platform and platform not in SERVERS:
            raise ContentError("Unknown platform.")

        # The title in the same link describes the image, which needs no other text.
        picture = self.picture(node, SIZES[size], is_described=False) or mark_safe("")
        if found := find_video(url, platform):
            provider, match = found
            attributes = provider_attributes(provider, match, "video", "host")
            words = [provider.name, title or url]
            if provider is FRAME:
                # The address of a frame is no help to anybody.
                words = [host_name(url), title]
                # For the overlay and the caption, which embeds.mjs puts in place of the link.
                details = [
                    ("height", max(height, 0)),
                    ("narrow-height", max(narrow_height, 0)),
                    ("title", title),
                ]
                attributes += format_html_join(
                    "", ' data-{}="{}"', (row for row in details if row[1])
                )

            # The script of the blog puts the video or the frame in place of this link.
            link = format_html(
                '<a href="{}"{}>{}<span>{}</span></a>',
                url,
                attributes,
                picture,
                ": ".join(filter(None, words)),
            )
            classes = sized("video frame" if provider is FRAME else "video", size)
            return self.figure(classes, link, "")

        if SAFE_URL.match(url):
            return format_html('<p><a href="{}">{}</a></p>', url, url)
        return mark_safe("")

    def diagram(self, node: dict, depth: int) -> SafeString:
        code, size = read(node, "code", str, "").strip(), read_size(node)
        caption, alt = read(node, "caption", str, ""), read(node, "alt", str, "")
        if not code:
            return mark_safe("")

        shown = self.diagrams.draw(code) if self.diagrams else mark_safe("")
        if not shown:
            shown = format_html('<pre><code class="language-mermaid">{}</code></pre>', code)
        elif alt:
            shown = format_html('<div role="img" aria-label="{}">{}</div>', alt, shown)
        return self.figure(sized("diagram", size), shown, caption)

    def custom_html(self, node: dict, depth: int) -> SafeString:
        code, size = read_code(node), read_size(node)
        height, narrow_height = read(node, "height", int, 0), read(node, "narrowHeight", int, 0)
        # Checked in any case, since the images count as used.
        for item in gallery_items(node):
            image_id(item)
        if not code.strip():
            return mark_safe("")
        if self.in_studio:
            text = {"type": "text", "text": code}
            return self.code({"language": "html", "children": [text]}, depth)
        if self.on_page:
            html = mark_safe(custom_html.for_page(code))
            if custom_html.has_script(html):
                html = custom_html.framed(html, height, narrow_height)
            return format_html('<div class="{}">{}</div>', sized("custom-html", size), html)

        html = mark_safe(custom_html.clean(code))
        return element("div", html) if html.strip() else mark_safe("")

    def bookmark(self, node: dict, depth: int) -> SafeString:
        found = read_bookmark(node)
        if found is None:
            return mark_safe("")

        url, title, others = found
        if not self.on_page:
            # Without the CSS of a theme, a card would be a pile of its parts.
            link = format_html('<a href="{}">{}</a>', url, title)
            return element(
                "p",
                format_html_join(mark_safe("<br>"), "{}", ((part,) for part in [link, *others])),
            )

        # The spaces separate the words in a text without the elements.
        words = format_html_join("", " <span>{}</span>", ((part,) for part in others))
        picture = self.picture(node, BOOKMARK_SIZES, is_described=False) or mark_safe("")
        link = format_html(
            '<a href="{}"><span><strong>{}</strong>{}</span>{}</a>', url, title, words, picture
        )
        return self.figure("bookmark", link, "")

    def social_post(self, node: dict, depth: int) -> SafeString:
        """The post of somebody else on Mastodon, Bluesky or X."""

        url, key = read(node, "url", str, ""), read(node, "provider", str, "")
        name, handle = read(node, "name", str, ""), read(node, "handle", str, "")
        warning, date = read(node, "warning", str, ""), self.day(read(node, "published", str, ""))
        words = self.post_words(node)
        site = next((each.name for each in POSTS if each.key == key), "")
        if not site:
            raise ContentError("Unknown provider of a post.")
        if not host_name(url):
            return mark_safe("")

        # Mastodon is no site. Its servers have names of their own.
        site = host_name(url) if key == MASTODON.key else site
        source = [part for part in (date, site) if part]
        if not self.on_page:
            # A feed reader may show what <details> hides.
            words = element("p", warning) if warning else words + self.post_extras(node, url)
            author = format_html('<a href="{}">{} ({})</a>', url, name, handle)
            source = format_html_join(" · ", "{}", ((part,) for part in [author, *source]))
            return self.figure("quote", element("blockquote", words), source)

        words = (element("blockquote", words) if words else words) + self.post_extras(node, url)
        if warning:
            words = folded(warning, words)
        author = format_html(
            '<p>{}<a href="{}"><strong>{}</strong></a> <span>{}</span></p>',
            self.picture(node, AVATAR_SIZES, is_described=False, name="avatar") or "",
            url,
            name,
            handle,
        )
        source = [part for part in (date, _("View on {site}").replace("{site}", site)) if part]
        source = format_html(
            '<a href="{}"{}>{}</a>',
            url,
            self.original(url, key),
            format_html_join(" · ", "{}", ((part,) for part in source)),
        )
        return self.figure("social-post", author + words, source)

    def post_extras(self, node: dict, url: str) -> SafeString:
        """The images of a post, or else the page that it recommends."""

        is_hidden = bool(read(node, "hidden", str, ""))
        items = [item for item in gallery_items(node) if image_id(item) in self.pictures]
        sizes = SIZES["regular"]
        if len(items) == 1:
            # A theme shows a single one in its own size, which a browser takes from `sizes`.
            sizes = f"min({self.pictures[image_id(items[0])].width}px, 720px, 100vw)"

        shown = []
        for item in items:
            picture = self.picture(item, sizes) or mark_safe("")
            if read(item, "kind", str, "") == "video":
                # The script of the blog loads the original at a click on it.
                picture = format_html(
                    '<a class="play" href="{}">{}<span>Video</span></a>', url, picture
                )
            shown.append(picture)
        if shown and not self.on_page:
            return mark_safe("") if is_hidden else join(element("p", each) for each in shown)
        if shown:
            images = format_html('<div class="images">{}</div>', join(iter(shown)))
            return folded(_("Sensitive images"), images) if is_hidden else images

        link, title = read(node, "link", str, ""), read(node, "linkTitle", str, "")
        if not title or not host_name(link):
            return mark_safe("")
        if not self.on_page:
            return format_html('<p><a href="{}">{}</a></p>', link, title)
        return format_html(
            '<a class="preview" href="{}">{}<span><strong>{}</strong> <span>{}</span></span></a>',
            link,
            self.picture(node, BOOKMARK_SIZES, is_described=False, name="linkImage") or "",
            title,
            host_name(link),
        )

    def post_words(self, node: dict) -> SafeString:
        """The text of a post as paragraphs. A blank line separates them."""

        parts = read(node, "parts", list, [])
        if not all(isinstance(part, dict) for part in parts):
            raise ContentError("A post holds something that is no text.")

        html = "".join(
            format_html('<a href="{}">{}</a>', url, text) if host_name(url) else escape(text)
            for text, url in ((read(p, "text", str, ""), read(p, "url", str, "")) for p in parts)
        )
        paragraphs = (each.strip().replace("\n", "<br>") for each in html.split("\n\n"))
        # Everything in it is escaped above.
        return join(element("p", mark_safe(each)) for each in paragraphs if each)

    def original(self, url: str, key: str) -> SafeString:
        """What the script of the blog needs to show the original, from the address alone."""

        found = find_post(url)
        if found is None or found[0].key != key:
            return mark_safe("")
        return provider_attributes(*found, "host", "author", "post")

    def day(self, published: str) -> SafeString:
        """The date of a post in the language of the page. X tells no time."""

        try:
            moment = parse_datetime(published) or parse_date(published)
            if isinstance(moment, datetime) and is_aware(moment):
                moment = localtime(moment)
        except ValueError, OverflowError:
            # The last one comes from another time zone at the end of the year 9999.
            moment = None
        if moment is None:
            return mark_safe("")

        shown = date_format(moment, "DATE_FORMAT")
        return format_html('<time datetime="{}">{}</time>', published, shown)


def provider_attributes(provider: Provider, match: re.Match, *names: str) -> SafeString:
    """What the script of the blog needs to build the address of a frame.

    `names` are groups of the pattern, so the values are only what it admits. PLAYER in blog.py
    reads the host.
    """

    details = match.groupdict()
    rows = [("provider", provider.key), *((name, details.get(name)) for name in names)]
    return format_html_join("", ' data-{}="{}"', (row for row in rows if row[1]))


def folded(summary: str, content: SafeString) -> SafeString:
    return format_html("<details><summary>{}</summary>{}</details>", summary, content)


def is_header_row(row: dict) -> bool:
    return all(read(cell, "headerState", int, 0) & HEADER_ROW for cell in children(row))


def gallery_items(node: dict) -> list[dict]:
    items = read(node, "images", list, [])
    if not all(isinstance(item, dict) for item in items):
        raise ContentError("A gallery holds something that is no image.")
    return items


def read_code(node: dict) -> str:
    """What somebody wrote into a block for HTML."""

    code = read(node, "html", str, "")
    if len(code) > custom_html.MAX_LENGTH:
        raise TooLongError("The code of a block is too long.")
    return code


def codes(content: Any) -> set[str]:
    """The code of each block for HTML."""

    return {read_code(node) for node in root_nodes(content) if node.get("type") == "html"}


COVER_TEXT_LENGTH = 1000


def read_cover(value: Any) -> dict[str, Any]:
    """The cover image of a post or page, or an empty dict. Raises ContentError for anything else.

    It has the keys of an image in the text, apart from the size.
    """

    if not isinstance(value, dict):
        raise ContentError("The cover is no object.")

    caption = read(value, "caption", str, "")
    if len(caption) > COVER_TEXT_LENGTH:
        raise ContentError("The caption of the cover is too long.")
    number = image_id(value)
    return {"image": number, "caption": caption} if number else {}


def with_cover(content: Any, cover: dict) -> dict:
    """The content with the cover as its first image."""

    if not cover:
        return content
    image = {**cover, "type": "image", "size": "wide"}
    return {"root": {"type": "root", "children": [image, *root_nodes(content)]}}


def render(
    content: Any,
    pictures: Mapping[int, Picture],
    *,
    on_page: bool = False,
    in_studio: bool = False,
    series: SeriesBox | None = None,
    credit_label: str | None = None,
) -> SafeString:
    """The HTML of an editor state. Raises ContentError for anything else.

    `on_page` adds what only the CSS of a theme can show: the classes for colors in code, and the
    drawings of diagrams. Elsewhere, such as in feeds, the text of a diagram stands as code.
    `in_studio` shows the code of a block for HTML instead of its result, which htmx would read.
    `series` fills the box of a post. Lists leave it out, so nothing shows there.
    `credit_label` is the word of the theme before the name in a credit. Feeds have no theme.
    """

    nodes = root_nodes(content)
    if series and series.is_at_end and all(node.get("type") != "series" for node in nodes):
        nodes = [*nodes, {"type": "series"}]
    renderer = Renderer(
        pictures, on_page=on_page, in_studio=in_studio, series=series, credit_label=credit_label
    )
    return renderer.render(nodes, renderer.blocks, 0)


def render_description(state: Any) -> SafeString:
    """The HTML of a description, which holds paragraphs alone. Raises ContentError otherwise."""

    renderer = Renderer({})
    return renderer.render(root_nodes(state), {"paragraph": renderer.paragraph}, 0)


@dataclass
class RenderedBlock:
    html: SafeString
    # Made of lines of text, unlike code.
    is_text: bool
    # Equal for blocks that show the same. The HTML of a diagram also depends on those before it.
    key: str
    lacks_image: bool


def rendered_blocks(content: Any, pictures: Mapping[int, Picture]) -> Iterator[RenderedBlock]:
    """Each block of a page, for the studio. One whose images are gone may have no HTML."""

    renderer = Renderer(pictures, on_page=True, in_studio=True)
    for node in root_nodes(content):
        html = renderer.render([node], renderer.blocks, 0)
        lost = image_ids({"root": {"type": "root", "children": [node]}}) - pictures.keys()
        if not html and not lost:
            continue

        kind = node["type"]
        key = f"{html}{sorted(lost)}"
        if kind == "diagram":
            key = repr([node.get(name) or "" for name in ("code", "caption", "alt", "size")])
        elif kind == "html":
            # The studio shows the code, which does not tell the width.
            key += read_size(node)
        elif kind == "series":
            # The studio shows no position either.
            key += read_position(node)
        is_text = kind in {"infobox", "table"} or (kind in renderer.text_blocks and kind != "code")
        yield RenderedBlock(html, is_text, key, bool(lost))


def image_ids(content: Any) -> set[int]:
    """The numbers of the images that the content shows."""

    ids = set()
    # Images stand at the top level only; render() refuses them elsewhere.
    for node in root_nodes(content):
        if node.get("type") in {"image", "embed", "bookmark"}:
            ids.add(image_id(node))
        elif node.get("type") in {"gallery", "social-post", "html"}:
            ids.update(image_id(item) for item in gallery_items(node))
        if node.get("type") == "social-post":
            ids.update(image_id(node, name) for name in IMAGE_KEYS)
    return ids - {0}


def placed_image_ids(content: Any) -> list[int]:
    """The numbers of the images that somebody placed, without those that belong to a link.

    Each one stands there once, in the order of the content.
    """

    ids = []
    for node in root_nodes(content):
        if node.get("type") == "image":
            ids.append(image_id(node))
        elif node.get("type") == "gallery":
            ids += [image_id(item) for item in gallery_items(node)]
    return [number for number in dict.fromkeys(ids) if number]


def shown_image_ids(content: Any) -> Iterator[tuple[int, str]]:
    """The numbers of the images in a content, in order, each with the title of its video.

    The title describes the preview image. Those of a bookmark and of the post of somebody else are
    left out, since they stand for another page.
    """

    for node in root_nodes(content):
        kind = node.get("type")
        if kind == "image":
            yield image_id(node), ""
        elif kind == "embed":
            yield image_id(node), read(node, "title", str, "")
        elif kind == "gallery":
            for item in gallery_items(node):
                yield image_id(item), ""


def credits_of(items: list[dict], pictures: Mapping[int, Picture]) -> list[tuple[str, str]]:
    """The credits of the images in a node with their links, each one once."""

    found = (pictures.get(image_id(item)) for item in items)
    return list(
        dict.fromkeys((each.credit, each.credit_url) for each in found if each and each.credit)
    )


def shown_images(content: Any, pictures: Mapping[int, Picture]) -> Iterator[Picture]:
    """The images that a page shows, in order."""

    for number, title in shown_image_ids(content):
        if picture := pictures.get(number):
            yield replace(picture, alt=title or picture.alt)


def links(content: Any) -> Iterator[str]:
    """The addresses that the text links to. Code shows links as text.

    The renderer never reads some parts of a node, so anything may be there.
    """

    waiting = root_nodes(content)[::-1]
    while waiting:
        node = waiting.pop()
        kind = node.get("type")
        if kind == "code":
            continue
        url = node.get("url")
        if kind in {"link", "autolink"} and isinstance(url, str) and SAFE_URL.match(url):
            yield url
        if kind in {"bookmark", "social-post"} and isinstance(url, str) and host_name(url.strip()):
            yield url.strip()
        inside = node.get("children")
        if isinstance(inside, list):
            waiting += [child for child in reversed(inside) if isinstance(child, dict)]


INLINE = {"text", "link", "autolink", "code-highlight"}
WORDS = (
    "text",
    "title",
    "description",
    "site",
    "alt",
    "caption",
    "code",
    "name",
    "handle",
    "warning",
    "linkTitle",
)


def words(content: Any) -> str:
    """Everything a search may find, also captions and the texts of cards and diagrams.

    The description of an image is not among them. The search of the media page finds that.

    It reads any content, since it also runs for entries that no page can show.
    """

    parts: list[str] = []
    waiting = [content.get("root")] if isinstance(content, dict) else []
    while waiting:
        node = waiting.pop()
        if isinstance(node, str):
            parts.append(node)
        if not isinstance(node, dict):
            continue

        # A word with two formats consists of two nodes, so only blocks end one.
        if node.get("type") not in INLINE:
            parts.append(" ")
            waiting.append(" ")
        texts = [node.get(name) for name in WORDS]
        pieces = node.get("parts")
        if isinstance(pieces, list):
            # A link may end within a word.
            found = (piece.get("text") for piece in pieces if isinstance(piece, dict))
            texts.append("".join(text for text in found if isinstance(text, str)))
        if node.get("type") == "html" and isinstance(source := node.get("html"), str):
            texts.append(plain_text(custom_html.clean(source)))
        parts.append(" ".join(text for text in texts if isinstance(text, str)))
        for name in ("images", "children"):
            inside = node.get(name)
            if isinstance(inside, list):
                waiting += reversed(inside)

    return " ".join("".join(parts).split())


def search_text(title: str, excerpt: str, content: Any, cover: dict, *others: str) -> str:
    """What the search in the studio reads of an entry. Accents may come as one character or two."""

    parts = [title, excerpt, words(content), words({"root": cover}), *others]
    return unicodedata.normalize("NFC", " ".join(part for part in parts if part))


def is_empty(content: Any) -> bool:
    """Whether the content shows neither words nor images nor videos, but at most a divider."""

    # A block for HTML may hold a drawing alone, which has no words.
    if image_ids(content) or not all(map(custom_html.is_empty, codes(content))):
        return False
    # The HTML of a video contains its link.
    return not strip_tags(render(content, {})).strip()


EXCERPT_LENGTH = 100
# Chinese characters and the Japanese syllabaries.
UNSPACED = re.compile("[\u3040-\u30ff\u3400-\u9fff]")
DIAGRAM = re.compile(r"""<figure class="diagram[^>]*>.*?</figure>""", re.DOTALL)
CAPTION = re.compile(r"<figcaption>.*?</figcaption>", re.DOTALL)
SERIES = re.compile(r"""<(nav|p) class="series(?: left| right)?".*?</\1>""", re.DOTALL)
# A heading, a table, a video, whose text is its title, a card for another page, the post of
# somebody else, or a box beside the text.
NO_SENTENCE = re.compile(
    r"""<(h[2-6])>.*?</\1>|<figure class="(?:table|video|bookmark|social-post)[^>]*>.*?</figure>"""
    r"""|<aside .*?</aside>""",
    re.DOTALL,
)
# The CSS or the script of a block for HTML. Either may hold the tag of the other as text.
OWN_CODE = re.compile(
    r"<style[^>]*>(?P<css>.*?)</style>|<script[^>]*>(?P<js>.*?)</script>", re.DOTALL
)
# The block for HTML with a script, as custom_html.framed() writes it. No text holds a "<".
CODE_FRAME = re.compile(r'<iframe srcdoc="(?P<document>[^"]*)"')
# The later ones come from a block for HTML.
BLOCK_END = re.compile(
    r"</(?:p|h[1-6]|li|blockquote|pre|figure|div|section|article|header|footer|td|th|dt|dd|a"
    r"|button|label|summary)>|<br>"
)


def excerpt(content: Any, length: int = EXCERPT_LENGTH) -> str:
    """The first words, as plain text, such as to name an entry without a title."""

    return excerpt_of(plain_text(render(content, {})), length)


def unframed(source: str) -> str:
    """The HTML with the elements of its frames, which are the text of an attribute there."""

    return CODE_FRAME.sub(lambda frame: f"{html.unescape(frame['document'])}<iframe", source)


def plain_text(source: str) -> str:
    """The words of rendered content, without diagrams, captions, sources and series."""

    source = SERIES.sub(" ", unframed(source))
    source = CAPTION.sub("", DIAGRAM.sub(" ", OWN_CODE.sub("", source)))
    return html.unescape(strip_tags(BLOCK_END.sub(" ", source)))


def teaser(source: str, length: int) -> str:
    """The first words of rendered content.

    Headings, the titles of videos, bookmarks, posts of others and boxes stand for a text without
    other words alone.
    """

    text = plain_text(NO_SENTENCE.sub(" ", unframed(source)))
    return excerpt_of(text if text.strip() else plain_text(source), length)


def reading_minutes(text: str) -> int:
    """About 200 words a minute, or 500 characters of a script without blanks."""

    return max(1, round(len(text.split()) / 200 + len(UNSPACED.findall(text)) / 500))


def excerpt_of(text: str, length: int) -> str:
    """The first words of a plain text."""

    return Truncator(" ".join(text.split())).chars(length)


def whole_words(text: str, length: int) -> str:
    """The same without a part of a word at the end, unless the first word is too long itself."""

    found = textwrap.shorten(text, length, placeholder="…", break_on_hyphens=False)
    return excerpt_of(text, length) if found == "…" else found


def first_caption(content: Any) -> str:
    """The first caption below an image or a gallery."""

    captions = (
        read(node, "caption", str, "").strip()
        for node in root_nodes(content)
        if node.get("type") in {"image", "gallery"}
    )
    return next(filter(None, captions), "")
