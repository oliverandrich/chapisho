# SPDX-License-Identifier: AGPL-3.0-or-later
"""The HTML that editors write themselves, in a block of a post or page.

It may hold <style> and <script> elements. nh3 closes open elements and removes handlers,
so a mistake stays within the block.
Code with a script stands in a frame without an origin, so it reaches nothing outside of it.
The studio never shows this HTML in its own pages, since htmx would follow its attributes.
"""

import re
from html import escape, unescape
from html.parser import HTMLParser
from urllib.parse import urlsplit

import nh3
from django.conf import settings
from django.template.loader import render_to_string
from django.utils.html import format_html
from django.utils.safestring import SafeString, mark_safe
from django.utils.translation import gettext as _

# Characters of the code in a block.
MAX_LENGTH = 300_000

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
# Without the `src` of a script, since none loads from another server.
CODE_ATTRIBUTES = {"style": {"media"}, "script": {"type"}}
CODE_TAGS = set(CODE_ATTRIBUTES)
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
# In what nh3 writes, since it escapes < and > in texts and attributes.
CODE_ELEMENT = re.compile(r"<(style|script)([^>]*)>(.*?)</\1>", re.DOTALL)
# The same, with the edges of an SVG.
CODE_OR_DRAWING = re.compile(CODE_ELEMENT.pattern + r"|<(/?)svg\b", re.DOTALL)
SCRIPT_TAG = re.compile(r"<(?=/?script)", re.IGNORECASE)


def _own_address(tag: str, name: str, value: str) -> str | None:
    if name in RESERVED:
        return None
    if name in SOURCES:
        # Somebody copied it in the studio. The blog has the same files, and loads no others.
        return value.replace(settings.SITE_URL + settings.MEDIA_URL, settings.MEDIA_URL)
    return value


def clean(source: str, *, with_code: bool = False) -> str:
    """The HTML with every element closed and without handlers, by default also without code."""

    return nh3.clean(
        source,
        tags=TAGS | CODE_TAGS if with_code else TAGS,
        clean_content_tags={"title"} if with_code else {"title"} | CODE_TAGS,
        attributes=ATTRIBUTES | CODE_ATTRIBUTES if with_code else ATTRIBUTES,
        attribute_filter=_own_address,
        generic_attribute_prefixes={"data-", "aria-"},
        url_schemes=SCHEMES,
        link_rel=None,
    )


def for_page(source: str) -> str:
    """The HTML with its scripts, and in front of it the CSS, which holds for its parent alone."""

    html = clean(source, with_code=True)
    if "<!--" in html:
        # Only code still holds this. With <script> after it, a script goes on after its end.
        html = clean(CODE_ELEMENT.sub(_without_script_start, html), with_code=True)

    # The scope of a <style> is its parent, so all of them move to the start of the block.
    styles, scripts = [], []
    depth = 0

    def take(match: re.Match[str]) -> str:
        nonlocal depth
        name, attributes, code, slash = match.groups()
        if not name:
            depth += -1 if slash else 1
            return match[0]
        if not code.strip():
            return ""
        if name == "script" and not depth:
            return match[0]

        if depth:
            # Inside of an SVG, code is text, whose hash would not match. Outside, it is raw.
            code = unescape(code)
        if name == "script":
            scripts.append(f"<script{attributes}>{without_script_tags(code)}</script>")
        else:
            styles.append(f"<style{attributes}>{scoped(code)}</style>")
        return ""

    html = CODE_OR_DRAWING.sub(take, html)
    return "".join([*styles, html, *scripts])


def has_script(source: str) -> bool:
    """Whether what for_page() returned needs a frame. Even the word in a text is enough."""

    return "<script" in source


# As frames.mjs says it. A frame that needs more scrolls.
MAX_HEIGHT = 5000
# A form tells its script about a click only if it may be sent.
# Without allow-same-origin, the frame has neither the cookies nor the rights of the page.
SANDBOX = (
    "allow-scripts allow-forms allow-modals allow-downloads allow-popups"
    " allow-popups-to-escape-sandbox allow-top-navigation-by-user-activation"
)
# blog.py puts the stylesheets of the finished page here. In the frame, it is a comment.
STYLESHEETS = "<!--stylesheets-->"


def framed(html: str, height: int, narrow_height: int) -> SafeString:
    """The frame with a document of its own. The heights are those that the editor measured."""

    document = render_to_string(
        "html_block.html", {"html": mark_safe(html), "stylesheets": mark_safe(STYLESHEETS)}
    )
    # CSS instead of attributes, since the page is on the screen before a script runs.
    rules = "iframe { display: block; width: 100%; border: 0"
    if height > 0:
        rules += f"; height: {min(height, MAX_HEIGHT)}px"
    rules += " }"
    if narrow_height > 0:
        narrow = min(narrow_height, MAX_HEIGHT)
        rules += f"\n@media (width < 548px) {{ iframe {{ height: {narrow}px }} }}"
    # content.CODE_FRAME reads the document again.
    return format_html(
        '<style>{}</style><iframe srcdoc="{}" sandbox="{}" title="{}" loading="lazy"></iframe>',
        mark_safe(scoped(rules)),
        # Django takes what a template returns for escaped already.
        mark_safe(escape(document)),
        SANDBOX,
        _("Interactive content"),
    )


def _without_script_start(match: re.Match[str]) -> str:
    name, attributes, code = match.groups()
    if name == "script":
        code = without_script_tags(code)
    return f"<{name}{attributes}>{code}</{name}>"


def without_script_tags(code: str) -> str:
    # Such text stands in strings, where this means the same character, also in JSON.
    return SCRIPT_TAG.sub(r"\\u003C", code)


def is_empty(source: str) -> bool:
    """Whether readers see nothing. A script may build everything that they see."""

    return not clean(source).strip() and not has_script(for_page(source))


def scoped(css: str) -> str:
    """The content of a <style> whose rules hold for its parent alone."""

    # To CSS, the backslash changes nothing.
    css, _surplus = balanced(css.replace("</", r"<\/"))
    return "@scope {\n" + css + "\n}"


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
        # The code of each element.
        self.code: dict[str, list[str]] = {"style": [], "script": []}
        self.open = ""

    def handle_data(self, data: str) -> None:
        if self.open:
            self.code[self.open][-1] += data

    def handle_endtag(self, tag: str) -> None:
        self.open = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.open = tag if tag in self.code else ""
        if self.open:
            self.code[tag].append("")
        if tag == "script":
            self.scripts += [value or "" for name, value in attrs if name == "src"]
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
KNOWN = {tag.lower() for tag in TAGS | CODE_TAGS} | {"html", "head", "body", "meta", "title"}


def problems(source: str, own_hosts: set[str]) -> list[str]:
    """What the page leaves out or a browser refuses, for whoever writes the code."""

    found = _Findings()
    found.feed(source)
    found.close()
    styles = found.code["style"]
    addresses = [*found.addresses, *REMOTE.findall("\n".join(styles))]
    scripts = [*found.scripts, *REMOTE_IMPORT.findall("\n".join(found.code["script"]))]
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
    if any(balanced(css)[1] for css in styles):
        messages.append(_("The CSS closes more braces } than it opens."))
    return messages


def host_of(address: str) -> str:
    """The host with its port, or "" for an address without one."""

    try:
        return urlsplit(address).netloc.lower()
    except ValueError:
        return ""
