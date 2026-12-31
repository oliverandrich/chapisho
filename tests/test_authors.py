# SPDX-License-Identifier: AGPL-3.0-or-later
"""The author of a post on the blog, for readers, for other sites and in the feeds."""

import re
from email.message import Message

from django.contrib.auth.hashers import make_password
from django.db import connection
from django.test.utils import CaptureQueriesContext
from model_bakery import baker

from chapisho import microformats, theme
from chapisho.models import MastodonAccount, Page, ProfileLink, Site, User
from tests.test_site_look import LOOK, LookCase


class AuthorTest(LookCase):
    def setUp(self):
        super().setUp()
        Site.objects.filter(pk=self.site.pk).update(shows_authors=True)
        self.ada = baker.make(
            User,
            username="countess",
            name="Ada & Co",
            bio="Writes about machines.",
            photo="people/x.jpg",
        )
        self.entry = self.published(title="Fog", author=self.ada)
        self.path = f"/{self.entry.address}/"

    def link(self, url: str, service: str) -> None:
        ProfileLink.objects.create(user=self.ada, url=url, service=service)

    def test_the_switch_in_the_studio(self):
        Site.objects.filter(pk=self.site.pk).update(shows_authors=False)
        self.assertNotIn("Ada &amp; Co", self.get(self.path).text)

        self.assertRedirects(self.post("change_authors", shows_authors="on"), LOOK)
        self.assertIn("Ada &amp; Co", self.get(self.path).text)
        self.assertRedirects(self.post("change_authors"), LOOK)
        self.assertNotIn("Ada &amp; Co", self.get(self.path).text)

    def test_every_theme_shows_the_box(self):
        self.link("https://chaos.example/@ada", "mastodon")
        self.link("https://ada.example/feed.xml", "feed")
        for name in theme.names():
            Site.objects.filter(pk=self.site.pk).update(theme=name)
            with self.subTest(theme=name):
                page = self.get(self.path).text
                self.assertEqual(page.count("Ada &amp; Co"), 1)
                self.assertIn("Writes about machines.", page)
                self.assertIn("/people/x.jpg", page)
                self.assertIn('href="https://chaos.example/@ada" rel="me"', page)
                self.assertNotIn('feed.xml" rel="me"', page)
                self.assertNotIn("countess", page)

    def test_the_links_speak_the_language_of_the_site(self):
        self.link("mailto:ada@ada.example", "email")
        headers = {"host": "ada.example", "accept-language": "de"}
        page = self.client.get(self.path, headers=headers).text
        self.assertIn('aria-label="Email"', page)
        self.assertNotIn("E-Mail", page)

    def test_somebody_without_a_name_is_left_out(self):
        User.objects.filter(pk=self.ada.pk).update(name="")
        for path in (self.path, "/", "/feed.xml", "/feed.json"):
            with self.subTest(path=path):
                response = self.get(path)
                self.assertEqual(response.status_code, 200)
                for text in ("countess", "Writes about machines.", "people/x.jpg"):
                    self.assertNotIn(text, response.text)

    def test_a_page_and_a_post_without_an_author(self):
        page = self.published(Page, title="Imprint", slug="imprint", author=self.ada)
        orphan = self.published(title="Old", slug="old", author=None)
        for entry in (page, orphan):
            with self.subTest(entry=entry):
                response = self.get(f"/{entry.address}/")
                self.assertEqual(response.status_code, 200)
                self.assertNotIn("Ada &amp; Co", response.text)

    def test_other_sites_read_the_person_as_the_author(self):
        for name in theme.names():
            Site.objects.filter(pk=self.site.pk).update(theme=name)
            for path in (self.path, "/"):
                with self.subTest(theme=name, path=path):
                    page = self.get(path).text
                    self.assertEqual(self.author_of(page), "Ada & Co")

    def author_of(self, page: str) -> str:
        """The author of the first entry, as microformats.py reads that of a foreign page."""

        elements = microformats.parse(page.encode(), Message()).walk()
        entry = next(
            each
            for each in elements
            if isinstance(each, microformats.Element) and "h-entry" in each.classes
        )
        author = microformats.properties(entry)["p-author"]
        name, url = microformats.read_author(author, "https://ada.example/")
        self.assertEqual(url, "https://ada.example/")
        return name

    def creators(self, path: str) -> list[str]:
        return re.findall(r'<meta name="fediverse:creator" content="([^"]*)">', self.get(path).text)

    def test_mastodon_learns_whom_a_link_credits(self):
        page = self.published(Page, title="Imprint", slug="imprint", author=self.ada)
        lists = ("/", "/archive/", f"/{page.address}/")
        self.assertEqual(self.creators(self.path), [])

        # The author needs no connected account of the blog.
        self.link("https://ada.example/@ada", "website")
        self.link("https://chaos.example/@ada", "mastodon")
        self.link("https://other.example/@ada", "mastodon")
        self.assertEqual(self.creators(self.path), ["@ada@chaos.example"])
        for path in lists:
            self.assertEqual(self.creators(path), [])

        MastodonAccount.objects.create(site=self.site, server="social.example", username="blog")
        self.assertEqual(self.creators(self.path), ["@ada@chaos.example"])
        for path in lists:
            self.assertEqual(self.creators(path), ["@blog@social.example"])
        self.assertEqual(self.creators("/missing/"), [])

        # A blog that names nobody does not do so here either.
        Site.objects.filter(pk=self.site.pk).update(shows_authors=False)
        self.assertEqual(self.creators(self.path), ["@blog@social.example"])
        Site.objects.filter(pk=self.site.pk).update(shows_authors=True)
        ProfileLink.objects.all().delete()
        self.assertEqual(self.creators(self.path), ["@blog@social.example"])

        # An unlisted post stays open there, and tells no more about the blog than its name.
        self.entry.set_unlisted(is_unlisted=True)
        self.entry.save()
        Site.objects.filter(pk=self.site.pk).update(password=make_password("sea"))
        path = f"/{self.entry.address}/"
        self.assertIn("Ada &amp; Co", self.get(path).text)
        self.assertEqual(self.creators(path), [])

    def test_the_feeds(self):
        atom = self.get("/feed.xml").text
        self.assertIn("<author><name>Ada &amp; Co</name></author>", atom)
        (item,) = self.get("/feed.json").json()["items"]
        (author,) = item["authors"]
        self.assertEqual(author["name"], "Ada & Co")
        self.assertRegex(author["avatar"], r"^https?://ada\.example.*/people/x\.jpg$")

        Site.objects.filter(pk=self.site.pk).update(shows_authors=False)
        self.assertNotIn("Ada &amp; Co", self.get("/feed.xml").text)
        self.assertNotIn("authors", self.get("/feed.json").json()["items"][0])

    def test_a_list_loads_the_people_at_once(self):
        def queries(path: str) -> int:
            with CaptureQueriesContext(connection) as found:
                self.get(path)
            return len(found)

        paths = ("/", "/feed.xml")
        before = [queries(path) for path in paths]
        for number in range(4):
            user = baker.make(User, username=f"u{number}", name=f"U{number}")
            self.published(title=f"P{number}", slug=f"p{number}", author=user)
        self.assertEqual([queries(path) for path in paths], before)
