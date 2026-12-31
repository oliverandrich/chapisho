# SPDX-License-Identifier: AGPL-3.0-or-later
"""The author of a post on the blog, for readers, for other sites and in the feeds."""

import re
from email.message import Message

from django.contrib.auth.hashers import make_password
from django.db import connection, transaction
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from model_bakery import baker

from chapisho import microformats, theme
from chapisho.blog import PER_PAGE
from chapisho.models import (
    AuthorAddress,
    MastodonAccount,
    Membership,
    Page,
    Post,
    ProfileLink,
    Site,
    User,
)
from chapisho.theme_data import author_data
from tests.entries import make_entry
from tests.test_site_look import LOOK, LookCase


class AuthorCase(LookCase):
    def setUp(self):
        super().setUp()
        Site.objects.filter(pk=self.site.pk).update(shows_authors=True)
        self.ada = baker.make(
            User,
            username="countess",
            name="Ada & Co",
            bio="Writes about machines.",
            photo="people/x.jpg",
            slug="ada-co",
        )
        self.entry = self.published(draft__title="Fog", author=self.ada)
        self.path = f"/{self.entry.address}/"

    def link(self, url: str, service: str) -> None:
        ProfileLink.objects.create(user=self.ada, url=url, service=service)

    def creators(self, path: str) -> list[str]:
        return re.findall(r'<meta name="fediverse:creator" content="([^"]*)">', self.get(path).text)

    def author_of(self, page: str, address: str = "https://ada.example/author/ada-co/") -> str:
        """The author of the first entry, as microformats.py reads that of a foreign page."""

        elements = microformats.parse(page.encode(), Message()).walk()
        entry = next(
            each
            for each in elements
            if isinstance(each, microformats.Element) and "h-entry" in each.classes
        )
        author = microformats.properties(entry)["p-author"]
        name, url = microformats.read_author(author, "https://ada.example/")
        self.assertEqual(url, address)
        return name


class AuthorPageTest(AuthorCase):
    page = "/author/ada-co/"

    def test_it_shows_the_person_and_their_posts(self):
        self.link("https://chaos.example/@ada", "mastodon")
        self.published(
            draft__title="Rain", slug="rain", author=baker.make(User, name="Bob", slug="bob")
        )
        self.published(Page, draft__title="Imprint", slug="imprint", author=self.ada)
        for name in theme.names():
            Site.objects.filter(pk=self.site.pk).update(theme=name)
            with self.subTest(theme=name):
                page = self.get(self.page).text
                self.assertIn("<title>Ada &amp; Co – ada</title>", page)
                self.assertRegex(page, r"<h1[^>]*>Ada &amp; Co</h1>")
                self.assertIn("Writes about machines.", page)
                self.assertIn("/people/x.jpg", page)
                # Mastodon verifies the page by this link.
                self.assertIn('href="https://chaos.example/@ada" rel="me"', page)
                self.assertIn("Fog", page)
                for other in ("Rain", "Imprint", "countess"):
                    self.assertNotIn(other, page)
                self.assertEqual(self.author_of(page), "Ada & Co")

    def test_the_box_below_a_post_leads_there(self):
        for name in theme.names():
            Site.objects.filter(pk=self.site.pk).update(theme=name)
            with self.subTest(theme=name):
                link = r'<a [^>]*href="/author/ada-co/"[^>]*>Ada &amp; Co</a>'
                self.assertRegex(self.get(self.path).text, link)

    def test_when_there_is_no_page(self):
        cases = {
            "nobody has the address": lambda: User.objects.update(slug=None),
            "no name": lambda: User.objects.update(name=""),
            "the blog names nobody": lambda: Site.objects.update(shows_authors=False),
            "no public post": lambda: (
                self.entry.set_unlisted(is_unlisted=True) or self.entry.save()
            ),
        }
        for reason, change in cases.items():
            with self.subTest(reason), transaction.atomic():
                self.assertEqual(self.get(self.page).status_code, 200)
                change()
                for path in (self.page, f"{self.page}feed.xml", f"{self.page}feed.json"):
                    self.assertEqual(self.get(path).status_code, 404, path)
                # Nothing leads there either.
                self.entry.refresh_from_db()
                self.assertNotIn(self.page, self.get(f"/{self.entry.address}/").text)
                transaction.set_rollback(True)
            self.entry.refresh_from_db()

    def test_the_preview_of_a_first_post_leads_nowhere(self):
        bob = baker.make(User, name="Bob", slug="bob")
        draft = make_entry(Post, site=self.entry.site, draft__title="Draft", author=bob)
        draft.site.refresh_from_db()
        found = author_data(draft)
        assert found is not None
        self.assertEqual((found["name"], found["url"]), ("Bob", ""))

    def test_a_former_address_redirects(self):
        AuthorAddress.objects.create(user=self.ada, slug="countess-ada")
        for number in range(PER_PAGE):
            self.published(draft__title=f"P{number}", slug=f"p{number}", author=self.ada)
        for path, target in (
            ("/author/countess-ada/", self.page),
            ("/author/countess-ada/page/2/", f"{self.page}page/2/"),
            ("/author/countess-ada/feed.xml", f"{self.page}feed.xml"),
            (f"{self.page}page/1/", self.page),
        ):
            with self.subTest(path=path):
                response = self.get(path)
                self.assertRedirects(response, target, 301, fetch_redirect_response=False)
        self.assertEqual(self.get(f"{self.page}page/2/").status_code, 200)
        self.assertEqual(self.get(f"{self.page}page/3/").status_code, 404)

        # A blog without posts of the person tells nothing about them.
        self.assertEqual(self.get("/author/countess-ada/", host="bob.example").status_code, 404)

    def test_what_other_sites_learn(self):
        self.link("https://chaos.example/@ada", "mastodon")
        page = self.get(self.page).text
        self.assertIn('<meta property="og:title" content="Ada &amp; Co">', page)
        self.assertIn('<meta property="og:type" content="profile">', page)
        self.assertIn('<meta name="description" content="Writes about machines.">', page)
        self.assertEqual(self.creators(self.page), ["@ada@chaos.example"])
        [card] = re.findall(r'property="og:image" content="[^"]*?(/card/author/[^"]+)"', page)
        response = self.get(card)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "image/jpeg")

        # A bio is plain text, not HTML.
        User.objects.filter(pk=self.ada.pk).update(bio="Fish <3 & chips")
        self.assertIn('content="Fish &lt;3 &amp; chips"', self.get(self.page).text)

    def test_the_feeds_of_a_person(self):
        self.published(
            draft__title="Rain", slug="rain", author=baker.make(User, name="Bob", slug="bob")
        )
        page = self.get(self.page).text
        for form in ("xml", "json"):
            self.assertIn(f'href="{self.page}feed.{form}"', page)
        feed = self.get(f"{self.page}feed.json").json()
        self.assertEqual(feed["title"], "ada – Ada & Co")
        self.assertEqual(feed["home_page_url"], "http://ada.example/author/ada-co/")
        self.assertEqual([item["title"] for item in feed["items"]], ["Fog"])
        self.assertEqual(self.get(f"{self.page}feed.xml").text.count("<entry>"), 1)


class VerifiedBlogTest(AuthorCase):
    """Mastodon marks the blog as verified in a profile if its start page links back."""

    def setUp(self):
        super().setUp()
        self.member = Membership.objects.create(user=self.ada, site=self.site, role="author")
        self.link("https://chaos.example/@ada", "mastodon")

    def verified(self, path: str = "/") -> list[str]:
        return re.findall(r'<link rel="me" href="([^"]*)">', self.get(path).text)

    def test_the_start_page_links_to_each_author(self):
        self.link("https://github.com/ada", "github")
        # The page of the account has no slash at the end, and Mastodon compares both.
        self.link("https://other.example/@ada/", "mastodon")
        accounts = ["https://chaos.example/@ada", "https://other.example/@ada"]
        for name in theme.names():
            Site.objects.filter(pk=self.site.pk).update(theme=name)
            with self.subTest(theme=name):
                self.assertEqual(self.verified(), accounts)
        for path in (self.path, "/archive/", "/missing/"):
            with self.subTest(path=path):
                self.assertEqual(self.verified(path), [])

        page = self.published(Page, draft__title="Start", slug="start")
        Site.objects.filter(pk=self.site.pk).update(start_page=page)
        self.assertEqual(self.verified(), accounts)
        self.assertEqual(self.verified("/blog/"), [])

    def test_the_page_of_a_person_links_back_whatever_somebody_typed(self):
        page = "/author/ada-co/"
        for typed in (
            "https://chaos.example/@ada/",
            "https://Chaos.example/@ada",
            "https://other.example/@ada@chaos.example",
        ):
            with self.subTest(typed):
                ProfileLink.objects.update(url=typed)
                self.assertEqual(self.verified(page), ["https://chaos.example/@ada"])

        # The switch is about the blog alone.
        Site.objects.filter(pk=self.site.pk).update(verifies_authors=False)
        self.assertEqual(self.verified(page), ["https://chaos.example/@ada"])
        ProfileLink.objects.all().delete()
        self.assertEqual(self.verified(page), [])

    def test_who_is_left_out(self):
        site = Site.objects.filter(pk=self.site.pk)
        ada = User.objects.filter(pk=self.ada.pk)
        cases = {
            "the switch": lambda: site.update(verifies_authors=False),
            "a blog that names nobody": lambda: site.update(shows_authors=False),
            "somebody who left the team": lambda: self.member.delete(),
            "a closed account": lambda: ada.update(is_active=False),
            "somebody without a name": lambda: ada.update(name=""),
            "somebody without a public post": lambda: Post.objects.update(status="draft"),
        }
        for reason, change in cases.items():
            with self.subTest(reason), transaction.atomic():
                self.assertEqual(self.verified(), ["https://chaos.example/@ada"])
                change()
                self.assertEqual(self.verified(), [])
                transaction.set_rollback(True)

    def test_a_superadmin_needs_no_role(self):
        self.member.delete()
        User.objects.filter(pk=self.ada.pk).update(is_superuser=True)
        self.assertEqual(self.verified(), ["https://chaos.example/@ada"])

    def test_the_switch_in_the_studio(self):
        address = reverse("change_verification", args=["ada"])
        self.assertContains(self.client.get(LOOK), f'action="{address}"')
        self.assertRedirects(self.post("change_verification"), LOOK)
        self.assertEqual(self.verified(), [])
        # The other switch stays as it is.
        self.site.refresh_from_db()
        self.assertTrue(self.site.shows_authors)
        self.assertRedirects(self.post("change_verification", verifies_authors="on"), LOOK)
        self.assertEqual(self.verified(), ["https://chaos.example/@ada"])

        # Without names, there is nothing to choose.
        self.post("change_authors")
        self.assertNotContains(self.client.get(LOOK), f'action="{address}"')


class AuthorTest(AuthorCase):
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
        page = self.published(Page, draft__title="Imprint", slug="imprint", author=self.ada)
        orphan = self.published(draft__title="Old", slug="old", author=None)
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

    def test_mastodon_learns_whom_a_link_credits(self):
        page = self.published(Page, draft__title="Imprint", slug="imprint", author=self.ada)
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
            self.published(draft__title=f"P{number}", slug=f"p{number}", author=user)
        self.assertEqual([queries(path) for path in paths], before)
