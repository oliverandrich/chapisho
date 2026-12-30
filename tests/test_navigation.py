# SPDX-License-Identifier: AGPL-3.0-or-later
"""The groups of pages in the sidebar of the studio."""

import re

from chapisho.models import Membership
from tests.test_writing import WritingCase

Role = Membership.Role


class NavigationTest(WritingCase):
    def groups(self) -> list[tuple[str, list[str]]]:
        page = self.client.get("/studio/sites/ada/").content.decode()
        found = page[page.index("<nav") : page.index("</nav>")]
        groups = re.findall(r"<section.*?</section>", found, re.DOTALL)
        titles = [re.findall(r"<h2[^>]*>([^<]+)</h2>", group) for group in groups]
        links = [re.findall(r"</svg>\s*([^<]+?)\s*<", group) for group in groups]
        return [("".join(title), names) for title, names in zip(titles, links, strict=True)]

    def test_the_groups_of_an_admin(self):
        self.sign_in(Role.ADMIN)
        expected = [
            ("", ["Overview"]),
            ("Content", ["Posts", "Pages", "Media", "Tags", "Series"]),
            ("", ["Reactions"]),
            ("Site administration", ["Team", "Settings"]),
        ]
        self.assertEqual(self.groups(), expected)

    def test_no_group_without_a_page(self):
        self.sign_in(Role.AUTHOR)
        self.assertEqual(self.groups(), [("", ["Overview"]), ("Content", ["Posts", "Media"])])
