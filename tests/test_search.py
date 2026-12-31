# SPDX-License-Identifier: AGPL-3.0-or-later
"""The search in the lists of posts and pages."""

import re
from importlib import import_module
from typing import cast
from unittest import mock

from django.apps import apps
from django.db import connection
from django.test import SimpleTestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from chapisho import references
from chapisho.models import Membership, Page, Post, Site
from chapisho.search import Search
from chapisho.search_index import config_of
from tests.test_writing import WritingCase, written

Role = Membership.Role


class SearchCase(WritingCase):
    def setUp(self):
        Site.objects.filter(pk=self.site.pk).update(language="de")
        self.site.refresh_from_db()
        self.sign_in(Role.ADMIN)

    def answer(self, query: str, **more: str) -> str:
        response = self.client.get(reverse("posts", args=["ada"]), {"q": query, **more})
        return response.content.decode()

    def found(self, query: str, **more: str) -> list[str]:
        """The titles "Entry <name>" in the order of the list."""

        return re.findall(r'truncate">Entry (\w+)', self.answer(query, **more))


class WordTest(SearchCase):
    def test_a_word_finds_its_other_forms_and_the_words_around_it(self):
        self.entry(title="Entry plural", content=written("Drei Häuser am Hafen"))
        self.entry(title="Entry inside", content=written("Eine Haustür aus Holz"))

        cases = {
            "Haus": {"plural", "inside"},
            "Tür": {"inside"},
            "HÄUSER": {"plural"},
            "Häuser Hafen": {"plural"},
            # One word by its form, the other one as a part.
            "Haus tür": {"inside"},
            # So common that PostgreSQL leaves it out of its index.
            "aus": {"inside"},
            "am": {"plural"},
            "Boot": set(),
        }
        for query, expected in cases.items():
            with self.subTest(query):
                self.assertEqual(set(self.found(query)), expected)

    def test_quotes_a_minus_and_or(self):
        self.entry(title="Entry one", content=written("Green tea with milk"))
        self.entry(title="Entry two", content=written("Milk with green apples"))

        cases = {
            '"green tea"': {"one"},
            '"tea green"': set(),
            # Somebody is still writing.
            '"green te': {"one"},
            "green -tea": {"two"},
            '-"green tea"': {"two"},
            "tea or apples": {"one", "two"},
            "milk tea OR nothing": {"one"},
            "tea or": {"one"},
            "or": set(),
            '""': {"one", "two"},
            "-": set(),
        }
        for query, expected in cases.items():
            with self.subTest(query):
                self.assertEqual(set(self.found(query)), expected)

    def test_signs_of_the_query_language_break_nothing(self):
        self.entry(title="Entry one", content=written("Tea"))
        for query in ("&", "tea & | !", "a:*", "((", "'", "\\", "<->", "%", "_"):
            with self.subTest(query):
                self.assertNotIn("one", self.found(query))

    def test_a_very_long_text_can_be_saved(self):
        # PostgreSQL refuses an index of more than a megabyte.
        text = " ".join(f"w{n:x}" for n in range(200_000))
        self.entry(title="Entry long", content=written(f"{text} Leuchtturm"))
        self.assertEqual(self.found("leuchtturm"), ["long"])


class OrderTest(SearchCase):
    def test_the_best_ones_come_first(self):
        self.entry(title="Entry text", content=written("Nebel " * 40))
        self.entry(title="Entry Nebel")
        self.entry(title="Entry excerpt", excerpt="Im Nebel")
        self.entry(title="Entry part", content=written("Das Nebelhorn"))

        self.assertEqual(self.found("nebel"), ["Nebel", "excerpt", "text", "part"])
        # Without a search, the latest change comes first.
        self.assertEqual(self.found(""), ["part", "excerpt", "Nebel", "text"])

    def test_the_trash_keeps_its_order(self):
        for title in ("Entry Nebel", "Entry other"):
            entry = self.entry(title=title, excerpt="Im Nebel")
            Post.objects.filter(pk=entry.pk).trash()

        self.assertEqual(self.found("nebel", status="trash"), ["other", "Nebel"])


class PassageTest(SearchCase):
    def test_the_list_shows_the_words_that_were_found(self):
        long = "Anfang " * 80
        self.entry(title="Entry form", content=written(f"{long}Drei Häuser & Boote am Hafen"))
        self.entry(title="Entry part", content=written(f"{long}Eine Haustür aus Holz"))
        self.entry(title="Entry Haus")

        page = self.answer("Haus")
        marked = re.findall(r"<mark[^>]*>(.*?)</mark>", page)
        self.assertEqual(marked, ["Häuser", "Haus"])
        self.assertRegex(page, r"</mark>tür aus Holz")
        self.assertIn("&amp; Boote am Hafen", page)
        self.assertNotIn("Anfang " * 40, page)

    def test_a_list_without_a_search_shows_none(self):
        self.entry(title="Entry one", content=written("Hafen"))
        self.assertNotIn("Hafen", self.answer(""))
        self.assertNotIn("<mark", self.answer("-tea"))


class UpkeepTest(SearchCase):
    def test_the_page_a_post_refers_to_is_part_of_the_search(self):
        post = cast(Post, self.entry(title="Entry one", reference="https://a.example/"))
        self.assertEqual(self.found("a.example"), ["one"])

        with mock.patch.object(references, "title_at", return_value="Alte Häuser"):
            references.load_title.call(post.pk, "https://a.example/")
        self.assertEqual(self.found("haus"), ["one"])

        former = post.updated_at
        post.refresh_from_db()
        self.assertEqual((post.reference_title, post.updated_at), ("Alte Häuser", former))

        post.reference = post.reference_title = ""
        post.save(update_fields=["reference", "reference_title"])
        self.assertEqual(self.found("haus"), [])

    def test_another_language_of_the_blog_changes_the_forms(self):
        self.entry(title="Entry one", content=written("Drei Häuser"))
        trashed = self.entry(title="Entry two", content=written("Drei Häuser"))
        Post.objects.filter(pk=trashed.pk).trash()
        former = Post.objects.get(title="Entry one").updated_at
        self.assertEqual(self.found("haus"), ["one"])

        values = {"name": "Ada", "time_zone": "Europe/Berlin"}
        url = reverse("site_settings", args=["ada"])
        self.client.post(url, values | {"language": "en"})
        self.assertEqual(self.found("haus"), [])

        self.client.post(url, values | {"language": "de"})
        self.assertEqual(self.found("haus"), ["one"])
        self.assertEqual(self.found("haus", status="trash"), ["two"])
        self.assertEqual(Post.objects.get(title="Entry one").updated_at, former)

    def test_the_migration_fills_the_index(self):
        post = self.entry(title="Entry one", excerpt="Häuser", reference="https://a.example/")
        page = self.entry(Page, title="Häuser")
        for model in (Post, Page):
            model.objects.update(search_vector=None, search_text="")

        migration = import_module("chapisho.migrations.0071_fill_search_vector")
        with connection.schema_editor() as editor:
            migration.fill(apps, editor)

        self.assertEqual(self.found("haus"), ["one"])
        self.assertEqual(self.found("a.example"), ["one"])
        found = Page.objects.filter(Search("haus", "de").condition)
        self.assertEqual(found.get(), page)
        former = post.updated_at
        post.refresh_from_db()
        self.assertEqual(post.updated_at, former)

    def test_a_search_can_use_both_indexes(self):
        found = Post.objects.filter(Search("nebel", "de").condition).order_by()
        with connection.cursor() as cursor:
            cursor.execute("SET LOCAL enable_seqscan = off")
        plan = found.explain()
        self.assertIn("post_search_vector", plan)
        self.assertIn("post_search_text", plan)

    def test_no_list_loads_the_texts(self):
        self.entry(title="Entry one", content=written("Tea"))
        with CaptureQueriesContext(connection) as queries:
            self.answer("")
        for query in queries:
            self.assertNotIn("search_", query["sql"])


class ConfigTest(SimpleTestCase):
    def test_each_language_has_its_rules_or_none(self):
        cases = {
            "de": "german",
            "en-gb": "english",
            "pt-br": "portuguese",
            "nb": "norwegian",
            "zh-hans": "simple",
            "pl": "simple",
            "xx": "simple",
        }
        for language, expected in cases.items():
            with self.subTest(language):
                self.assertEqual(config_of(language), expected)
