# SPDX-License-Identifier: AGPL-3.0-or-later
"""The descriptions of a site, a tag and a series, with bold words and links."""

import json
from datetime import UTC, datetime
from importlib import import_module

from django.apps import apps
from django.test import SimpleTestCase, TestCase

from chapisho import content, descriptions
from chapisho.models import Domain, Membership, Post, Series, Site, Tag
from tests.entries import make_entry
from tests.test_content import document, node, paragraph, text
from tests.test_writing import WritingCase
from tests.utils import SHIPPED_THEMES

BOLD = 1
LINK = node("link", text("the coast"), url="https://coast.example/")
STATE = document(
    node("paragraph", text("Waves", BOLD), text(" at "), LINK),
    node("paragraph", text("Rain"), {"type": "linebreak"}, text("and wind")),
)
HTML = (
    '<p><strong>Waves</strong> at <a href="https://coast.example/">the coast</a></p>'
    "<p>Rain<br>and wind</p>"
)
WORDS = "Waves at the coast Rain and wind"


class FieldTest(SimpleTestCase):
    def clean(self, value: object) -> object:
        return descriptions.DescriptionField(required=False).clean(
            value if isinstance(value, str) else json.dumps(value)
        )

    def test_it_takes_a_state_of_the_editor(self):
        self.assertEqual(self.clean(STATE), STATE)
        self.assertEqual(content.render_description(STATE), HTML)

    def test_a_text_without_words_is_empty(self):
        for value in ("", "{}", document(), document(node("paragraph")), document(paragraph("  "))):
            with self.subTest(value=value):
                self.assertEqual(self.clean(value), {})

    def test_it_refuses_everything_else(self):
        for value in (
            "no json",
            "[1]",
            document(node("heading", text("Big"), tag="h2")),
            document({"type": "image", "image": 1}),
            document({"type": "html", "html": "<script>alert(1)</script>"}),
            document(paragraph("a\0b")),
            document(paragraph("words") | {"other": "\0"}),
        ):
            with self.subTest(value=value), self.assertRaises(descriptions.ValidationError):
                self.clean(value)

    def test_its_words_have_a_limit(self):
        self.clean(document(paragraph("x" * 1000)))
        with self.assertRaisesMessage(descriptions.ValidationError, "1000 characters"):
            self.clean(document(paragraph("x" * 1001)))
        # Nobody sees the address of a link, which may be long too.
        long = node("link", text("here"), url="https://coast.example/" + "x" * 20_000)
        with self.assertRaises(descriptions.ValidationError):
            self.clean(document(node("paragraph", long)))


class MigrationTest(TestCase):
    def test_a_plain_text_becomes_a_paragraph(self):
        migration = import_module("chapisho.migrations.0060_descriptions")
        self.assertEqual(migration.state_of(""), {})
        state = migration.state_of("Waves <& wind>")
        self.assertEqual(content.render_description(state), "<p>Waves &lt;&amp; wind&gt;</p>")
        self.assertTrue(apps.get_model("chapisho", "Tag"))


class DescriptionCase(WritingCase):
    def setUp(self):
        super().setUp()
        Domain.objects.create(site=self.site, host="ada.example", is_primary=True)
        self.post = make_entry(
            Post, site=self.site, draft__title="Beach", draft__content=document(paragraph("Sand"))
        )
        self.post.publish(datetime(2026, 5, 4, tzinfo=UTC))
        self.post.set_series("Walks")
        self.post.save()
        self.post.set_tags(["Sea"])

    def read(self, path: str) -> str:
        return self.client.get(path, headers={"host": "ada.example"}).text


class BlogTest(DescriptionCase):
    def test_readers_see_the_formatting_and_others_the_words(self):
        for model, path in ((Site, "/"), (Tag, "/tag/sea/"), (Series, "/series/walks/")):
            model.objects.update(description=STATE)
            for theme in SHIPPED_THEMES:
                Site.objects.update(theme=theme)
                with self.subTest(path=path, theme=theme):
                    page = self.read(path)
                    self.assertIn(HTML, page)
                    for name in ('name="description"', 'property="og:description"'):
                        self.assertIn(f'<meta {name} content="{WORDS}">', page)
            model.objects.update(description={})

    def test_that_of_the_site_stands_above_the_latest_posts_alone(self):
        Site.objects.update(description=STATE)
        # Microblog has it in the header of each page.
        for theme in set(SHIPPED_THEMES) - {"microblog"}:
            Site.objects.update(theme=theme)
            for path in (f"/{self.post.address}/", "/tag/sea/", "/archive/", "/series/walks/"):
                with self.subTest(path=path, theme=theme):
                    self.assertNotIn(HTML, self.read(path))

    def test_search_engines_get_the_first_words_of_a_long_one(self):
        Site.objects.update(description=document(paragraph("word " * 180)))
        found = self.read("/").split('name="description" content="')[1].split('"')[0]
        self.assertLessEqual(len(found), 200)
        self.assertTrue(found.endswith("…"))


class StudioTest(DescriptionCase):
    def test_the_forms_store_it(self):
        self.sign_in(Membership.Role.ADMIN)
        site = {"name": "Ada", "language": "en", "time_zone": "UTC"}
        tag, series = Tag.objects.get(), Series.objects.get()
        for item, path, data in (
            (self.site, "/studio/sites/ada/settings/", site),
            (tag, f"/studio/sites/ada/tags/{tag.pk}/", {"name": "Sea"}),
            (series, f"/studio/sites/ada/series/{series.pk}/", {"name": "Walks"}),
        ):
            with self.subTest(path=path):
                response = self.client.post(path, data | {"description": json.dumps(STATE)})
                self.assertEqual(response.status_code, 302)
                item.refresh_from_db()
                self.assertEqual(item.description, STATE)
                self.assertContains(self.client.get(path), "https://coast.example/")

                response = self.client.post(path, data | {"description": "[1]"})
                self.assertEqual(response.status_code, 200)
                item.refresh_from_db()
                self.assertEqual(item.description, STATE)

    def test_the_lists_show_the_words(self):
        Tag.objects.update(description=STATE)
        Series.objects.update(description=STATE)
        self.sign_in(Membership.Role.EDITOR)
        for name in ("tags", "series"):
            with self.subTest(name):
                self.assertContains(self.client.get(f"/studio/sites/ada/{name}/"), WORDS)
