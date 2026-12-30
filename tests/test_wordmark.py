# SPDX-License-Identifier: AGPL-3.0-or-later
"""The wordmark in the studio, the icons and the web app manifest."""

from django.contrib.staticfiles import finders
from django.test import TestCase
from django.urls import reverse
from ithibati.testing import sign_in_confirmed
from model_bakery import baker
from PIL import Image

from chapisho.models import Site, User

WORDMARK = '<svg role="img" aria-label="Chapisho"'


class WordmarkTest(TestCase):
    def test_the_sidebar_shows_it_above_the_sites(self):
        site = Site.objects.create(name="Ada", slug="ada")
        self.client.force_login(baker.make(User, is_superuser=True))

        page = self.client.get(reverse("site", args=[site.slug])).content.decode()

        self.assertEqual(page.count(WORDMARK), 1)
        self.assertLess(page.index(WORDMARK), page.index('popovertarget="sites"'))

    def test_the_sidebar_shows_it_without_a_site(self):
        sign_in_confirmed(self.client, baker.make(User))
        self.assertContains(self.client.get(reverse("profile")), WORDMARK, count=1)

    def test_the_card_to_sign_in_shows_it(self):
        self.assertContains(self.client.get(reverse("ithibati:login")), WORDMARK, count=1)


class IconTest(TestCase):
    def test_every_page_links_the_icons(self):
        page = self.client.get(reverse("ithibati:login"))
        for name in ("favicon.ico", "favicon.svg", "apple-touch-icon.png"):
            with self.subTest(name):
                self.assertContains(page, f'href="/static/images/{name}"')
                self.assertIsNotNone(finders.find(f"images/{name}"))
        self.assertContains(page, '<link rel="manifest" href="/studio/manifest.webmanifest">')

    def test_the_manifest_names_the_app_and_its_icons(self):
        response = self.client.get("/studio/manifest.webmanifest")
        self.assertEqual(response["Content-Type"], "application/manifest+json")

        manifest = response.json()
        self.assertEqual((manifest["name"], manifest["start_url"]), ("Chapisho", "/studio/"))
        self.assertEqual(
            [icon.get("purpose", "any") for icon in manifest["icons"]], ["any", "any", "maskable"]
        )
        for icon in manifest["icons"]:
            path = finders.find(icon["src"].removeprefix("/static/"))
            assert path is not None, icon

            with Image.open(path) as image:
                self.assertEqual("{}x{}".format(*image.size), icon["sizes"])

    def test_the_root_favicon_leads_to_the_static_one(self):
        response = self.client.get("/favicon.ico")
        self.assertRedirects(
            response, "/static/images/favicon.ico", status_code=302, fetch_redirect_response=False
        )
