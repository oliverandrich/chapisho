# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a foreign page says about its link to a blog, from its microformats.

See https://microformats.org/wiki/h-entry. The page comes from a stranger. Its HTML may be built
to take long to read, which html5lib, Beautiful Soup and mf2py do not withstand. This reader
passes over each part of the page a few times at most and stops at fixed limits.
"""

import codecs
import re
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.message import Message
from html.parser import HTMLParser
from itertools import islice
from urllib.parse import urljoin, urlsplit

from django.utils.dateparse import parse_date, parse_datetime

from chapisho import content

MAX_URL = 1000
NAME_LENGTH = 100
TITLE_LENGTH = 200
TEXT_LENGTH = 500
DESCRIPTION_LENGTH = 300
# Of the links to the same entry on one page.
MAX_LINKS = 20
# Of the elements inside each other. Deeper ones count as siblings.
MAX_DEPTH = 200
# Of the nodes that are read for the text of one element.
MAX_NODES = 5000

VOID = set("area base br col embed hr img input link meta source track wbr".split())
UNREAD = {"script", "style", "template", "noscript", "head"}
# Their neighbours follow without a space. Every other element is a block to the text.
INLINE = set(
    "a abbr b bdi bdo cite code data del dfn em font i img ins kbd mark q s samp small span strong"
    " sub sup time u var wbr".split()
)
# HTML allows to leave out the end tags of these. Such a tag ends the elements of the first set,
# unless one of the second set lies in between.
LEFT_OUT = {
    "li": ({"li"}, {"ul", "ol", "menu"}),
    "dt": ({"dt", "dd"}, {"dl"}),
    "dd": ({"dt", "dd"}, {"dl"}),
    "tr": ({"tr", "td", "th"}, {"table"}),
    "td": ({"td", "th"}, {"table", "tr"}),
    "th": ({"td", "th"}, {"table", "tr"}),
    "option": ({"option"}, {"select", "datalist"}),
}
# How far up such an element is looked for.
MAX_LEFT_OUT = 20
ROOTS = {"h-entry", "h-card", "h-cite", "h-feed", "h-event", "h-adr", "h-geo", "h-item", "h-review"}

ENCODINGS = ("ascii", "big5", "cp125", "euc_", "gb", "iso", "koi8", "shift_jis", "utf-8", "utf-16")

LINKS = {
    "a": "href",
    "area": "href",
    "link": "href",
    "img": "src",
    "video": "src",
    "audio": "src",
    "source": "src",
}
KINDS = {
    "u-in-reply-to": "reply",
    "u-like-of": "like",
    "u-repost-of": "repost",
}
# The first one that applies decides.
ORDER = [*KINDS.values(), "mention"]


@dataclass(frozen=True)
class Description:
    """What a page tells about its link. Only `kind` and `url` are never empty."""

    kind: str
    url: str
    author_name: str = ""
    author_url: str = ""
    title: str = ""
    text: str = ""
    published_at: datetime | None = None


@dataclass(eq=False)
class Element:
    name: str
    attributes: dict[str, str] = field(default_factory=dict)
    parent: Element | None = None
    children: list[Element | str] = field(default_factory=list)

    @property
    def classes(self) -> list[str]:
        return self.attributes.get("class", "").split()

    def parents(self) -> Iterator[Element]:
        element = self.parent
        while element:
            yield element
            element = element.parent

    def walk(self) -> Iterator[Element | str]:
        """Everything inside, in the order of the page."""

        waiting = [iter(self.children)]
        while waiting:
            child = next(waiting[-1], None)
            if child is None:
                waiting.pop()
                continue
            yield child
            if isinstance(child, Element):
                waiting.append(iter(child.children))

    def descendants(self) -> list[Element]:
        """The elements inside, as a list that stays the same while somebody changes them."""

        return [each for each in self.walk() if isinstance(each, Element)]


class Reader(HTMLParser):
    """Builds the elements of a page. Its work grows with the page alone, not with its nesting."""

    def __init__(self) -> None:
        super().__init__()
        self.page = Element("html")
        self.open = [self.page]
        self.open_names: Counter[str] = Counter()

    def close_last(self) -> None:
        self.open_names[self.open.pop().name] -= 1

    def close_left_out(self, names: set[str], stops: set[str] | None) -> None:
        """End the outermost open element of `names` before a stop. None stops at every block."""

        if not any(self.open_names[name] for name in names):
            return

        end = 0
        for number, element in enumerate(islice(reversed(self.open), MAX_LEFT_OUT), start=1):
            if element.name in names:
                end = number
            elif element.name in stops if stops is not None else element.name not in INLINE:
                break
        for _element in range(end):
            self.close_last()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        # Every block ends an open paragraph. A line break is none, though it separates words.
        if tag not in INLINE and tag != "br":
            self.close_left_out({"p"}, stops=None)
        if tag in LEFT_OUT:
            self.close_left_out(*LEFT_OUT[tag])

        # The first of two attributes with the same name counts, as in browsers.
        attributes = {name: value or "" for name, value in reversed(attrs)}
        element = Element(tag, attributes, self.open[-1])
        self.open[-1].children.append(element)
        if tag not in VOID and len(self.open) < MAX_DEPTH:
            self.open.append(element)
            self.open_names[tag] += 1

    def handle_endtag(self, tag: str) -> None:
        if not self.open_names[tag]:
            return
        while self.open[-1].name != tag:
            self.close_last()
        self.close_last()

    def handle_data(self, data: str) -> None:
        self.open[-1].children.append(data)


def parse(html: bytes, headers: Message) -> Element:
    # The one in the page is often missing, and always near its start.
    in_page = re.search(rb"""<meta[^>]{0,200}charset=["']?([\w-]{1,40})""", html[:2048], re.I)
    encoding = headers.get_content_charset() or (in_page[1].decode() if in_page else "utf-8")
    try:
        name = codecs.lookup(encoding).name
    except LookupError, ValueError:
        name = ""
    # Python knows encodings that are none for pages, and some of them take long.
    text = html.decode(name if name.startswith(ENCODINGS) else "utf-8", "replace")

    # Python refuses to read numbers of thousands of digits. No character has more than seven.
    text = re.sub(r"&#0*[0-9]{8,}", "\ufffd", text.removeprefix("\ufeff"))
    reader = Reader()
    try:
        reader.feed(text)
        reader.close()
    except AssertionError:
        # The parser gives up on some broken declarations. What came before them counts.
        pass
    return reader.page


def describe(
    html: bytes, headers: Message, url: str, is_target: Callable[[str], bool]
) -> Description | None:
    """What the page at `url` says about its link to an entry, or None without such a link.

    `is_target` tells whether an address leads to the entry.
    """

    elements = elements_of(html, headers)
    base = base_of(elements, url)

    links = (
        element
        for element in elements
        if (address := element.attributes.get(LINKS.get(element.name, ""), ""))
        and is_target(join(base, address))
    )
    found = [surroundings(link) for link in islice(links, MAX_LINKS)]
    if not found:
        return None

    kind, entry = min(found, key=lambda each: ORDER.index(each[0]))
    if entry is None:
        entry = next((element for element in elements if "h-entry" in element.classes), None)
    return read_entry(entry, kind, url, base)


def title_of(html: bytes, headers: Message) -> str:
    """What the page calls itself, or an empty string."""

    return title_among(elements_of(html, headers))


def elements_of(html: bytes, headers: Message) -> list[Element]:
    return [each for each in parse(html, headers).walk() if isinstance(each, Element)]


def title_among(elements: list[Element]) -> str:
    for element in elements:
        # This one comes without the name of the site.
        if element.name == "meta" and element.attributes.get("property") == "og:title":
            if title := content.fitting_line(element.attributes.get("content", ""), TITLE_LENGTH):
                return title

    for element in elements:
        # Pictures in SVG have titles as well.
        if element.name == "title" and all(each.name != "svg" for each in element.parents()):
            return text_of(element, TITLE_LENGTH)
    return ""


@dataclass(frozen=True)
class Preview:
    """What other sites may show with a link to a page. `site` is never empty."""

    title: str
    description: str
    site: str
    image: str
    # Where the page is, after redirects, and the software behind it if it names one.
    url: str = ""
    platform: str = ""


def preview_of(html: bytes, headers: Message, url: str) -> Preview:
    """What the page at `url` says about itself, in Open Graph or in plain HTML."""

    elements = elements_of(html, headers)
    metas: dict[str, str] = {}
    for element in elements:
        if element.name == "meta":
            # Many pages mix up the two attributes. The first of several images is the main one.
            names = (element.attributes.get("property"), element.attributes.get("name"))
            name = next(filter(None, names), "").lower()
            metas[name] = metas.get(name) or element.attributes.get("content", "")

    def first(*names: str) -> str:
        return next(filter(None, (metas.get(name, "").strip() for name in names)), "")

    image = first("og:image", "og:image:url", "og:image:secure_url", "twitter:image")
    image = join(base_of(elements, url), image) if image else ""
    if not image.startswith(("http://", "https://")) or content.UNSTORABLE.search(image):
        image = ""
    return Preview(
        title_among(elements),
        content.fitting_line(
            first("og:description", "description", "twitter:description"), DESCRIPTION_LENGTH
        ),
        content.fitting_line(first("og:site_name"), NAME_LENGTH) or content.host_name(url),
        image,
        url,
        first("og:platform"),
    )


def base_of(elements: Iterable[Element], url: str) -> str:
    """The address that relative links of the page at `url` start from."""

    bases = (each.attributes.get("href") for each in elements if each.name == "base")
    return join(url, next(filter(None, bases), "")) or url


def join(base: str, address: str) -> str:
    """The absolute address, or an empty string if it is broken or too long to be of use."""

    if len(address) > MAX_URL:
        return ""

    try:
        joined = urljoin(base, address.strip())
        # Joining to an empty base checks nothing.
        urlsplit(joined)
        return joined
    except ValueError:
        # Such as http://[/
        return ""


def surroundings(link: Element) -> tuple[str, Element | None]:
    """The kind of a link, from its classes and those around it in its entry, and that entry."""

    kinds = [KINDS[name] for name in link.classes if name in KINDS]
    entry = None
    for parent in link.parents():
        if "h-entry" in parent.classes:
            entry = parent
            break
        kinds += [KINDS[name] for name in parent.classes if name in KINDS]
    return min(kinds, key=ORDER.index, default="mention"), entry


def properties(root: Element) -> dict[str, Element]:
    """The first element of each class in `root`, without those inside another microformat."""

    found: dict[str, Element] = {}
    waiting = [iter(root.children)]
    while waiting:
        child = next(waiting[-1], None)
        if child is None:
            waiting.pop()
        elif isinstance(child, Element):
            classes = child.classes
            for name in classes:
                found.setdefault(name, child)
            if ROOTS.isdisjoint(classes):
                waiting.append(iter(child.children))
    return found


def read_entry(entry: Element | None, kind: str, url: str, base: str) -> Description:
    if entry is None:
        return Description(kind, url)

    parts = properties(entry)
    author = parts.get("p-author")
    if author is None:
        # A list of entries may name the author once.
        feed = next((each for each in entry.parents() if "h-feed" in each.classes), None)
        author = properties(feed).get("p-author") if feed else None
    author_name, author_url = read_author(author, base) if author else ("", "")

    text = text_of(parts.get("e-content") or parts.get("p-summary"), TEXT_LENGTH)
    title = text_of(parts.get("p-name"), TITLE_LENGTH)
    # Notes often repeat their text as the name.
    if title and text.startswith(title.removesuffix("…")):
        title = ""

    # Another host in the address would let a page speak for somebody else.
    own = web_address(parts.get("u-url"), base)
    if urlsplit(own).netloc != urlsplit(url).netloc:
        own = url
    return Description(
        kind, own, author_name, author_url, title, text, read_date(parts.get("dt-published"))
    )


def read_author(author: Element, base: str) -> tuple[str, str]:
    parts = properties(author) if "h-card" in author.classes else {}
    name = text_of(parts.get("p-name") or author, NAME_LENGTH)
    address = parts.get("u-url") or (author if author.name == "a" else find(author, "a"))
    return name, web_address(address, base)


def find(root: Element, name: str) -> Element | None:
    found = (each for each in root.walk() if isinstance(each, Element) and each.name == name)
    return next(found, None)


def web_address(element: Element | None, base: str) -> str:
    """The http address that `element` names, or an empty string."""

    if element is None:
        return ""

    value = element.attributes.get("href") or element.attributes.get("value") or ""
    address = join(base, value) if value else ""
    if not address.startswith(("http://", "https://")) or content.UNSTORABLE.search(address):
        return ""
    return address if len(address) <= MAX_URL else ""


def text_of(element: Element | None, length: int) -> str:
    if element is None:
        return ""
    if element.name == "data":
        return content.fitting_line(element.attributes.get("value", ""), length)

    parts: list[str] = []
    size = 0
    for string in strings(element):
        parts.append(string[: 4 * length])
        size += len(parts[-1])
        if size > 4 * length:
            break
    if text := content.fitting_line("".join(parts), length):
        return text

    # The picture of an author often stands for the name.
    image = element if element.name == "img" else find(element, "img")
    return content.fitting_line(image.attributes.get("alt", ""), length) if image else ""


def strings(element: Element) -> Iterator[str]:
    """What readers see, with a space around every block."""

    waiting: list[Element | str] = list(reversed(element.children[:MAX_NODES]))
    for _node in range(MAX_NODES):
        if not waiting:
            return
        node = waiting.pop()
        if isinstance(node, str):
            yield node
        elif node.name not in UNREAD:
            inside = node.children[:MAX_NODES]
            if node.name in INLINE:
                waiting += reversed(inside)
            else:
                yield " "
                waiting += [" ", *reversed(inside)]


def read_date(element: Element | None) -> datetime | None:
    if element is None:
        return None

    value = element.attributes.get("datetime") or element.attributes.get("value")
    value = content.fitting_line(value or text_of(element, 40), 40)
    try:
        found = parse_datetime(value)
        if found is None and (day := parse_date(value)):
            found = datetime(day.year, day.month, day.day, tzinfo=UTC)
        if found is None:
            return None
        found = (found if found.tzinfo else found.replace(tzinfo=UTC)).astimezone(UTC)
    except ValueError, OverflowError:
        return None
    return found if 1990 <= found.year and found <= datetime.now(UTC) else None
