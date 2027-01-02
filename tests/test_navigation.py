# SPDX-License-Identifier: AGPL-3.0-or-later
"""The groups of pages in the sidebar of the studio."""

import re

from chapisho.models import Membership
from tests.test_writing import WritingCase

Role = Membership.Role


class NavigationTest(WritingCase):
    def groups(self, path: str = "") -> list[tuple[str, list[str]]]:
        page = self.client.get(f"/studio/sites/ada/{path}").content.decode()
        found = page[page.index("<nav") : page.index("</nav>")]
        groups = re.findall(r"<section.*?</section>", found, re.DOTALL)
        titles = [re.findall(r"<h2[^>]*>([^<]+)</h2>", group) for group in groups]
        links = [re.findall(r"</svg>\s*([^<]+?)\s*<", group) for group in groups]
        return [("".join(title), names) for title, names in zip(titles, links, strict=True)]

    def test_the_groups_of_an_admin(self):
        self.sign_in(Role.ADMIN)
        expected = [
            ("", ["Overview"]),
            ("Content", ["Posts", "Pages", "Media", "Tags", "Series", "Trash"]),
            ("", ["Reactions"]),
            ("Settings", ["Blog", "Design", "Access", "Networks"]),
        ]
        self.assertEqual(self.groups(), expected)

    def test_the_open_section_shows_its_pages(self):
        self.sign_in(Role.ADMIN)
        self.assertNotContains(self.client.get("/studio/sites/ada/posts/"), "settings/menus/")
        sections = {
            "Blog": [
                ("General", "settings/"),
                ("Domains", "settings/domains/"),
                ("Writing", "settings/writing/"),
                ("Import", "settings/import/"),
            ],
            "Design": [
                ("Look", "settings/look/"),
                ("Menus", "settings/menus/"),
                ("Preview images", "settings/preview-images/"),
            ],
            "Access": [
                ("Team", "team/"),
                ("Password", "settings/access/"),
                ("AI bots", "settings/ai-bots/"),
            ],
            "Networks": [("Mastodon", "settings/mastodon/"), ("Bluesky", "settings/bluesky/")],
        }
        for section, pages in sections.items():
            for page, path in pages:
                with self.subTest(section=section, page=page):
                    text = self.client.get(f"/studio/sites/ada/{path}").text
                    found = text[text.index("<nav") : text.index("</nav>")]
                    opened = re.findall(r"<li>(?:(?!<li>).)*data-open>.*?</ul>", found, re.DOTALL)
                    self.assertEqual(len(opened), 1)

                    # The section itself leads to the first of them.
                    self.assertRegex(opened[0], rf"</svg>\s*{section}\s*<")
                    addresses = re.findall(r'href="/studio/sites/ada/([^"]*)"', opened[0])
                    self.assertEqual(addresses, [pages[0][1], *(url for _name, url in pages)])
                    names = re.findall(r">([^<>]+)</a></li>", opened[0])
                    self.assertEqual(names, [name for name, _url in pages])
                    self.assertEqual(re.findall(r'"page">([^<]+)<', found), [page])

    def test_the_page_for_bluesky_is_for_admins_and_has_nothing_to_send(self):
        self.sign_in(Role.ADMIN)
        response = self.client.get("/studio/sites/ada/settings/bluesky/")
        self.assertContains(response, "Coming soon")
        main = response.text.partition("<main")[2].partition("</main>")[0]
        self.assertNotIn("<form", main)

        self.sign_in(Role.EDITOR)
        response = self.client.get("/studio/sites/ada/settings/bluesky/")
        self.assertEqual(response.status_code, 403)

    def test_no_group_without_a_page(self):
        self.sign_in(Role.AUTHOR)
        self.assertEqual(
            self.groups(), [("", ["Overview"]), ("Content", ["Posts", "Media", "Trash"])]
        )
