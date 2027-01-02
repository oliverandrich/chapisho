# SPDX-License-Identifier: AGPL-3.0-or-later
"""docs/themes names everything that a theme can use, and its examples work.

tests/test_theme_uploads.py compares sample_pages() with real pages, so it stands for them here.
"""

import json
import re
import shutil
from collections import defaultdict
from datetime import UTC, datetime
from html import unescape
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, NamedTuple

from django.conf import settings
from django.test import SimpleTestCase, TestCase
from django.utils import timezone, translation
from model_bakery import baker

from chapisho import theme, theme_uploads
from chapisho.models import Site, UploadedTheme
from tests.test_theme_uploads import UploadCase

DOCS = settings.BASE_DIR / "docs/themes"
HEADING = re.compile(r"^##+ (.+)\n", re.MULTILINE)
NAME = re.compile(r"`([\w#-]+)`")
# A block of code, perhaps with the path of its file.
BLOCK = re.compile(r'^```(\w+)(?: title="([^"]+)")?\n(.*?)^```$', re.MULTILINE | re.DOTALL)
TEXT = re.compile(r"'(\w+)' \| t\b")
# A row with a filter, an example and what it shows.
ROW = re.compile(r"^\| `(\w+)` \| `(\{\{.+?\}\})` \| `(.+?)` \|$", re.MULTILINE)
# The section of data.md about a value that several pages get.
SECTIONS = {
    "site": "site",
    "entry": "entry",
    "image": "image",
    "images": "image",
    "cover": "image",
    "author": "person",
    # The links of a person are the same as those of the site.
    "links": "site",
    "tag": "tag",
    "tags": "tag",
    "reference": "reference",
    "mentions": "mentions",
}
EVERYWHERE = "On every page"
# The colours of Django fit Liquid better than those that Pygments has for it.
TEMPLATE = "htmldjango"
PAGES = {*theme_uploads.PAGES, "search"} - {"layout"}


class Example(NamedTuple):
    page: str
    language: str
    # Empty for a piece that is no whole file.
    path: str
    source: str


def sections(name: str) -> dict[str, str]:
    """The texts of a page of the documentation, by their headings."""

    _start, *parts = HEADING.split((DOCS / name).read_text("utf-8"))
    return dict(zip(parts[::2], parts[1::2], strict=True))


def first_column(text: str) -> set[str]:
    """The names that the tables of a text explain."""

    rows = re.findall(r"^\| (\[?`.+?) \|", text, re.MULTILINE)
    return {name for row in rows for name in NAME.findall(row)}


def examples() -> list[Example]:
    return [
        Example(path.name, *found)
        for path in sorted(DOCS.glob("*.md"))
        for found in BLOCK.findall(path.read_text("utf-8"))
    ]


def first_theme() -> dict[str, str]:
    """The files of the theme that the guide builds."""

    return {
        each.path: each.source for each in examples() if each.page == "first-theme.md" and each.path
    }


class Recorded(dict):
    """Plain values that note which unknown names a template reads. Liquid shows nothing there."""

    unknown: set[str]

    def __init__(self, values: dict, unknown: set[str]):
        super().__init__({key: recorded(each, unknown) for key, each in values.items()})
        self.unknown = unknown

    def __contains__(self, key):
        is_known = super().__contains__(key)
        if not is_known:
            self.unknown.add(str(key))
        return is_known

    def get(self, key, default=None):
        return self[key] if key in self else default


def recorded(value: Any, unknown: set[str]) -> Any:
    # The values of `settings` may have any name.
    if isinstance(value, dict) and not isinstance(value, defaultdict):
        return Recorded(value, unknown)
    return [recorded(each, unknown) for each in value] if isinstance(value, list) else value


def watched(data: dict[str, Any], unknown: set[str]) -> dict[str, Any]:
    """The data of a page. Not every page has the same names at the top, so these are not noted."""

    return {key: recorded(each, unknown) for key, each in data.items()}


class ThemeDocsTest(TestCase):
    def collect(self, value: Any, section: str, found: dict[str, set[str]]) -> None:
        """Note the names in `value`, each by the section that has to explain it."""

        if isinstance(value, dict):
            found[section] |= value.keys()
            for key, each in value.items():
                self.collect(each, SECTIONS.get(key, section), found)
        elif isinstance(value, list):
            for each in value:
                self.collect(each, section, found)

    def test_the_data_of_each_page_is_explained(self):
        found: dict[str, set[str]] = defaultdict(set)
        for template, data in theme_uploads.sample_pages(baker.make(Site)):
            page = f"{template} page"
            for key, value in data.items():
                is_everywhere = key in {"site", "content_for_head", "notice"}
                found[EVERYWHERE if is_everywhere else page].add(key)
                # A timeline holds whole entries, and an archive only a few of their values.
                holds_entries = template == "timeline" and key == "posts"
                section = "entry" if holds_entries else SECTIONS.get(key, page)
                self.collect(value, section, found)
        # render() and blog.py add these.
        found[EVERYWHERE] |= {"content_for_layout", "settings", "template"}

        texts = sections("data.md")
        texts |= {f"{name} page": text for name, text in sections("templates.md").items()}
        for section, names in found.items():
            with self.subTest(section=section):
                self.assertEqual(names - set(NAME.findall(texts[section])), set())
                self.assertEqual(first_column(texts[section]) - names, set())

    def test_the_templates_are_explained(self):
        texts = sections("templates.md")

        self.assertEqual(first_column(texts["Pages"]), PAGES)
        self.assertLessEqual({*PAGES, "layout"}, texts.keys())

    def test_the_parts_are_explained(self):
        found = {
            path.stem
            for name in theme.names()
            for path in (theme.THEMES / name / "templates").glob("*.liquid")
        }

        explained = first_column(sections("templates.md")["Parts of the themes"])
        self.assertEqual(explained, found - PAGES - {"layout"})

    def test_the_tags_are_explained(self):
        available, missing = sections("liquid.md")["Tags"].strip().split("\n\n")

        self.assertEqual(first_column(available), theme.TAGS)
        self.assertEqual(set(NAME.findall(missing)) & theme.TAGS, set())

    def test_the_filters_are_explained(self):
        texts = sections("liquid.md")

        explained = first_column(texts["Filters of Liquid"]) | first_column(
            texts["Filters of Chapisho"]
        )
        self.assertEqual(explained, theme.load("plain").environment.filters.keys())

    def test_the_results_of_the_filters_are_right(self):
        posts = [
            {"title": "Low tide", "kind": "article"},
            {"title": "Harbour", "kind": "photo"},
        ]
        data = {"entry": {"date": datetime(2026, 5, 17, 9, 30, tzinfo=UTC)}, "posts": posts}
        rows = ROW.findall((DOCS / "liquid.md").read_text("utf-8"))

        # A cell of a table cannot hold the line break of this one.
        self.assertEqual(theme.FILTERS - {name for name, *_ in rows}, {"newline_to_br"})
        with translation.override("en"), timezone.override("Europe/Berlin"):
            for _name, source, result in rows:
                with self.subTest(source):
                    self.assertEqual(self.shown(theme.load("plain"), source, data), result)

    def shown(self, found: theme.Theme, source: str, data: dict[str, Any]) -> str:
        """What a piece of a template shows, as a reader sees it."""

        token = theme.steps.set([theme.MAX_STEPS])
        try:
            return unescape(found.environment.parse(source).render(data))
        finally:
            theme.steps.reset(token)

    def adapted(self, page: str, *changed: Example) -> theme.Theme:
        """Plain with the parts of a page of the documentation, and with `changed`."""

        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        folder = Path(directory.name) / "plain"
        shutil.copytree(theme.THEMES / "plain", folder)
        parts = [
            each
            for each in examples()
            if each.page == page
            and each.path.startswith("templates/")
            and Path(each.path).stem not in {*PAGES, "layout"}
        ]
        for each in (*parts, *changed):
            (folder / each.path).write_text(each.source, "utf-8")
        return theme.Theme(folder)

    def test_the_pieces_work(self):
        """Each one reads only values that exist on some page."""

        pages = [data for _, data in theme_uploads.sample_pages(baker.make(Site))]
        posts = next(data["posts"] for data in pages if data.get("posts"))
        # The pieces call a single one of `posts` by this name.
        known = {"settings": defaultdict(str), "template": "entry", "post": posts[0]}
        names = {"forloop"}.union(known, *pages)
        for example in examples():
            if example.language != TEMPLATE or example.path:
                continue
            with self.subTest(example.page, source=example.source):
                found = self.adapted(example.page)
                used = found.environment.parse(example.source).global_variables(
                    include_partials=False
                )
                self.assertEqual(set(used) - names, set())

                unknown: set[str] = set()
                for data in pages:
                    self.shown(found, example.source, watched(data | known, unknown))
                self.assertEqual(unknown, set())

    def test_the_templates_work(self):
        """Each one takes the place of that in Plain."""

        pages = list(theme_uploads.sample_pages(baker.make(Site)))
        for example in examples():
            if not example.path.startswith("templates/"):
                continue
            with self.subTest(example.page, path=example.path):
                found = self.adapted(example.page, example)
                unknown: set[str] = set()
                for template, data in pages:
                    found.render(template, watched(data | {"settings": {}}, unknown))
                self.assertEqual(unknown, set())


class TextsTest(SimpleTestCase):
    def test_the_examples_use_texts_that_exist(self):
        """Those of Plain, or of the documentation."""

        known = {*json.loads((theme.THEMES / "plain/locales/en.json").read_text("utf-8"))}
        for example in examples():
            if example.language == "json":
                known |= json.loads(example.source).keys()

        used = {
            key
            for example in examples()
            if example.language == TEMPLATE
            for key in TEXT.findall(example.source)
        }
        self.assertEqual(used - known, set())


class VariablesTest(SimpleTestCase):
    def test_the_variables_of_the_styles_are_explained(self):
        text = (DOCS / "styles.md").read_text("utf-8")
        for name, prefix in (
            ("lightbox", "lightbox"),
            ("copy_code", "copy-code"),
            ("diagrams", "pele"),
        ):
            variable = re.compile(rf"--{prefix}-[\w-]+")
            css = (settings.BASE_DIR / f"assets/css/{name}.css").read_text("utf-8")
            with self.subTest(name):
                self.assertEqual(set(variable.findall(css)) - set(NAME.findall(text)), set())


class FirstThemeTest(UploadCase):
    """The theme of the guide, from its first to its last file."""

    def test_the_theme_of_the_guide_works(self):
        self.upload(first_theme())
        self.assertEqual(UploadedTheme.objects.get().name, "my-theme")

        self.choose("my-theme")
        post = self.published(draft__title="Low tide")
        for path in ("/", f"/{post.address}/", "/archive/", "/search/?q=tide"):
            with self.subTest(path):
                self.assertContains(self.get(path), "Low tide")
        self.site.refresh_from_db()
        self.assertEqual(self.site.theme_error, "")
