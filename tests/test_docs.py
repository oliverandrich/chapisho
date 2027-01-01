# SPDX-License-Identifier: AGPL-3.0-or-later
"""The settings of the product site in zensical.toml."""

import tomllib
from pathlib import Path
from typing import Any

from django.conf import settings
from django.test import SimpleTestCase


def page(entry: str | dict[str, str]) -> str:
    """The file of an entry, which is its path, or its path with a description."""

    return entry if isinstance(entry, str) else next(iter(entry))


class AgentsTest(SimpleTestCase):
    def test_the_list_for_agents_has_the_pages_of_the_navigation(self):
        text = (Path(settings.BASE_DIR) / "zensical.toml").read_text()
        project: dict[str, Any] = tomllib.loads(text)["project"]

        # The single pages at the end, such as the changelog, are not for agents.
        navigation = {
            title: [each if isinstance(each, str) else next(iter(each.values())) for each in pages]
            for section in project["nav"]
            for title, pages in section.items()
            if isinstance(pages, list)
        }
        sections = project["plugins"]["llmstxt"]["sections"]
        listed = {title: [page(each) for each in pages] for title, pages in sections.items()}
        self.assertEqual(listed, navigation)
        self.assertEqual(list(listed), list(navigation))
