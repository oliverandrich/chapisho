# SPDX-License-Identifier: AGPL-3.0-or-later
"""docs/themes names everything that a theme can use.

tests/test_theme_uploads.py compares sample_pages() with real pages, so it stands for them here.
"""

import re
from collections import defaultdict
from typing import Any

from django.conf import settings
from django.test import TestCase
from model_bakery import baker

from chapisho import theme, theme_uploads
from chapisho.models import Site

DOCS = settings.BASE_DIR / "docs/themes"
HEADING = re.compile(r"^##+ (.+)\n", re.MULTILINE)
NAME = re.compile(r"`([\w#-]+)`")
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
    "mentions": "mentions",
}
EVERYWHERE = "On every page"


def sections(name: str) -> dict[str, str]:
    """The texts of a page of the documentation, by their headings."""

    _start, *parts = HEADING.split((DOCS / name).read_text("utf-8"))
    return dict(zip(parts[::2], parts[1::2], strict=True))


def first_column(text: str) -> set[str]:
    """The names that the tables of a text explain."""

    rows = re.findall(r"^\| (`.+?) \|", text, re.MULTILINE)
    return {name for row in rows for name in NAME.findall(row)}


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
            for key, value in data.items():
                is_everywhere = key in {"site", "content_for_head", "notice"}
                found[EVERYWHERE if is_everywhere else template].add(key)
                # A timeline holds whole entries, and an archive only a few of their values.
                holds_entries = template == "timeline" and key == "posts"
                section = "entry" if holds_entries else SECTIONS.get(key, template)
                self.collect(value, section, found)
        # render() and blog.py add these.
        found[EVERYWHERE] |= {"content_for_layout", "settings", "template"}

        texts = sections("data.md")
        for section, names in found.items():
            with self.subTest(section=section):
                self.assertEqual(names - set(NAME.findall(texts[section])), set())
                self.assertEqual(first_column(texts[section]) - names, set())

    def test_the_templates_are_explained(self):
        texts = sections("templates.md")

        pages = {*theme_uploads.PAGES, "search"} - {"layout"}
        self.assertEqual(first_column(texts["Pages"]), pages)

    def test_the_tags_are_explained(self):
        available, missing = sections("templates.md")["Tags"].strip().split("\n\n")

        self.assertEqual(set(NAME.findall(available)), theme.TAGS)
        self.assertEqual(set(NAME.findall(missing)) & theme.TAGS, set())

    def test_the_filters_are_explained(self):
        own, liquid = sections("templates.md")["Filters"].split("These filters of Liquid")

        self.assertEqual(set(NAME.findall(liquid.partition("\n\nValues")[0])), theme.FILTERS)
        filters = theme.load("plain").environment.filters
        self.assertEqual(filters.keys() - theme.FILTERS - first_column(own), set())
