# SPDX-License-Identifier: AGPL-3.0-or-later
"""The HTML, CSS and JavaScript that editors write themselves, in a block of a post or page.

nh3 closes open elements and removes what runs code, so a mistake stays within the block.
The studio never shows this HTML in its own pages, since htmx would follow its attributes.
"""

import re
from html.parser import HTMLParser
from typing import NamedTuple
from urllib.parse import urlsplit

import nh3
from django.conf import settings
from django.utils.translation import gettext as _

# Characters of one kind of code in a block.
MAX_LENGTH = 100_000


class Code(NamedTuple):
    html: str = ""
    css: str = ""
    js: str = ""


DRAWING = {
    *("svg", "g", "path", "circle", "ellipse", "line", "polyline", "polygon", "rect", "text"),
    *("tspan", "defs", "linearGradient", "radialGradient", "stop", "clipPath", "mask"),
}
TAGS = (
    nh3.ALLOWED_TAGS
    | DRAWING
    | {
        *("address", "audio", "button", "canvas", "dialog", "fieldset", "form", "input", "label"),
        *("legend", "meter", "optgroup", "option", "output", "picture", "progress", "section"),
        *("select", "source", "textarea", "track", "video"),
    }
)
SHAPES = {
    *("viewBox", "preserveAspectRatio", "width", "height", "x", "y", "x1", "y1", "x2", "y2"),
    *("cx", "cy", "r", "rx", "ry", "fx", "fy", "d", "points", "dx", "dy", "transform", "offset"),
    *("fill", "fill-opacity", "fill-rule", "clip-rule", "clip-path", "mask", "opacity", "stroke"),
    *("stroke-width", "stroke-linecap", "stroke-linejoin", "stroke-dasharray", "stroke-opacity"),
    *("stroke-dashoffset", "stop-color", "stop-opacity", "text-anchor", "dominant-baseline"),
    *("gradientUnits", "gradientTransform", "clipPathUnits", "maskUnits", "font-size", "xmlns"),
}
MEDIA = {
    "src",
    "width",
    "height",
    "controls",
    "loop",
    "muted",
    "autoplay",
    "playsinline",
    "preload",
}
CONTROL = {"name", "value", "type", "disabled", "required", "autocomplete", "form"}
ATTRIBUTES: dict[str, set[str]] = {
    **nh3.ALLOWED_ATTRIBUTES,
    **dict.fromkeys(DRAWING, SHAPES),
    "*": {
        *("class", "id", "style", "title", "lang", "dir", "role", "hidden", "tabindex", "popover"),
        *("inert", "translate"),
    },
    "a": {"href", "hreflang", "target", "rel", "download"},
    "img": {"src", "srcset", "sizes", "alt", "width", "height", "loading", "decoding"},
    "source": {"src", "srcset", "sizes", "type", "media", "width", "height"},
    "track": {"src", "kind", "srclang", "label", "default"},
    "audio": MEDIA,
    "video": MEDIA | {"poster"},
    "canvas": {"width", "height"},
    "details": {"open", "name"},
    "dialog": {"open"},
    "form": {"action", "method", "name", "autocomplete", "novalidate"},
    "label": {"for"},
    "output": {"for", "name"},
    "meter": {"value", "min", "max", "low", "high", "optimum"},
    "progress": {"value", "max"},
    "button": CONTROL | {"popovertarget", "popovertargetaction"},
    "input": CONTROL
    | {"checked", "placeholder", "min", "max", "step", "pattern", "readonly", "inputmode"}
    | {"minlength", "maxlength", "list", "size"},
    "select": CONTROL | {"multiple", "size"},
    "option": {"value", "selected", "disabled", "label"},
    "optgroup": {"label", "disabled"},
    "textarea": CONTROL | {"rows", "cols", "placeholder", "readonly", "minlength", "maxlength"},
    "fieldset": {"disabled", "name"},
}
# content.py writes them for embeds, and blog.py builds the policy of a page from them.
RESERVED = {"data-host", "data-provider", "data-video"}
SCHEMES = {"http", "https", "mailto", "tel"}
# What a browser loads by itself, unlike the target of a link.
SOURCES = {"src", "srcset", "poster"}
REMOTE = re.compile(
    r"""(?:url\(\s*["']?|@import\s+["']?)(https?://[^"')\s;]+|//[^"')\s;]+)""", re.I
)


# Braces, and before them what may hold some without a meaning.
CSS_PARTS = re.compile(
    r"""
    /\*.*?(?:\*/|\Z)                          # a comment
    | "(?:\\.|[^"\\\n\f])*"?                  # a string, which ends with its line
    | '(?:\\.|[^'\\\n\f])*'?
    | \burl\(\s*(?!["'\s])(?:\\.|[^)\\])*\)?  # an address without quotes
    | \\.                                     # an escaped character
    | [{}]
    """,
    re.VERBOSE | re.DOTALL | re.IGNORECASE,
)


REMOTE_IMPORT = re.compile(
    r"""\b(?:import|from)\s*\(?\s*["'`]((?:https?:)?//[^"'`\s]+)""", re.IGNORECASE
)
# What ends a <script> early, or lets it go on after its end.
SCRIPT_END = re.compile(r"<(?=/script|!--)", re.IGNORECASE)


def _own_address(tag: str, name: str, value: str) -> str | None:
    if name in RESERVED:
        return None
    if name in SOURCES:
        # Somebody copied it in the studio. The blog has the same files, and loads no others.
        return value.replace(settings.SITE_URL + settings.MEDIA_URL, settings.MEDIA_URL)
    return value


def clean(source: str) -> str:
    """The HTML with every element closed, and without scripts, styles and handlers."""

    return nh3.clean(
        source,
        tags=TAGS,
        attributes=ATTRIBUTES,
        attribute_filter=_own_address,
        generic_attribute_prefixes={"data-", "aria-"},
        url_schemes=SCHEMES,
        link_rel=None,
    )


def scoped(css: str) -> str:
    """The content of a <style> whose rules hold for its parent alone."""

    # To CSS, the backslash changes nothing.
    css, _surplus = balanced(with_plain_lines(css).replace("</", r"<\/"))
    return "@scope {\n" + css + "\n}"


def script(js: str) -> str:
    """The content of a <script>."""

    # Such text stands in strings, where this means the same character.
    return SCRIPT_END.sub(r"\\x3C", with_plain_lines(js))


def with_plain_lines(code: str) -> str:
    """The code with the ends of lines that a browser reads, since the policy holds its hash."""

    return code.replace("\r\n", "\n").replace("\r", "\n")


def balanced(css: str) -> tuple[str, int]:
    """The CSS without braces that close nothing, and their number.

    Such a brace would end the scope, and the rules after it would reach the whole page.
    """

    depth = surplus = 0

    def keep(match: re.Match[str]) -> str:
        nonlocal depth, surplus
        if match[0] == "{":
            depth += 1
        elif match[0] == "}" and depth:
            depth -= 1
        elif match[0] == "}":
            surplus += 1
            # Nothing at all would join its neighbours, such as to </style>.
            return " "
        return match[0]

    return CSS_PARTS.sub(keep, css), surplus


class _Findings(HTMLParser):
    def __init__(self):
        super().__init__()
        self.elements: dict[str, None] = {}
        self.handlers: dict[str, None] = {}
        self.addresses: list[str] = []
        self.scripts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        source = dict(attrs).get("src") or ""
        if tag == "script" and host_of(source):
            self.scripts.append(source)
            return
        if tag not in KNOWN:
            self.elements[tag] = None
            return

        for name, value in attrs:
            if name.startswith("on"):
                self.handlers[name] = None
            elif name in SOURCES:
                self.addresses += [
                    part.split()[0] for part in (value or "").split(",") if part.strip()
                ]


# The parser writes every name in lower case. These have no content, so nobody misses them.
KNOWN = {tag.lower() for tag in TAGS} | {"html", "head", "body", "meta", "title"}


def problems(code: Code, own_hosts: set[str]) -> list[str]:
    """What the page leaves out or a browser refuses, for whoever writes the code."""

    found = _Findings()
    found.feed(code.html)
    found.close()
    addresses = [*found.addresses, *REMOTE.findall(code.css)]
    scripts = [*found.scripts, *REMOTE_IMPORT.findall(code.js)]
    own = {*own_hosts, host_of(settings.SITE_URL), ""}
    hosts = sorted({host_of(address) for address in addresses} - own)
    script_hosts = sorted({host_of(address) for address in scripts} - own)
    if any(host_of(address) in own for address in found.scripts):
        found.elements["script"] = None

    messages = []
    if found.elements:
        names = ", ".join(found.elements)
        messages.append(_("The page leaves out these elements: {names}.").format(names=names))
    if found.handlers:
        names = ", ".join(found.handlers)
        messages.append(_("The page leaves out these attributes: {names}.").format(names=names))
    if hosts:
        names = ", ".join(hosts)
        text = _("Files from other servers do not load: {names}. Please use the media.")
        messages.append(text.format(names=names))
    if script_hosts:
        names = ", ".join(script_hosts)
        text = _("Scripts from other servers do not load: {names}. Please paste their code here.")
        messages.append(text.format(names=names))
    if balanced(code.css)[1]:
        messages.append(_("The CSS closes more braces } than it opens."))
    return messages


def host_of(address: str) -> str:
    """The host with its port, or "" for an address without one."""

    try:
        return urlsplit(address).netloc.lower()
    except ValueError:
        return ""
