# SPDX-License-Identifier: AGPL-3.0-or-later
"""The export of a WordPress blog: its posts and pages, and their texts as blocks of the editor.

WordPress stores a text as HTML. Since version 5, comments such as <!-- wp:image --> mark blocks,
and their HTML says almost all about them:
https://github.com/WordPress/gutenberg/tree/trunk/test/integration/fixtures/blocks
Older texts have no paragraphs, only blank lines, and shortcodes such as [gallery ids="1,2"].
"""

import json
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from html import escape, unescape
from io import BytesIO
from itertools import groupby
from typing import Any
from urllib.parse import SplitResult, unquote, urljoin, urlsplit
from xml.etree import ElementTree

from django.utils.html import format_html

from chapisho import content, fragments, old_blogs
from chapisho.fragments import Node, element, paragraph, text
from chapisho.microformats import UNREAD, VOID, Element
from chapisho.old_blogs import Files, Problem

CONTROLS = re.compile(rb"[\x00-\x08\x0b\x0c\x0e-\x1f]")
# WordPress keeps these for itself and its themes. Any other type comes from a plugin.
OWN_TYPES = {
    *("attachment", "revision", "nav_menu_item", "custom_css", "customize_changeset", "wp_block"),
    *("oembed_cache", "user_request", "wp_template", "wp_template_part", "wp_global_styles"),
    *("wp_navigation", "wp_font_family", "wp_font_face"),
}
TYPES_WITH_TEXT = {"post", "page", "wp_block"}
# What the plugins Yoast and Rank Math store, the best one first.
TITLES = (
    *("_yoast_wpseo_opengraph-title", "rank_math_facebook_title"),
    *("_yoast_wpseo_title", "rank_math_title"),
)
DESCRIPTIONS = (
    *("_yoast_wpseo_opengraph-description", "rank_math_facebook_description"),
    *("_yoast_wpseo_metadesc", "rank_math_description"),
)
# Plugins store much more with a post, such as a second copy of its text.
META = {"footnotes", "_thumbnail_id", "_wp_attachment_image_alt", *TITLES, *DESCRIPTIONS}
# The category of every post without one, in English and German.
NO_CATEGORY = {"uncategorized", "allgemein"}
# How often a shared block may hold another one, and how long a text may get that way.
MAX_SHARED = 5
MAX_LENGTH = 1_000_000

SHARED = re.compile(r'<!-- wp:block \{[^>]*?"ref":(\d+)[^>]*?/-->')
FOOTNOTES = re.compile(r"<!-- wp:footnotes\b[^>]*?/-->")
HTML_BLOCK = re.compile(r"<!-- wp:html\b[^>]*?-->(.*?)<!-- /wp:html -->", re.DOTALL)
# WordPress builds these blocks for each visit, so the export holds no more than a name.
DYNAMIC = re.compile(r"<!-- wp:([a-z][\w/-]*)(?:\s(?:(?!-->).)*?)?/-->", re.DOTALL)
COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)

# Shortcodes and blank lines mean nothing there.
PROTECTED = re.compile(r"<(pre|code|script|style)\b.*?</\1>", re.DOTALL | re.IGNORECASE)
KEPT = re.compile("\ue000(\\d+)\ue000")
ESCAPED = re.compile(r"\[(\[[a-zA-Z][^\[\]]*\])\]")
SOURCE_CODE = re.compile(
    r"\[(code|sourcecode|bash|css|html|javascript|js|php|python|ruby|sql|xml)\b([^\]]*)\](.*?)\[/\1\]",
    re.DOTALL,
)
CAPTION = re.compile(r"\[(wp_caption|caption)\b([^\]]*)\](.*?)\[/\1\]", re.DOTALL)
PICTURE = re.compile(r"\s*((?:<a\b[^>]*>)?\s*<img\b[^>]*>\s*(?:</a>)?)(.*)", re.DOTALL)
EMBED = re.compile(r"\[embed\b[^\]]*\]\s*(.*?)\s*\[/embed\]", re.DOTALL)
SHORTCODE = re.compile(r"\[(/?)([a-zA-Z][\w-]*)((?:[\s=][^\[\]]*)?)/?\]")
ATTRIBUTE = re.compile(r"""([\w-]+)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"']+))""")
ADDRESS_LINE = re.compile(r"(?m)^[ \t]*(https?://[^\s<>\"]+)[ \t]*$")
MEDIA = ("src", "mp4", "m4v", "webm", "ogv", "mp3", "m4a", "ogg", "wav", "flac")

LEADING_NUMBER = re.compile(r"\d+", re.ASCII)
UPLOADS = "/wp-content/uploads/"
COPY = re.compile(r"-\d+x\d+(?=\.\w+$)")
# A server of WordPress.com that shrinks images of other sites.
SHRUNK = re.compile(r"https?://i\d\.wp\.com/", re.IGNORECASE)
PICTURE_FILE = re.compile(r"\.(?:jpe?g|png|gif|webp|avif|svg)(?:\?.*)?$", re.IGNORECASE)
IMAGE_IN_CODE = re.compile(
    r"""(?:(?:https?:)?//[^\s"'()<>,]+?)?/wp-content/uploads/[^\s"'()<>,]+?\.(?:jpe?g|png|gif|webp|avif)\b""",
    re.IGNORECASE,
)
COPIES_IN_CODE = re.compile(r"""\s(?:srcset|sizes)=(?:"[^"]*"|'[^']*')""", re.IGNORECASE)
LINK_IN_CODE = re.compile(r"""(\shref=)(["'])(.*?)\2""", re.IGNORECASE)
BACKGROUND = re.compile(r"""background-image:\s*url\(["']?([^"')]+)""", re.IGNORECASE)

GALLERIES = {
    *("wp-block-gallery", "blocks-gallery-grid", "gallery"),
    *("wp-block-jetpack-tiled-gallery", "wp-block-jetpack-slideshow"),
}
# Blocks of their own, also inside of a list or a quote.
PLACES = {"chapisho-html", "chapisho-gallery", "chapisho-embed"}
FILES = {"video", "audio"}
SPECIAL = PLACES | FILES | {"img", "iframe"}
LEFT_OUT = {"form", "math", "object", "embed", "canvas", "script", "style"}
LEAVES = {*content.HEADINGS, "ul", "ol", "blockquote", "pre", "hr"}
# Blank lines separate paragraphs in these, and mean nothing in the second set.
FLOWING = {"html", "div", "blockquote", "section", "article", "main", "center", "figure", "details"}
STRICT = {"ul", "ol", "dl", "table", "thead", "tbody", "tfoot", "tr", "select", "svg", *PLACES}


# The export.


def read_entries(files: list[bytes]) -> list[dict[str, Any]]:
    """The entries of the export, oldest first. Raises ValueError for any other file."""

    blog = Blog()
    while files:
        # An export may be large, so none stays in memory once it is read.
        blog.add(CONTROLS.sub(b"", files.pop(0)))
    if not blog.is_export:
        raise ValueError("This is no export of WordPress.")
    return blog.entries()


def name_of(tag: str) -> str:
    """The name without its namespace. Both texts of an entry are called "encoded"."""

    space, _bracket, name = tag.rpartition("}")
    if name == "encoded":
        return "excerpt" if "excerpt" in space else "text"
    return name


class Blog:
    def __init__(self) -> None:
        self.is_export = False
        self.hosts: set[str] = set()
        self.mails: dict[str, str] = {}
        self.items: list[dict[str, Any]] = []

    def add(self, data: bytes) -> None:
        # Python's parser loads nothing from elsewhere, and entities could make a file grow.
        start = data.find(b"<rss")
        if start < 0 or data.find(b"<!DOCTYPE", 0, start) >= 0:
            raise ValueError("An export has no types of its own.")

        is_inside = False
        try:
            for event, found in ElementTree.iterparse(BytesIO(data), events=("start", "end")):
                name = name_of(found.tag)
                if event == "start":
                    is_inside = is_inside or name == "item"
                elif name == "item":
                    self.items.append(read_item(found))
                    found.clear()
                    is_inside = False
                elif not is_inside:
                    self.read_channel(name, found)
        except ElementTree.ParseError as error:
            raise ValueError("The file is damaged.") from error

    def read_channel(self, name: str, found: ElementTree.Element) -> None:
        if name == "wxr_version":
            self.is_export = True
        # The address of the site is the one of a network, such as wordpress.com.
        elif name in {"link", "base_blog_url"}:
            self.hosts.add(host_of(found.text or ""))
        elif name == "author":
            fields = {name_of(child.tag): child.text or "" for child in found}
            self.mails[fields.get("author_login", "")] = fields.get("author_email", "")

    def entries(self) -> list[dict[str, Any]]:
        files = {item["post_id"]: item for item in self.items if item["post_type"] == "attachment"}
        shared = {
            item["post_id"]: item["text"] for item in self.items if item["post_type"] == "wp_block"
        }
        children: dict[str, list[str]] = {}
        for item in sorted(files.values(), key=lambda each: number(each["menu_order"])):
            children.setdefault(item["post_parent"], []).append(item["post_id"])

        posts = [item for item in self.items if item["post_type"] in {"post", "page"}]
        posts = [item for item in posts if item["status"] not in {"trash", "auto-draft"}]
        posts.sort(key=lambda item: date_of(item, "post_date_gmt") or "9999")
        hosts = sorted(filter(None, self.hosts))
        found = [
            entry_of(item, files, children.get(item["post_id"], []), shared)
            | {"own_hosts": hosts, "mails": [self.mails.get(item["creator"], "")]}
            for item in posts
        ]

        others = Counter(item["post_type"] for item in self.items)
        return found + [
            {
                **{"title": name, "is_page": False, "key": "", "paths": []},
                "refusal": [Problem.TYPE.value, str(count)],
            }
            for name, count in others.items()
            if name not in OWN_TYPES | {"post", "page"}
        ]


def read_item(found: ElementTree.Element) -> dict[str, Any]:
    """The fields of an item. One that it does not have is empty."""

    item: dict[str, Any] = defaultdict(str)
    item |= {name_of(child.tag): child.text or "" for child in found}
    if item["post_type"] not in TYPES_WITH_TEXT:
        item["text"] = ""
    item["terms"] = [
        (child.get("domain", ""), unquote(child.get("nicename", "")), child.text or "")
        for child in found.iterfind("category")
    ]

    item["meta"], item["old_slugs"] = {}, []
    for child in found:
        if name_of(child.tag) != "postmeta":
            continue
        pair = {name_of(each.tag): each.text or "" for each in child}
        key, value = pair.get("meta_key", ""), pair.get("meta_value", "")
        if key == "_wp_old_slug":
            item["old_slugs"].append(unquote(value))
        elif key in META:
            item["meta"][key] = value
    return item


def host_of(address: str) -> str:
    return (parts_of(address).hostname or "").removeprefix("www.")


def parts_of(address: str) -> SplitResult:
    """The parts of an address, or none for a malformed one such as http://[your-url]/."""

    try:
        return urlsplit(address)
    except ValueError:
        return urlsplit("")


def number(words: str) -> int:
    return int(words) if words.isascii() and words.isdecimal() else 0


def date_of(item: dict[str, Any], name: str) -> str | None:
    """The date of a draft is made of zeros."""

    return None if item[name].startswith("0000") else item[name] or None


def entry_of(
    item: dict[str, Any], files: dict[str, Any], children: list[str], shared: dict[str, str]
) -> dict[str, Any]:
    """What importing.py needs of a post or page, in plain values that JSON can store."""

    meta = item["meta"]
    source = completed(item, shared)
    is_hidden = item["status"] == "private" or item["post_password"] != ""
    cover = files.get(meta.get("_thumbnail_id", ""))
    return {
        "refusal": [],
        "is_page": item["post_type"] == "page",
        "title": fragments.words(item["title"]),
        "slug": unquote(item["post_name"]),
        # The same in every export, whatever becomes of the address.
        "key": (item["guid"] or item["link"])[:500],
        "paths": paths_of(item),
        "is_public": item["status"] == "publish",
        "hidden": Problem.PRIVATE.value if is_hidden else "",
        # Another program may have stored the date in the time zone of the blog alone.
        "published_at": date_of(item, "post_date_gmt") or date_of(item, "post_date"),
        "updated_at": date_of(item, "post_modified_gmt"),
        "excerpt": fragments.words(item["excerpt"]),
        "cover": file_of(cover) if cover else {"src": "", "alt": "", "caption": ""},
        "tags": tags_of(item["terms"]),
        "share_title": shared_words(meta, TITLES),
        "share_description": shared_words(meta, DESCRIPTIONS),
        "has_code": False,
        "text": source,
        "attachments": attachments_of(source, files, children),
    }


def completed(item: dict[str, Any], shared: dict[str, str]) -> str:
    """The text with its shared blocks and footnotes, which the export keeps elsewhere."""

    source = item["text"].replace("\r\n", "\n")
    for _level in range(MAX_SHARED):
        # A block may hold itself, and would double the text each time.
        if len(source) > MAX_LENGTH or not SHARED.search(source):
            break
        source = SHARED.sub(lambda match: shared.get(match[1], "") or "<!-- wp:block /-->", source)

    if not FOOTNOTES.search(source):
        return source
    try:
        notes = json.loads(item["meta"].get("footnotes") or "[]")
        lines = "".join(f"<li>{note['content']}</li>" for note in notes)
    except ValueError, TypeError, KeyError:
        return source
    return FOOTNOTES.sub(lambda _match: f"<ol>{lines}</ol>" if lines else "", source)


def paths_of(item: dict[str, Any]) -> list[str]:
    """Every address of the entry, also a former one and the one with its number."""

    path = unquote(parts_of(item["link"]).path).strip("/")
    folder = path.rpartition("/")[0]
    former = [f"{folder}/{slug}".strip("/") for slug in item["old_slugs"]] if path else []
    return [each for each in (path, f"?p={item['post_id']}", *former) if each and len(each) <= 500]


def tags_of(terms: Iterable[tuple[str, str, str]]) -> list[dict[str, str]]:
    """Tags and categories, which are the same here."""

    found: dict[str, dict[str, str]] = {}
    for domain, slug, name in terms:
        if domain == "post_tag" or (domain == "category" and slug not in NO_CATEGORY):
            name = unescape(name)
            found.setdefault(name.lower(), {"name": name, "slug": slug})
    return list(found.values())


def shared_words(meta: dict[str, str], keys: Iterable[str]) -> str:
    """The first one that is no pattern. A % marks what only the plugin can fill."""

    return next((meta[key] for key in keys if meta.get(key) and "%" not in meta[key]), "")


def file_of(item: dict[str, Any]) -> dict[str, str]:
    return {
        "src": item["attachment_url"] or item["guid"],
        "alt": item["meta"].get("_wp_attachment_image_alt", ""),
        "caption": item["excerpt"],
    }


def attachments_of(source: str, files: dict[str, Any], children: list[str]) -> list[dict[str, Any]]:
    """The images that the text names by their numbers."""

    named = set(re.findall(r"wp-image-(\d+)", source))
    for found in re.findall(r"""\[gallery\b[^\]]*?\b(?:ids|include)=["']([^"']+)""", source):
        named |= set(re.findall(r"\d+", found))
    # A gallery without numbers shows all images that somebody uploaded for the post.
    own = children if re.search(r"\[gallery\b(?![^\]]*\b(?:ids|include)=)", source) else []
    numbers = dict.fromkeys([*own, *sorted(named, key=int)])
    return [
        {"id": int(each), "is_child": each in own, **file_of(files[each])}
        for each in numbers
        if each in files
    ]


# The texts.


class Translator(old_blogs.Translator):
    """Turns the HTML of one text."""

    image_in_code = IMAGE_IN_CODE

    def __init__(self, base: str, files: Files, data: dict[str, Any]) -> None:
        super().__init__(base, files, data)
        self.hosts = {*data["own_hosts"], host_of(base)}
        self.attachments = {each["id"]: each for each in data["attachments"]}

    def translate(self, source: str) -> dict[str, Any]:
        source = source.replace("\r\n", "\n")
        # WordPress itself asks this way.
        is_classic = "<!-- wp:" not in source
        page = fragments.tree(self.prepared(source, is_classic=is_classic))
        if is_classic:
            add_paragraphs(page)
        for each in page.descendants():
            self.prepare(each)
        return {"root": element("root", self.flow(page))}

    # Addresses.

    def is_own(self, url: str) -> bool:
        return url.startswith("/") and not url.startswith("//") or host_of(url) in self.hosts

    def target(self, url: str) -> str:
        """Where a link leads. One to the old blog becomes a path, which works on the new one."""

        url = url.strip()
        if not url or url.startswith("#") or not self.is_own(url):
            return url
        parts = urlsplit(url)
        if UPLOADS in parts.path:
            self.problem(Problem.FILE, self.source(url))
            return self.source(url)
        query = f"?{parts.query}" if parts.query else ""
        return f"{parts.path or '/'}{query}" + (f"#{parts.fragment}" if parts.fragment else "")

    def source(self, url: str) -> str:
        try:
            url = urljoin(f"{self.base}/", url.strip())
        except ValueError:
            return url
        if not self.is_own(url):
            return url
        # Old texts name the address of their time, such as one without HTTPS.
        base = urlsplit(self.base)
        return urlsplit(url)._replace(scheme=base.scheme, netloc=base.netloc).geturl()

    def own_html(self, html: str) -> str:
        def changed(match: re.Match[str]) -> str:
            target = escape(self.target(unescape(match[3])))
            return f"{match[1]}{match[2]}{target}{match[2]}"

        return LINK_IN_CODE.sub(changed, html)

    # Before the HTML is read.

    def prepared(self, source: str, *, is_classic: bool) -> str:
        """The text without comments and shortcodes. Elements of our own stand for some of them."""

        kept: list[str] = []

        def keep(words: str) -> str:
            kept.append(words)
            return f"\ue000{len(kept) - 1}\ue000"

        def keep_code(match: re.Match[str]) -> str:
            name = attributes_of(match[2]).get("lang") or attributes_of(match[2]).get("language")
            language = name or (match[1] if match[1] not in {"code", "sourcecode"} else "")
            source = KEPT.sub(lambda inner: kept[int(inner[1])], match[3])
            code = escape(unescape(source), quote=False)
            return keep(f'<pre class="language-{escape(language)}">{code}</pre>')

        def keep_html(match: re.Match[str]) -> str:
            code = COPIES_IN_CODE.sub("", match[1].strip())
            return keep(f'<chapisho-html data-code="{escape(code)}"></chapisho-html>')

        source = HTML_BLOCK.sub(keep_html, source.replace("\ue000", ""))
        for name in DYNAMIC.findall(source):
            self.problem(Problem.LEFT_OUT, name)
        source = COMMENT.sub("", source)
        source = PROTECTED.sub(lambda match: keep(match[0]), source)
        source = SOURCE_CODE.sub(keep_code, source)
        source = ESCAPED.sub(lambda match: keep(match[1]), source)
        source = CAPTION.sub(caption_figure, source)
        source = EMBED.sub(lambda match: embed_place(unescape(match[1])), source)
        source = self.without_shortcodes(source)
        if is_classic:
            source = ADDRESS_LINE.sub(lambda match: embed_place(unescape(match[1]), 1), source)
        # A kept piece may hold another one.
        for _level in range(2):
            source = KEPT.sub(lambda match: kept[int(match[1])], source)
        return source

    def without_shortcodes(self, source: str) -> str:
        closed = {name for slash, name, _words in SHORTCODE.findall(source) if slash}

        def replaced(match: re.Match[str]) -> str:
            slash, name, words = match.groups()
            given = attributes_of(words)
            if name == "gallery" and slash:
                return ""
            if name == "gallery":
                pairs = ((f"data-{key}", value) for key, value in given.items())
                inner = "".join(f' {key}="{escape(value)}"' for key, value in pairs)
                return f"<chapisho-gallery{inner}></chapisho-gallery>"
            if name in {"youtube", "vimeo"} and (
                address := re.search(r"https?://[^\s\"']+", words)
            ):
                return embed_place(unescape(address[0]))
            if name in FILES and not slash:
                if address := next((given[key] for key in MEDIA if given.get(key)), ""):
                    return format_html('<{0} src="{1}"></{0}>', name, unescape(address))

            before, after = source[: match.start()], source[match.end() :]
            is_alone = before.rpartition("\n")[2].strip() == after.partition("\n")[0].strip() == ""
            # Anything else may be words in brackets, such as [sic].
            if not (slash or given or name in closed or is_alone):
                return match[0]
            self.problem(Problem.SHORTCODE, f"[{name}]")
            return ""

        return SHORTCODE.sub(replaced, source)

    # Once the HTML is read.

    def prepare(self, found: Element) -> None:
        # Signs such as the plus of an accordion, which its theme draws.
        found.children = [
            child
            for child in found.children
            if isinstance(child, str) or child.attributes.get("aria-hidden") != "true"
        ]
        if found.name == "pre":
            # Anywhere else, a break is a node of its own.
            replace_breaks(found)
        elif found.name == "a" and not (images_in(found) and not fragments.words_of(found)):
            address = self.target(found.attributes.get("href", ""))
            # Headings and footnotes have no address here.
            found.attributes["href"] = "" if address.startswith("#") else address

    def flow(self, parent: Element, *, is_inside: bool = False) -> Iterator[Node]:
        for is_line, group in groupby(parent.children, fragments.is_inline):
            if is_line:
                yield from self.line(group)
            else:
                for child in group:
                    yield from self.block(child, is_inside=is_inside)  # ty: ignore[invalid-argument-type]

    def line(self, group: Iterable[Element | str]) -> Iterator[Node]:
        """A paragraph, which ends where an image stands."""

        words: list[Element | str] = []
        for child in group:
            found = images_in(child)
            if found:
                yield from words_line(words)
                words = []
                yield from (node for image in found for node in self.image(image))
            if not found or fragments.words_of(child):
                words.append(child)
        yield from words_line(words)

    def block(self, found: Element, *, is_inside: bool = False) -> Iterator[Node]:
        name, classes = found.name, {*found.classes}
        if name in LEFT_OUT:
            self.problem(Problem.LEFT_OUT, name)
        elif name in UNREAD or name == "svg":
            return
        elif name in SPECIAL:
            yield from self.special(found)
        elif classes & GALLERIES and len(images_in(found)) > 1:
            yield from self.gallery(found)
        elif "wp-block-embed" in classes:
            yield from self.embed(found)
        elif "wp-block-file" in classes:
            yield from self.file(found)
        elif "wp-block-verse" in classes:
            verse = fragments.tree(markup_inside(found).replace("\n", "<br>"))
            yield from words_line(verse.children)
        elif address := BACKGROUND.search(found.attributes.get("style", "")):
            yield from self.image(Element("img", {"src": address[1]}))
            yield from self.flow(found, is_inside=is_inside)
        elif name == "figure" or "wp-caption" in classes:
            yield from self.figure(found)
        elif name == "details":
            yield from self.details(found)
        elif name == "table":
            yield from self.table(found)
        elif name in LEAVES:
            yield from fragments.block(found, is_inside=is_inside)
            # What the editor has no place for there comes behind it.
            inside = found.descendants()
            for each in inside:
                if each.name in SPECIAL:
                    yield from self.special(each)
        else:
            yield from self.flow(found, is_inside=is_inside)

    def special(self, found: Element) -> Iterator[Node]:
        given = found.attributes
        if found.name == "img":
            yield from self.image(found)
        elif found.name == "iframe":
            if given.get("src"):
                address, height = (
                    self.source(given["src"]),
                    LEADING_NUMBER.match(given.get("height", "")),
                )
                yield from self.embedded(
                    address,
                    given.get("title", ""),
                    frame=address,
                    height=int(height[0]) if height else 0,
                )
        elif found.name in FILES:
            inside = found.descendants()
            sources = [each.attributes.get("src", "") for each in [found, *inside]]
            if address := next(
                (each for each in sources if each and not each.startswith("data:")), ""
            ):
                yield self.file_link(address, "")
        elif found.name == "chapisho-html":
            yield from self.code(given.get("data-code", ""))
        elif found.name == "chapisho-gallery":
            yield from self.numbered_gallery(given)
        elif found.name == "chapisho-embed":
            address = given.get("data-url", "")
            if "data-line" not in given:
                yield from self.embedded(address)
            elif node := self.files.embed(address):
                yield node
            else:
                # WordPress shows such a line as a link, unless it knows the site.
                yield paragraph(fragments.link(self.target(address), [text(address)]))

    def code(self, source: str) -> Iterator[Node]:
        only = fragments.only_element(source)
        if only and only.name == "iframe":
            yield from self.special(only)
        else:
            yield from self.custom(source)

    def image(self, found: Element) -> Iterator[Node]:
        if shown := self.stored(found):
            link = next((each for each in found.parents() if each.name == "a"), None)
            address = (
                link.attributes.get("href", "") if link and not fragments.words_of(link) else ""
            )
            # A link to the image itself, or to its page, is the work of WordPress.
            is_usual = PICTURE_FILE.search(address) or "attachment" in address
            is_usual = is_usual or (link and "attachment" in link.attributes.get("rel", ""))
            if address and not is_usual:
                self.problem(Problem.LINK, address)
            yield {"type": "image", "version": 1, "image": shown, "caption": "", "size": "regular"}

    def stored(self, found: Element, caption: str = "") -> int:
        """The number of the image, in the largest size that the old blog has."""

        given = found.attributes
        address = given.get("src", "")
        if not address or address.startswith("data:"):
            # A plugin may load images late.
            address = given.get("data-src") or given.get("data-lazy-src") or address
        alt = given.get("alt", "") or caption
        named = re.search(r"wp-image-(\d+)", given.get("class", ""))
        known = self.attachments.get(int(named[1])) if named else None
        if known:
            return self.load(known["src"], alt or known["alt"])
        if not address or address.startswith("data:"):
            if address:
                self.problem(Problem.IMAGE, address.partition(";")[0])
            return 0

        address = self.source(SHRUNK.sub("https://", address))
        largest = address
        if self.is_own(address):
            address = address.partition("?")[0]
            largest = COPY.sub("", address)
        if largest != address and (number := self.files.image(largest, alt)):
            return number
        return self.load(address, alt)

    def figure(self, found: Element) -> Iterator[Node]:
        caption = take_caption(found)
        blocks = list(self.flow(found))
        if not blocks:
            return
        if len(blocks) == 1 and blocks[0]["type"] == "image":
            classes = {*found.classes}
            size = "wide" if "alignwide" in classes else "full" if "alignfull" in classes else ""
            yield blocks[0] | {"caption": caption, "size": size or "regular"}
            return
        yield from blocks
        yield from self.below(caption)

    def gallery(self, found: Element) -> Iterator[Node]:
        yield from self.pictures(
            [self.stored(each, caption_near(each, found)) for each in images_in(found)],
            caption_of(found),
        )

    def numbered_gallery(self, given: dict[str, str]) -> Iterator[Node]:
        """The shortcode [gallery], which names images by their numbers."""

        named = given.get("data-ids") or given.get("data-include") or ""
        numbers = [int(each) for each in re.findall(r"\d+", named)]
        if not named:
            numbers = [each["id"] for each in self.attachments.values() if each["is_child"]]
        without = {int(each) for each in re.findall(r"\d+", given.get("data-exclude", ""))}
        known = [self.attachments[each] for each in numbers if each in self.attachments]
        if len(known) < len(numbers) or not known:
            # The export may hold posts alone.
            self.problem(Problem.LEFT_OUT, "gallery")
        yield from self.pictures(
            [
                self.load(each["src"], each["alt"] or fragments.words(each["caption"]))
                for each in known
                if each["id"] not in without
            ],
            "",
        )

    def pictures(self, numbers: list[int], caption: str) -> Iterator[Node]:
        if images := [{"image": each} for each in numbers if each]:
            yield {"type": "gallery", "version": 1, "images": images, "caption": caption}

    def embed(self, found: Element) -> Iterator[Node]:
        caption = take_caption(found)
        if address := fragments.words_of(found):
            yield from self.embedded(address)
            yield from self.below(caption)
        else:
            yield from self.flow(found)

    def file(self, found: Element) -> Iterator[Node]:
        links = [each for each in found.walk() if isinstance(each, Element) and each.name == "a"]
        if address := links[0].attributes.get("href") if links else "":
            yield self.file_link(address, fragments.words_of(links[0]))

    def details(self, found: Element) -> Iterator[Node]:
        for child in fragments.elements(found):
            if child.name == "summary":
                yield from self.title(markup_inside(child), "h3")
                found.children.remove(child)
                break
        yield from self.flow(found)

    def table(self, found: Element) -> Iterator[Node]:
        if made := fragments.table(found):
            yield made
        else:
            yield from self.custom(COPIES_IN_CODE.sub("", markup(found)))


def attributes_of(words: str) -> dict[str, str]:
    """Those of a shortcode. An editor may have made its quotation marks beautiful."""

    words = re.sub("[“”″]", '"', unescape(words))
    return {name.lower(): a or b or c for name, a, b, c in ATTRIBUTE.findall(words)}


def caption_figure(match: re.Match[str]) -> str:
    given = attributes_of(match[2])
    parts = PICTURE.fullmatch(match[3])
    image, words = parts.groups() if parts else (match[3], "")
    caption = words.strip() or given.get("caption", "")
    return f"<figure>{image}<figcaption>{caption}</figcaption></figure>"


def embed_place(address: str, is_line: int = 0) -> str:
    line = ' data-line="1"' if is_line else ""
    return f'<chapisho-embed data-url="{escape(address)}"{line}></chapisho-embed>'


def images_in(found: Element | str) -> list[Element]:
    if isinstance(found, str):
        return []
    inside = [found, *found.descendants()]
    return [each for each in inside if each.name == "img"]


def words_line(children: Iterable[Element | str]) -> Iterator[Node]:
    line = fragments.nodes_of(fragments.tidy(fragments.runs(*children)))
    # People used a no-break space to keep an empty line.
    if any(content.one_line(each.get("text", "x")) for each in line if each["type"] != "linebreak"):
        yield paragraph(*line)


def take_caption(found: Element) -> str:
    """Remove the caption, which would be a paragraph otherwise."""

    for each in found.descendants():
        if each.name == "figcaption" or "wp-caption-text" in each.classes:
            if each.parent:
                each.parent.children.remove(each)
            return fragments.words_of(*each.children)
    return ""


def caption_of(found: Element) -> str:
    own = [each for each in fragments.elements(found) if each.name == "figcaption"]
    return fragments.words_of(*own[0].children) if own else ""


def caption_near(image: Element, gallery: Element) -> str:
    """The caption of one image in a gallery, which has none of its own here."""

    for each in image.parents():
        if each is gallery:
            break
        if each.name == "figure":
            return caption_of(each)
    return ""


def markup(found: Element | str) -> str:
    """The HTML of an element."""

    if isinstance(found, str):
        return escape(found, quote=False)
    given = "".join(f' {name}="{escape(value)}"' for name, value in found.attributes.items())
    if found.name in VOID:
        return f"<{found.name}{given}>"
    return f"<{found.name}{given}>{markup_inside(found)}</{found.name}>"


def markup_inside(found: Element) -> str:
    return "".join(map(markup, found.children))


def replace_breaks(found: Element) -> None:
    for each in [found, *found.descendants()]:
        each.children = [
            "\n" if isinstance(child, Element) and child.name == "br" else child
            for child in each.children
        ]


def add_paragraphs(parent: Element) -> None:
    """What WordPress does with an older text for each visit, in its function wpautop()."""

    if parent.name in {"pre", "script", "style"}:
        return
    for child in fragments.elements(parent):
        add_paragraphs(child)
    if parent.name in STRICT:
        return

    found: list[Element | str] = []
    line: list[Element | str] = []

    def close() -> None:
        nonlocal line
        if line:
            found.append(Element("p", {}, parent, line))
            line = []

    is_flowing = parent.name in FLOWING
    for child in parent.children:
        if isinstance(child, str):
            # A line break in the text and one in the HTML are the same.
            if line and isinstance(line[-1], Element) and line[-1].name == "br":
                child = child.removeprefix("\n")
            for position, part in enumerate(re.split(r"\n\s*\n", child) if is_flowing else [child]):
                if position:
                    close()
                line += with_breaks(part)
        elif is_flowing and not fragments.is_inline(child):
            close()
            found.append(child)
        else:
            line.append(child)
    if is_flowing:
        close()
    parent.children = found if is_flowing else line


def with_breaks(words: str) -> list[Element | str]:
    found: list[Element | str] = []
    for position, line in enumerate(words.split("\n")):
        found += [Element("br")] if position else []
        found += [line] if line else []
    return found
