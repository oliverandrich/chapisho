# SPDX-License-Identifier: AGPL-3.0-or-later
"""Other sites read posts through microformats, such as after a webmention."""

import mf2py
from model_bakery import baker

from chapisho.models import Image, Page, Tag
from tests.test_blog import DAY, BlogCase

HOME = "http://ada.example/"


class MicroformatsTest(BlogCase):
    def read(self, path: str) -> dict:
        response = self.get(path)
        (item,) = mf2py.parse(doc=response.content.decode(), url=f"http://ada.example{path}")[
            "items"
        ]
        return item

    def test_both_themes_describe_an_entry(self):
        self.site.picture = baker.make(
            Image, site=self.site, file="images/x.jpg", width=4, height=3
        )
        post = self.published(title="Beach", text="Salt and wind")
        post.tags.add(Tag.objects.create(site=self.site, name="Sea", slug="sea"))

        for name in ("default", "plain"):
            with self.subTest(name):
                self.site.theme = name
                self.site.save()
                item = self.read(f"/{post.address}/")
                self.assertEqual(item["type"], ["h-entry"])
                found = item["properties"]
                self.assertEqual(found["name"], ["Beach"])
                self.assertEqual(found["url"], [f"{HOME}{post.address}/"])
                self.assertEqual(found["category"], ["Sea"])
                self.assertEqual(found["content"][0]["value"], "Salt and wind")
                self.assertTrue(found["published"][0].startswith(f"{DAY:%Y-%m-%d}"))
                (author,) = found["author"]
                self.assertEqual(
                    author["properties"],
                    {"name": ["ada"], "url": [HOME], "photo": [f"{HOME}media/images/x.jpg"]},
                )

    def test_a_note_has_no_name_and_a_page_no_date(self):
        note = self.published(title="", slug="", kind="note", text="Short")
        page = self.published(Page, title="About", slug="about")
        for name in ("default", "plain"):
            with self.subTest(name):
                self.site.theme = name
                self.site.save()
                self.assertNotIn("name", self.read(f"/{note.address}/")["properties"])
                found = self.read(f"/{page.address}/")["properties"]
                self.assertEqual((found["name"], "published" in found), (["About"], False))

    def test_the_timeline_is_a_feed(self):
        post = self.published(title="Beach", text="Salt and wind")
        post.tags.add(Tag.objects.create(site=self.site, name="Sea", slug="sea"))
        self.published(title="", slug="", kind="note", text="Short")
        for name in ("default", "plain"):
            with self.subTest(name):
                self.site.theme = name
                self.site.save()
                feed = self.read("/")
                self.assertEqual(feed["type"], ["h-feed"])
                self.assertEqual(feed["properties"]["name"], ["ada"])
                self.assertEqual(self.read("/tag/sea/")["properties"]["name"], ["ada – Sea"])
                entries = [item["properties"] for item in feed["children"]]
                texts = [
                    each["summary"][0] if "summary" in each else each["content"][0]["value"]
                    for each in entries
                ]
                self.assertCountEqual(texts, ["Salt and wind", "Short"])
                self.assertTrue(all("url" in each and "published" in each for each in entries))
