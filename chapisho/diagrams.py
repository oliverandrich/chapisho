# SPDX-License-Identifier: AGPL-3.0-or-later
"""Diagrams in posts and pages: Mermaid's text becomes an SVG, which the CSS of a theme colors.

Pele draws it. It is written in JavaScript and runs here in QuickJS, without access to files or
the network. Readers load no script, and assets/css/diagrams.css holds the styles, since the
security policy blocks those in the SVG.
"""

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from xml.etree import ElementTree

import quickjs
from django.utils import timezone
from django.utils.safestring import SafeString, mark_safe
from django.utils.translation import gettext as _

PELE = Path(__file__).parent / "vendor" / "pele" / "pele.global.js"

# The limits for one diagram, and for all of them in one post or page.
MAX_CODE = 10_000
MAX_SECONDS = 1.0
RETRY_SECONDS = 60
MAX_MEMORY = 128 * 1024 * 1024
MAX_SVG = 200_000

SVG = "http://www.w3.org/2000/svg"
ElementTree.register_namespace("", SVG)

ELEMENTS = {
    *("svg", "g", "defs", "linearGradient", "stop", "title", "desc"),
    *("rect", "circle", "ellipse", "line", "path", "polygon", "polyline", "text", "tspan"),
}
# What a style of the author may set. SVG knows each one as an attribute too.
STYLES = {
    *("fill", "fill-opacity", "stroke", "stroke-width", "stroke-dasharray", "stroke-opacity"),
    *("opacity", "font-size", "font-style", "font-weight", "text-decoration", "font-family"),
    *("rx", "ry", "letter-spacing", "stroke-dashoffset", "stroke-linecap", "stroke-linejoin"),
}
ATTRIBUTES = STYLES | {
    *("viewBox", "width", "height", "x", "y", "x1", "y1", "x2", "y2", "dx", "dy"),
    *("cx", "cy", "r", "d", "points", "transform", "offset", "stop-color", "stop-opacity"),
    *("text-anchor", "dominant-baseline", "baseline-shift", "gradientUnits"),
    *("stroke-miterlimit", "fill-rule", "clip-rule", "id", "role"),
    *("aria-roledescription", "aria-labelledby", "aria-describedby"),
    "{http://www.w3.org/XML/1998/namespace}space",
}
# A place inside of the same drawing, such as a gradient. Any other address loads something.
FOREIGN_URL = re.compile(r"url\((?!#[\w-]+\))", re.IGNORECASE)
WRONG_LINE = re.compile(r"error on line (\d+)")

DRAW = """
function draw(code, options) {
    try {
        return JSON.stringify({ svg: pele.render(code, JSON.parse(options)).svg });
    } catch (error) {
        if (!(error instanceof pele.PeleError)) throw error;
        return JSON.stringify({ error: error.message });
    }
}
"""

# An engine belongs to the thread that made it. One thread also bounds what diagrams cost.
WORKER = ThreadPoolExecutor(max_workers=1, thread_name_prefix="diagrams")

FAILURES = (quickjs.JSException, MemoryError, ValueError)
# Until when a diagram that hit a limit is not tried again. A busy server may be the reason.
interrupted: dict[str, float] = {}


@dataclass(frozen=True)
class Drawing:
    """An SVG, or the reason why there is none."""

    svg: SafeString = SafeString("")
    error: str = ""


@lru_cache(maxsize=1)
def engine() -> quickjs.Context:
    context = quickjs.Context()
    context.set_memory_limit(MAX_MEMORY)
    context.eval(PELE.read_text())
    context.eval(DRAW)
    context.set_time_limit(MAX_SECONDS)
    return context


def is_harmless(value: str) -> bool:
    return not FOREIGN_URL.search(value)


def safe(source: str) -> SafeString:
    """The SVG with known elements and attributes alone, and without styles.

    Raises ValueError for an unknown element, without which the drawing would be wrong.
    """

    try:
        root = ElementTree.fromstring(source)
    except ElementTree.ParseError as error:
        raise ValueError("The drawing is no XML.") from error

    for element in root.iter():
        name = str(element.tag).removeprefix(f"{{{SVG}}}")
        if name not in ELEMENTS:
            raise ValueError(f"Unexpected element {name!r} in a drawing.")

        found = dict(element.attrib)
        # The styles of the root are the same for every drawing, and in diagrams.css.
        styles = "" if element is root else found.pop("style", "")
        classes = [each for each in found.pop("class", "").split() if each.startswith("pele")]
        # The last one of a name wins, such as the radius of the author after Pele's own.
        declared = {
            key.strip(): value.replace("!important", "").strip()
            for key, _colon, value in (each.partition(":") for each in styles.split(";"))
        }
        if declared.get("rx") == "var(--_r)":
            # An attribute cannot hold the variable for the radius.
            classes.append("pele-round")
            del declared["rx"]
        found |= {key: value for key, value in declared.items() if key in STYLES}

        element.attrib.clear()
        for key, value in found.items():
            if key in ATTRIBUTES and is_harmless(value):
                element.set(key, value)
        if classes:
            element.set("class", " ".join(classes))
    # ElementTree escapes every text and attribute.
    return mark_safe(ElementTree.tostring(root, encoding="unicode"))


def run(code: str, options: str) -> Drawing:
    """Draw in the thread of the engine. Raises FAILURES if a limit stops it."""

    try:
        answer = json.loads(engine().eval(f"draw({json.dumps(code)}, {json.dumps(options)})"))
    except FAILURES:
        # The limit may have stopped the engine at any place, so the next drawing gets a new one.
        engine.cache_clear()
        raise

    if "error" in answer:
        return Drawing(error=answer["error"])
    return Drawing(svg=safe(answer["svg"]))


# Every view of a page renders it again. A chart with the current day in it changes daily.
@lru_cache(maxsize=128)
def drawn(code: str, day: date) -> Drawing:
    options = {
        # Two drawings on a page must not share the names of their gradients.
        "idPrefix": f"d{sha256(code.encode()).hexdigest()[:8]}-",
        "now": f"{day.isoformat()}T12:00:00",
        "outputLimit": MAX_SVG,
        "links": False,
        "images": False,
    }
    return WORKER.submit(run, code, json.dumps(options)).result()


def draw(code: str) -> Drawing:
    if len(code) > MAX_CODE:
        return Drawing(error=_("This diagram is too long."))

    now = time.monotonic()
    if interrupted.get(code, now) <= now:
        try:
            return drawn(code, timezone.localdate())
        except FAILURES:
            for each in [each for each, end in list(interrupted.items()) if end <= now]:
                interrupted.pop(each, None)
            interrupted[code] = now + RETRY_SECONDS
    return Drawing(error=_("This diagram cannot be drawn."))


def explain(error: str, blank_lines: int = 0) -> str:
    """The message of Pele in words for people who write a text.

    `blank_lines` were cut off at the start, but the editor shows them.
    """

    if match := WRONG_LINE.search(error):
        number = int(match[1]) + blank_lines
        return _("Line %(number)s is incomplete or wrong.") % {"number": number}
    if error.startswith("No diagram type"):
        return _("Begin with the kind of the diagram, such as flowchart, pie or gantt.")
    return error


class Diagrams:
    """Draws the diagrams of one post or page, within a limit for all of them."""

    def __init__(self) -> None:
        self.characters = MAX_SVG
        self.seconds = MAX_SECONDS

    def draw(self, code: str) -> SafeString:
        """The SVG, or "" if the text has a mistake or the page has enough of them."""

        if self.characters <= 0 or self.seconds < 0:
            return SafeString("")

        start = time.monotonic()
        drawing = draw(code)
        self.seconds -= time.monotonic() - start
        self.characters -= len(drawing.svg)
        return drawing.svg
