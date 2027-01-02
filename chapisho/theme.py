# SPDX-License-Identifier: AGPL-3.0-or-later
"""Themes: folders with Liquid templates, translations and assets that show a blog.

A theme may come from anybody. Its templates see the data of a page and nothing else.
Every page has a budget of steps, so no template keeps the server busy or fills its memory.
"""

import html
import json
import logging
import re
from collections.abc import Callable, Collection, Mapping
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, cast
from urllib.parse import quote

from babel import Locale, UnknownLocaleError
from django.conf import settings
from django.core.exceptions import SuspiciousFileOperation
from django.templatetags.static import static
from django.utils import timezone
from django.utils._os import safe_join
from django.utils.formats import date_format, get_format
from django.utils.translation import get_language
from liquid import (
    AbstractTag,
    Environment,
    FileSystemLoader,
    FilterContext,
    RenderContext,
    ResourceLimits,
    StringBuffer,
    Template,
    Token,
)
from liquid.drops import Range
from liquid.exceptions import LiquidError, LiquidFilterError, ResourceLimitError
from liquid.tags import AssignTag, ForTag
from liquid.tokens import TOKEN_EOI
from markupsafe import Markup

from chapisho import content

THEMES = settings.BASE_DIR / "chapisho/themes"
# It also takes over for a theme that fails.
DEFAULT = "default"
FALLBACK = "en"
# As <input type="color"> sends it.
COLOR = re.compile(r"#[0-9a-f]{6}")
TONES = ("light", "dark")
# It lists the settings of a theme, which may have none.
DECLARATION = "theme.json"
TAG = re.compile(r"<[^<>]*>")
# The code in a block for HTML, which is no text. Without an end, it takes the whole rest, so that
# many of them need no quadratic time.
CODE = re.compile(r"<(style|script)\b[^<>]*>(?:[^<]++|<(?!/\1))*+", re.IGNORECASE)
# What a browser runs. Only superadmins may upload it, which theme_uploads.py checks.
SCRIPTS = (".js", ".mjs")
# A timeline holds the whole text of each post.
MAX_POSTS_PER_PAGE = 50

logger = logging.getLogger(__name__)

# Characters of one template.
MAX_SOURCE = 100_000
# Characters or items that a filter may return, unless it received more.
MAX_RESULT = 100_000
# The largest number of a calculation.
MAX_NUMBER = 10**15
# Characters of a page.
MAX_OUTPUT = 20_000_000
# A step stands for 100 characters of a template that run, 1000 that a filter reads or writes,
# or 10,000 that are compared or shown.
MAX_STEPS = 20_000

# The others are deprecated, or a blog has no use for them.
TAGS = {
    "#", "assign", "break", "capture", "case", "comment", "continue", "cycle", "echo", "for", "if",
    "liquid", "raw", "render", "unless",
}  # fmt: skip

# `concat` could double a list again and again, and `uniq` takes quadratic time.
# `safe` would turn text into HTML.
FILTERS = {
    "append", "at_least", "at_most", "capitalize", "ceil", "default", "divided_by", "downcase",
    "escape", "first", "floor", "join", "last", "map", "minus", "modulo", "newline_to_br", "plus",
    "prepend", "remove", "replace", "reverse", "round", "size", "slice", "sort", "split", "strip",
    "times", "truncate", "truncatewords", "upcase", "url_encode", "where",
}  # fmt: skip

# The studio's addresses and Site.theme hold the name.
NAME = re.compile(r"[-a-zA-Z0-9_]{1,50}")

# Each theme that was read, with the state of its files.
loaded: dict[Path, tuple[list[tuple[Path, int, int]], Theme]] = {}

steps: ContextVar[list[int]] = ContextVar("steps")


def spend(number: int) -> None:
    """Take steps from the budget of the page that is being rendered."""

    left = steps.get()
    left[0] -= number
    if left[0] < 0:
        raise ResourceLimitError("The page takes too many steps.")


class Step(AbstractTag):
    """Runs in front of a template or the body of a loop and pays for it by its length."""

    blank = True
    tag = ""

    def __init__(self, token: Token, length: int):
        self.token = token
        self.price = 1 + length // 100

    @classmethod
    def parse(cls, token, parser):
        raise NotImplementedError

    def render(self, context: RenderContext, buffer: StringBuffer) -> None:
        spend(self.price)

    async def render_async(self, context: RenderContext, buffer: StringBuffer) -> None:
        self.render(context, buffer)


class PaidForTag(ForTag):
    """`for`, which pays for every repetition."""

    @staticmethod
    def parse(token, parser):
        node = cast(ForTag, ForTag.parse(token, parser))
        _kind, _start, end = parser.tokens[parser.pos - 1]
        node.block = [Step(token, end - token[1]), *node.block]
        return node


class PaidAssignTag(AssignTag):
    """`assign`, which pays for every item of a list, since Liquid counts them each time."""

    @staticmethod
    def parse(token, parser):
        node = cast(AssignTag, AssignTag.parse(token, parser))
        return PaidAssignTag(node.token, node.name, node.expression)

    def render(self, context: RenderContext, buffer: StringBuffer) -> None:
        value = self.expression.evaluate(context)
        # An item costs as much as in price().
        spend(1 + nested_items(value) // 20)
        context.assign(self.name.value, value)

    async def render_async(self, context: RenderContext, buffer: StringBuffer) -> None:
        self.render(context, buffer)


class ThemeLoader(FileSystemLoader):
    """Reads each template once. The cache of Liquid's own loader would keep data of a page."""

    def __init__(self, folder: Path):
        super().__init__(folder, ext=".liquid")
        self.parsed: dict[Path, Template] = {}

    def load(self, env, name, globals=None, context=None, **_kwargs) -> Template:  # noqa: A002
        path = self.resolve_path(name)
        if path not in self.parsed:
            source = path.read_text("utf-8")
            if len(source) > MAX_SOURCE:
                raise ResourceLimitError(f"The template {name} is too long.")
            template = env.parse(source, name=name)
            template.nodes.insert(0, Step((TOKEN_EOI, 0, 0), len(source)))
            self.parsed[path] = template
        return self.parsed[path]


def size(value: object) -> int:
    if isinstance(value, int | float):
        # The length of a number does not matter, only its value.
        return 1 if abs(value) <= MAX_NUMBER else MAX_OUTPUT + 1
    return len(value) if hasattr(value, "__len__") else 1  # ty: ignore[invalid-argument-type]


def price(value: object, text_length: int = 1000) -> int:
    """The steps for reading `value`. An item of a list costs as much as many characters."""

    if isinstance(value, str):
        return 1 + len(value) // text_length
    return 1 + len(value) // 20 if isinstance(value, Collection | Range) else 1


def nested_items(value: object) -> int:
    """How many items `value` holds, with those of the lists and mappings in it."""

    found, left = 0, [value]
    while left:
        each = left.pop()
        if isinstance(each, Mapping | list | tuple):
            found += len(each)
            left.extend(each.values() if isinstance(each, Mapping) else each)

    return found


def check_size(expected: int, limit: int = MAX_RESULT) -> None:
    if expected > limit:
        raise ResourceLimitError("The result of a filter is too large.")


def predicted_size(name: str, value: object, args: tuple) -> int:
    """The size of the result, for the filters that multiply two sizes."""

    texts = [str(arg) for arg in args]
    if name == "replace" and len(texts) == 2:
        text = str(value)
        return len(text) + text.count(texts[0]) * len(texts[1])
    if name == "join" and texts:
        return size(value) * len(texts[0])
    return 0


def paid(name: str, function: Callable[..., object]) -> Callable[..., object]:
    """The filter `function`, which pays for what it reads and writes, and returns nothing huge."""

    def run(context: FilterContext, value: object, *args, **kwargs) -> object:
        spend(sum(price(each) for each in (value, *args, *kwargs.values())))

        limit = max(MAX_RESULT, size(value))
        check_size(predicted_size(name, value, args), limit)
        try:
            result = function(context, value, *args, **kwargs)
        except LiquidError:
            raise
        except Exception as error:
            # With its place, which may be in the layout or in a part of the page.
            template = context.context.template
            raise LiquidFilterError(
                str(error), token=context.span, source=template.source, name=template.name
            ) from error
        check_size(size(result), limit)

        spend(price(result))
        return result

    return run


class PaidEnvironment(Environment):
    """Comparisons and output pay for the length of their values, which the template hides."""

    def eq(self, left, right, context, span) -> bool:
        spend(price(left, 10_000))
        return super().eq(left, right, context, span)

    def lt(self, left, right, context, span) -> bool:
        spend(price(left, 10_000))
        return super().lt(left, right, context, span)

    def le(self, left, right, context, span) -> bool:
        spend(price(left, 10_000))
        return super().le(left, right, context, span)

    def contains(self, left, right, context, span) -> bool:
        spend(price(left, 10_000))
        return super().contains(left, right, context, span)

    def to_array(self, obj, context, span) -> list[object]:
        spend(price(obj, 10_000))
        return super().to_array(obj, context, span)

    def serialize(self, obj, context, span) -> str:
        spend(price(obj, 10_000))
        result = super().serialize(obj, context, span)
        spend(price(result, 10_000))
        return result


def strip_html(_context: FilterContext, value: object) -> str:
    """The text without tags. Liquid's own filter takes quadratic time for many brackets.

    That of HTML comes without its entities too, since the output escapes the result.
    """

    if not isinstance(value, Markup):
        return TAG.sub("", str(value))

    # Otherwise the last word of a paragraph and the first one of the next would be one.
    text = content.BLOCK_END.sub(" ", CODE.sub("", str(value)))
    return html.unescape(TAG.sub("", text)).strip()


def plural_form(language: str, count: int) -> str:
    try:
        return Locale.parse(language, sep="-").plural_form(count)
    except ValueError, UnknownLocaleError:
        return "one" if count == 1 else "other"


def date(_context: FilterContext, value: object, form: str = "long") -> str:
    """A date in the language and the time zone of the site: long, short, day or iso.

    "day" leaves out the year.
    """

    if not isinstance(value, datetime):
        return ""

    value = timezone.localtime(value)
    if form == "iso":
        return value.isoformat(timespec="seconds")
    if form == "day":
        # Django knows the order for each language, but no format with a short month.
        return date_format(value, get_format("MONTH_DAY_FORMAT").replace("F", "N"))
    return date_format(value, "SHORT_DATE_FORMAT" if form == "short" else "DATE_FORMAT")


@dataclass(frozen=True)
class Setting:
    """Something about the looks of a theme that a site may change in the studio.

    The locales of the theme hold its label as `setting_<key>`, the names of its choices as
    `setting_<key>_<choice>`, and perhaps a sentence about it as `setting_<key>_hint`.
    """

    key: str
    type: str
    # An image has none. A template can show one of the theme's own instead.
    default: str | bool | None
    choices: tuple[str, ...] = ()

    def __post_init__(self):
        if not NAME.fullmatch(self.key) or not all(map(NAME.fullmatch, self.choices)):
            raise ValueError(f"The setting {self.key} has an unusable name.")
        if self.type not in ("choice", "color", "image", "switch") or not self.fits(self.default):
            raise ValueError(f"The setting {self.key} has an unknown type or an unusable default.")

    @property
    def label_key(self) -> str:
        return f"setting_{self.key}"

    @property
    def text_keys(self) -> list[str]:
        return [self.label_key, *(self.choice_key(choice) for choice in self.choices)]

    def choice_key(self, choice: str) -> str:
        return f"{self.label_key}_{choice}"

    def fits(self, value: object) -> bool:
        if self.type == "switch":
            return isinstance(value, bool)
        if self.type == "color":
            return isinstance(value, str) and COLOR.fullmatch(value) is not None
        if self.type == "image":
            # The number of an Image.
            return value is None or type(value) is int
        return value in self.choices


def color_variables(key: str, color: str) -> str:
    """A color as CSS variables, with a tone for a light background and one for a dark one.

    The browser computes both. Their lightness gives them a contrast of 4.5 on white and on the
    dark gray of the default theme, whatever the color is.
    """

    return (
        f"--setting-{key}: {color}; "
        f"--setting-{key}-light: oklch(from {color} min(l, 0.5) c h); "
        f"--setting-{key}-dark: oklch(from {color} max(l, 0.74) c h);"
    )


def read_posts_per_page(path: Path) -> int | None:
    """The number in theme.json, or None without one. Raises an error for a faulty one."""

    found = json.loads(path.read_text("utf-8")).get("posts_per_page") if path.exists() else None
    if found is not None and (type(found) is not int or not 1 <= found <= MAX_POSTS_PER_PAGE):
        raise ValueError(f'"posts_per_page" is a number from 1 to {MAX_POSTS_PER_PAGE}.')
    return found


def read_settings(path: Path) -> tuple[Setting, ...]:
    """What theme.json declares. Raises an error of any kind for a faulty file."""

    if not path.exists():
        return ()

    # An uploaded theme names itself there, and may have no settings.
    found = json.loads(path.read_text("utf-8")).get("settings", [])
    if not isinstance(found, list):
        raise TypeError("The settings of a theme are a list.")
    settings_ = []
    for each in found:
        choices = each.get("choices", [])
        if not isinstance(choices, list):
            raise TypeError("The choices of a setting are a list.")
        default = each.get("default") if each["type"] == "image" else each["default"]
        settings_.append(Setting(each["key"], each["type"], default, tuple(choices)))
    # With those that color_variables() adds.
    names = [each.key for each in settings_]
    names += [f"{each.key}-{tone}" for each in settings_ for tone in TONES if each.type == "color"]
    if len(set(names)) != len(names):
        raise ValueError("Two settings have the same key.")
    return tuple(settings_)


def scripts_of(folder: Path) -> list[Path]:
    """The JavaScript of the theme in `folder`. The name of a folder may look like a script too."""

    files = (path for path in (folder / "assets").rglob("*") if path.is_file())
    return [path for path in files if path.suffix.lower() in SCRIPTS]


class Theme:
    def __init__(self, folder: Path, address: str = ""):
        self.folder = folder
        # Where the assets are. Those of Chapisho are static files.
        self.address = address
        self.has_scripts = bool(scripts_of(folder))
        self.settings = read_settings(folder / DECLARATION)
        self.posts_per_page = read_posts_per_page(folder / DECLARATION)
        self.texts: dict[str, dict[str, str | dict[str, str]]] = {
            path.stem: json.loads(path.read_text("utf-8"))
            for path in (folder / "locales").glob("*.json")
        }

        self.environment = PaidEnvironment(
            autoescape=True,
            loader=ThemeLoader(folder / "templates"),
            resource_limits=ResourceLimits(
                max_render_size=MAX_OUTPUT, max_assign_score_cumulative=MAX_OUTPUT
            ),
        )
        tags = self.environment.tags
        filters = {name: self.environment.filters[name] for name in FILTERS} | {
            "asset_url": self.asset_url,
            "date": date,
            "strip_html": strip_html,
            "t": self.translate,
        }
        paid_tags = {"assign": PaidAssignTag, "for": PaidForTag}
        self.environment.tags = {name: tags[name] for name in TAGS} | paid_tags
        self.environment.filters = {name: paid(name, filters[name]) for name in filters}

    def values(self, stored: object) -> dict[str, Any]:
        """The value of each setting: the stored one if it still fits, or else the default.

        That of an image is its number. theme_data.py replaces it before a template sees it.
        """

        stored = stored if isinstance(stored, dict) else {}
        return {
            each.key: stored[each.key]
            if each.key in stored and each.fits(stored[each.key])
            else each.default
            for each in self.settings
        }

    def images(self, stored: object) -> dict[str, int]:
        """The numbers of the chosen images, by the keys of their settings."""

        values = self.values(stored)
        keys = [each.key for each in self.settings if each.type == "image"]
        return {key: values[key] for key in keys if values[key] is not None}

    def style(self, stored: object) -> str:
        """The CSS for the colors that a site changed. The theme has its own for the others."""

        values = self.values(stored)
        colors = [
            color_variables(each.key, str(values[each.key]))
            for each in self.settings
            if each.type == "color" and values[each.key] != each.default
        ]
        return f":root {{ {' '.join(colors)} }}" if colors else ""

    def hint(self, setting: Setting) -> str:
        return self.text_or(f"{setting.label_key}_hint", "")

    def asset_url(self, _context: FilterContext, file: object) -> str:
        if not self.address:
            return static(f"themes/{self.folder.name}/{file}")
        try:
            is_there = Path(safe_join(self.folder / "assets", str(file))).is_file()
        except SuspiciousFileOperation:
            # The same answer as for a missing file, or a theme could look for others.
            is_there = False
        if not is_there:
            raise LookupError(f"The file assets/{file} is missing.")
        return f"{self.address}{quote(str(file))}"

    def translate(self, _context: FilterContext, key: object, **values: Any) -> str:
        return self.text(key, **values)

    def text(self, key: object, **values: Any) -> str:
        """The text `key` in the active language, or else in English."""

        language = get_language() or FALLBACK
        for each in (language, language.partition("-")[0], FALLBACK):
            if text := self.texts.get(each, {}).get(str(key)):
                break
        else:
            return str(key)

        if isinstance(text, dict):
            form = plural_form(each, int(values.get("count", 0)))
            text = text.get(form) or text.get("other", str(key))
        for name, value in values.items():
            mark, value = f"{{{name}}}", str(value)
            check_size(len(text) + text.count(mark) * len(value))
            text = text.replace(mark, value)
        return text

    def text_or(self, key: str, default: str) -> str:
        text = self.text(key)
        return default if text == key else text

    def has_template(self, name: str) -> bool:
        return (self.folder / "templates" / f"{name}.liquid").is_file()

    def render(self, template: str, data: Mapping[str, Any]) -> str:
        """The page `template` inside the layout, which gets its name too.

        Raises LiquidError for a faulty theme.
        """

        data = {**data, "template": template}
        token = steps.set([MAX_STEPS])
        try:
            # Themes from before the search have no template for it.
            is_missing = template == "search" and not self.has_template(template)
            source = load(DEFAULT) if is_missing else self
            page = source.environment.get_template(template).render(data)
            layout = self.environment.get_template("layout")
            return layout.render({**data, "content_for_layout": Markup(page)})
        finally:
            steps.reset(token)


def names() -> list[str]:
    """The installed themes, the default one first."""

    found = [
        folder.name
        for folder in THEMES.iterdir()
        if NAME.fullmatch(folder.name) and (folder / "templates").is_dir()
    ]
    return sorted(found, key=lambda name: (name != DEFAULT, name))


def load(name: str) -> Theme:
    if name not in names():
        raise LookupError(f"The theme {name} is not installed.")
    return read(THEMES / name)


def read(folder: Path, address: str = "") -> Theme:
    # A repaired theme works without a restart, in every process.
    files = sorted(path for part in ("templates", "locales") for path in (folder / part).rglob("*"))
    files += (folder / DECLARATION,) if (folder / DECLARATION).exists() else ()
    version = [(path, path.stat().st_mtime_ns, path.stat().st_size) for path in files]
    if folder not in loaded or loaded[folder][0] != version:
        loaded[folder] = version, Theme(folder, address)
    return loaded[folder][1]


def describe(name: str, load: Callable[[str], Theme] = load) -> dict[str, str]:
    """What the studio shows about a theme, in the active language."""

    try:
        found = load(name)
        # A theme for one language may hold its words in the templates, and so no texts.
        title = found.text_or("theme_name", name)
        description = found.text_or("theme_description", "")
    except Exception:
        # The files of a theme may come from anybody. The choice of another one still works.
        logger.exception("The theme %s cannot be read.", name)
        title, description = name, ""
    return {"name": name, "title": title, "description": description}
