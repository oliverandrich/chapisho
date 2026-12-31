# SPDX-License-Identifier: AGPL-3.0-or-later
"""The menu of social media, which shows an icon for each profile."""

from django.test import SimpleTestCase

from chapisho import social, theme
from chapisho.models import Link, Site
from tests.test_site_look import MENUS, LookCase
from tests.utils import without_classes


class DetectionTest(SimpleTestCase):
    def test_the_address_names_the_service(self):
        for url, service in {
            "https://substack.com/@ada": "website",
            "https://github.com/ada": "github",
            "https://www.instagram.com/ada/": "instagram",
            "https://bsky.app/profile/ada.example": "bluesky",
            "https://twitter.com/ada": "x",
            "https://x.com/ada": "x",
            "https://notx.com/ada": "website",
            "https://github.com.evil.example/": "website",
            "https://chaos.social/@ada": "mastodon",
            "https://chaos.social/@ada@example.org/": "mastodon",
            "https://chaos.social/@ada/1234": "website",
            "https://www.youtube.com/@ada": "youtube",
            "https://www.threads.net/@ada": "threads",
            "https://medium.com/@ada": "website",
            "https://www.tiktok.com/@ada": "website",
            "https://de.linkedin.com/in/ada": "linkedin",
            "https://ada.example/": "website",
            "mailto:ada@example.org": "email",
            "/feed.xml": "feed",
            "https://ada.example/podcast.rss": "feed",
        }.items():
            with self.subTest(url=url):
                self.assertEqual(social.detect(url), service)

    def test_the_handle_of_an_address(self):
        for url, handle in {
            "https://chaos.social/@ada": "@ada@chaos.social",
            "https://Chaos.Social/@Ada_L/": "@Ada_L@chaos.social",
            # The page of somebody on another server.
            "https://chaos.social/@ada@social.example": "@ada@social.example",
            "https://chaos.social/@ada/113": "",
            "https://chaos.social/about": "",
            'https://chaos.social/@a"b': "",
            "https://chaos.social/@ada@a b": "",
            "mailto:ada@ada.example": "",
        }.items():
            with self.subTest(url=url):
                self.assertEqual(social.handle(url), handle)

    def test_every_service_has_an_icon(self):
        for name in social.SERVICES:
            with self.subTest(name=name):
                icon = social.icon(name)
                self.assertRegex(icon, r'^<svg [^<>]*viewBox="0 0 24 24"')
                self.assertIn('aria-hidden="true"', icon)
                self.assertNotIn("<title>", icon)
        # A service that a later version drops.
        self.assertEqual(social.icon("gone"), social.icon("website"))


class SocialMenuTest(LookCase):
    def add(self, url: str, service: str = ""):
        return self.post("add_link", "social", **{"social-url": url, "social-service": service})

    def test_the_address_alone_is_enough(self):
        for typed, url, title in (
            ("github.com/ada", "https://github.com/ada", "GitHub"),
            ("@ada@chaos.social", "https://chaos.social/@ada", "Mastodon"),
            ("@ada.example", "https://bsky.app/profile/ada.example", "Bluesky"),
            # Copied text may bring invisible marks for its direction along.
            ("\u202a@ada.example\u202c", "https://bsky.app/profile/ada.example", "Bluesky"),
            (" @ada.bsky.social ", "https://bsky.app/profile/ada.bsky.social", "Bluesky"),
            ("ada@example.org", "mailto:ada@example.org", "Email"),
            ("https://www.ada.example/me", "https://www.ada.example/me", "ada.example"),
        ):
            with self.subTest(typed=typed):
                self.assertRedirects(self.add(typed), MENUS)
                link = Link.objects.latest("pk")
                self.assertEqual((link.place, link.url, str(link)), ("social", url, title))

        self.assertContains(self.client.get(MENUS), "Move Mastodon up")

    def test_the_name_is_in_the_language_of_the_blog(self):
        self.add("ada@example.org")
        self.assertContains(self.get(), 'title="Email"')
        Site.objects.filter(pk=self.site.pk).update(language="de")
        self.assertContains(self.get(), 'title="E-Mail"')

    def test_a_choice_wins_over_the_address(self):
        self.add("https://photos.example/ada", "pixelfed")
        link = Link.objects.get()
        self.assertEqual((link.service, str(link)), ("pixelfed", "Pixelfed"))

    def test_an_unusable_address_says_why(self):
        for url, message in (
            ("", "This field is required."),
            ("javascript:alert(1)", "This is no address of a page."),
            ("ada", "This is no address of a page."),
            ("@ada", "This is no address of a page."),
            ("https://[ada", "This is no address of a page."),
            ("[ada.example", "This is no address of a page."),
        ):
            with self.subTest(url=url):
                self.assertContains(self.add(url), message)
        self.assertContains(self.add("https://x.com/ada", "nothing"), "Select a valid choice.")
        self.assertFalse(Link.objects.exists())

    def test_every_theme_shows_the_icons(self):
        self.published()
        self.assertNotContains(self.get(), 'rel="me"')
        self.add('https://evil.example/"><script>x</script>')
        self.assertNotContains(self.get(), "<script>x")
        self.assertNotContains(self.client.get(MENUS), "<script>x")
        Link.objects.all().delete()

        self.add("https://chaos.social/@ada")
        self.add("/feed.xml")

        for name in theme.names():
            self.post("choose_theme", name)
            with self.subTest(theme=name):
                page = without_classes(self.get().text)
                self.assertIn(
                    '<a href="https://chaos.social/@ada" rel="me" title="Mastodon"'
                    f' aria-label="Mastodon">{social.icon("mastodon")}</a>',
                    page,
                )
                # The feed is no other place of the same person.
                self.assertEqual(page.count('rel="me"'), 1)
                self.assertIn(social.icon("feed"), page)
