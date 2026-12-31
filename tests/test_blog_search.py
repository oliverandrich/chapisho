# SPDX-License-Identifier: AGPL-3.0-or-later
"""The search for the readers of a blog."""

import re
from datetime import timedelta
from importlib import import_module
from unittest import mock

from django.apps import apps
from django.contrib.auth.hashers import make_password
from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from chapisho import blog, search, theme
from chapisho.models import HourlyCount, Link, Membership, Page, Post, Site
from tests.test_blog import DAY, BlogCase
from tests.test_page_files import PageFilesCase
from tests.test_writing import WritingCase, written


class SearchCase(BlogCase):
    def setUp(self):
        Site.objects.filter(pk=self.site.pk).update(language="de")
        self.site.refresh_from_db()

    def search(self, query: str, **more: str):
        return self.client.get("/search/", {"q": query, **more}, headers={"host": "ada.example"})

    def found(self, query: str, **more: str) -> list[str]:
        """The names in the links of the hits."""

        html = self.search(query, **more).text
        return re.findall(r"<h2[^>]*><a [^>]*>([^<]*)</a>", html)


class FoundTest(SearchCase):
    def test_both_themes_show_the_hits_with_their_passage(self):
        post = self.published(title="Am Meer", text="Drei <b>Häuser & Boote am Hafen")
        for name in theme.names():
            with self.subTest(theme=name):
                Site.objects.filter(pk=self.site.pk).update(theme=name, theme_error="")
                response = self.search("Haus")
                self.assertContains(response, f'href="/{post.address}/"')
                self.assertContains(response, "Am Meer")
                self.assertContains(response, "<mark>Häuser</mark> &amp; Boote")
                self.assertContains(response, 'value="Haus"')
                self.assertContains(response, "1 Treffer")
                self.assertContains(self.search("Boot nichts"), "Nichts gefunden")
                self.site.refresh_from_db()
                self.assertEqual(self.site.theme_error, "")

    def test_the_best_ones_come_first_whatever_they_are(self):
        self.published(title="Text", text="Im Nebel")
        self.published(Page, title="Nebel", slug="nebel")
        self.published(title="Horn", text="Das Nebelhorn")
        self.published(title="Neuer", text="Im Nebel", date=DAY + timedelta(days=1))
        self.assertEqual(self.found("nebel"), ["Nebel", "Neuer", "Text", "Horn"])

    def test_only_what_readers_may_see(self):
        self.published(title="Bobs", text="Nebel", site=self.other)
        self.published(title="Later", text="Nebel", date=timezone.now() + timedelta(hours=1))
        Post.objects.create(site=self.site, title="Draft", content=written("Nebel"))
        hidden = self.published(title="Hidden", text="Nebel")
        hidden.set_unlisted(is_unlisted=True)
        hidden.save()
        Post.objects.filter(pk=self.published(title="Gone", text="Nebel").pk).trash()
        former = self.published(title="Former", text="Nebel")
        former.status = Post.Status.DRAFT
        former.save()
        self.assertEqual(self.found("nebel"), [])

    def test_changes_count_once_they_are_published(self):
        post = self.published(title="One", text="Nebel")
        post.title, post.content = "Two", written("Sonne")
        post.save()
        self.assertEqual(self.found("nebel"), ["One"])
        self.assertEqual(self.found("sonne"), [])

        post.publish()
        self.assertEqual(self.found("nebel"), [])
        self.assertEqual(self.found("sonne"), ["Two"])

    def test_the_caption_of_a_cover_stays_out(self):
        # A blog may hide the covers.
        self.published(title="One", cover={"image": 1, "caption": "Nebel"})
        self.assertEqual(self.found("nebel"), [])

    def test_the_start_page_has_the_name_of_the_blog(self):
        page = self.published(Page, title="Internal", slug="start", text="Nebel")
        Site.objects.filter(pk=self.site.pk).update(start_page=page)
        response = self.search("nebel")
        self.assertContains(response, 'href="/">ada</a></h2>')
        self.assertNotContains(response, "Internal")

    def test_a_note_and_the_page_of_a_link(self):
        self.published(title="", slug="", kind="note", text="Ein Gruß aus dem Nebel")
        self.published(title="Link", kind="link", reference="https://nebel.example/")
        self.assertEqual(self.found("nebel"), ["Ein Gruß aus dem Nebel", "Link"])


class FormTest(SearchCase):
    def test_without_a_query_there_is_the_form_alone(self):
        self.published(title="One")
        for query in ("", "  ", "\0"):
            with self.subTest(query):
                response = self.search(query)
                self.assertContains(response, 'name="q"')
                self.assertNotContains(response, "One")
                self.assertNotContains(response, "Nichts gefunden")
        self.assertFalse(HourlyCount.objects.exists())

    def test_the_query_is_text(self):
        response = self.search('"><script>alert(1)</script>')
        self.assertNotContains(response, "<script>alert")

    def test_a_long_query_is_cut(self):
        self.assertEqual(self.search("nebel " * 2000).status_code, 200)

    def test_many_hits_have_pages(self):
        for number in range(5):
            self.published(title=f"Nebel {number}", date=DAY - timedelta(days=number))
        with mock.patch.object(blog, "PER_SEARCH_PAGE", 2):
            self.assertEqual(self.found("nebel"), ["Nebel 0", "Nebel 1"])
            response = self.search("nebel", page="2")
            self.assertContains(response, 'href="/search/?q=nebel&amp;page=3"')
            self.assertContains(response, 'href="/search/?q=nebel"')
            self.assertEqual(self.found("nebel", page="3"), ["Nebel 4"])
            self.assertEqual(self.found("nebel", page="x"), ["Nebel 0", "Nebel 1"])

    def test_a_full_page_stays_within_the_budget_of_a_theme(self):
        for number in range(blog.PER_SEARCH_PAGE):
            self.published(title=f"{number} Nebel " * 15, text="Nebel Nebel " * 300)
        for name in theme.names():
            with self.subTest(theme=name):
                Site.objects.filter(pk=self.site.pk).update(theme=name, theme_error="")
                self.assertEqual(len(self.found("nebel")), blog.PER_SEARCH_PAGE)
                self.site.refresh_from_db()
                self.assertEqual(self.site.theme_error, "")

    def test_more_hits_need_no_more_queries(self):
        counts = []
        for kind in ("article", "photo", "note"):
            self.published(title="", slug="", text="Nebel", kind=kind)
            self.published(Page, title="Nebel", slug=kind)
            with CaptureQueriesContext(connection) as queries:
                self.search("nebel")
            counts.append(len(queries))
        self.assertEqual(counts[1], counts[2])


class LimitTest(SearchCase):
    def test_an_address_may_search_sixty_times_an_hour(self):
        self.published(title="Nebel")
        with mock.patch.object(blog, "SEARCHES_PER_HOUR", 2):
            for _ in range(2):
                self.assertEqual(self.search("nebel").status_code, 200)
            response = self.search("nebel")
            self.assertContains(response, "Zu viele Suchen", status_code=429)
            self.assertNotContains(response, "<h2", status_code=429)

            other = self.client.get(
                "/search/?q=nebel", headers={"host": "ada.example"}, REMOTE_ADDR="192.0.2.9"
            )
            self.assertEqual(other.status_code, 200)
        # The database holds no address.
        self.assertNotIn("127.0.0.1", "".join(HourlyCount.objects.values_list("key", flat=True)))

    @override_settings(PAGE_CACHE_SECONDS=60)
    def test_nobody_keeps_the_page(self):
        self.published(title="Nebel")
        self.published(title="Sonne")
        self.assertEqual(self.found("nebel"), ["Nebel"])
        self.assertEqual(self.found("sonne"), ["Sonne"])
        response = self.search("sonne")
        self.assertIn("no-store", response["Cache-Control"])
        self.assertIn("noindex", response["X-Robots-Tag"])

    def test_a_blog_with_a_password_asks_for_it(self):
        self.published(title="Nebel")
        Site.objects.filter(pk=self.site.pk).update(password=make_password("tea"))
        response = self.search("nebel")
        self.assertNotContains(response, "Nebel")
        self.assertContains(response, 'type="password"')


class ThemeTest(SearchCase):
    def test_a_theme_without_the_template_shows_that_of_the_default_theme(self):
        self.published(title="Am Meer", text="Drei Häuser")
        Site.objects.filter(pk=self.site.pk).update(theme="plain")
        present = theme.load("plain")
        with mock.patch.object(present, "has_template", return_value=False):
            response = self.search("haus")
        self.assertContains(response, "<mark>Häuser</mark>")
        # The layout is still its own.
        self.assertContains(response, "/themes/plain/theme.css")
        self.assertNotContains(response, "/themes/default/")
        self.site.refresh_from_db()
        self.assertEqual(self.site.theme_error, "")

    def test_a_page_keeps_the_address_it_had_before(self):
        page = Page(site=self.site, title="My search", slug="search", content=written("Own"))
        page.publish(DAY)
        self.assertContains(self.search("x"), "My search")
        self.assertTrue(Page(site=self.site).is_taken("search"))


class LinkTest(WritingCase):
    def test_a_menu_links_to_the_search(self):
        self.sign_in(Membership.Role.ADMIN)
        Site.objects.filter(pk=self.site.pk).update(language="de")
        self.client.post(reverse("add_link", args=["ada", "menu"]), {"menu-page": "search"})
        link = Link.objects.get()
        self.assertEqual((link.url, link.page, link.title), ("/search/", None, "Suche"))


class SearchFilesTest(PageFilesCase):
    def test_no_file_holds_the_search(self):
        self.update()
        self.assertFalse([name for name in self.names() if name.startswith("search")])


class UpkeepTest(SearchCase):
    def test_another_language_changes_the_forms(self):
        self.published(title="One", text="Drei Häuser")
        self.assertEqual(self.found("haus"), ["One"])
        Site.objects.filter(pk=self.site.pk).update(language="en")
        search.renew_search.call(self.site.pk)
        self.assertEqual(self.found("haus"), [])

    def test_the_migration_fills_the_index(self):
        self.published(title="One", text="Drei Häuser", reference="https://a.example/")
        self.published(Page, title="Two", slug="two", text="Drei Häuser")
        Post.objects.create(site=self.site, title="Draft", content=written("Häuser"))
        for model in (Post, Page):
            model.objects.update(public_search_vector=None, public_search_text="")

        migration = import_module("chapisho.migrations.0073_public_search")
        with connection.schema_editor() as editor:
            migration.fill(apps, editor)

        self.assertEqual(set(self.found("haus")), {"One", "Two"})
        self.assertEqual(self.found("a.example"), ["One"])
