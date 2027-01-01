# SPDX-License-Identifier: AGPL-3.0-or-later
"""The link that leads the keyboard past the navigation."""

import os
from urllib.parse import urlsplit

from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from model_bakery import baker
from playwright.sync_api import expect

from chapisho.models import Domain, Link, Membership, Post, Site, User
from tests.entries import make_entry
from tests.browser import BrowserTestCase
from tests.test_writing import written
from tests.utils import SHIPPED_THEMES

# Safari reaches links only with the option key, unless somebody changes its settings.
TAB = "Alt+Tab" if os.environ.get("BROWSER") == "webkit" else "Tab"


@override_settings(ROOT_URLCONF="chapisho.urls")
class SkipLinkTest(BrowserTestCase):
    def setUp(self):
        super().setUp()
        self.site = Site.objects.create(name="Ada", slug="ada")
        Domain.objects.create(site=self.site, host="ada.localhost", is_primary=True)
        Link.objects.create(site=self.site, place="menu", title="About", url="https://a.example")
        self.post = make_entry(
            Post, site=self.site, draft__title="Fog", slug="fog", draft__content=written("a")
        )
        self.post.publish(timezone.now())

    def assert_skips(self) -> None:
        """Two keys lead into the content, and the next one to its first element."""

        page = self.page
        link = page.get_by_role("link", name="Skip to content")
        expect(link).to_have_css("width", "1px")

        page.keyboard.press(TAB)
        expect(link).to_be_focused()
        box = link.bounding_box()
        assert box
        self.assertGreater(box["width"], 80)
        self.assertGreater(box["height"], 24)
        self.assertGreaterEqual(min(box["x"], box["y"]), 0)
        # Nothing lies above it.
        link.click(trial=True)

        page.keyboard.press("Enter")
        page.keyboard.press(TAB)
        self.assertTrue(
            page.evaluate("document.querySelector('main').contains(document.activeElement)")
        )
        expect(link).to_have_css("width", "1px")

    def test_the_studio(self):
        user = baker.make(User)
        baker.make(Membership, user=user, site=self.site, role="admin")
        self.sign_in(user)
        for width in (390, 1200):
            for name, args in (("posts", ["ada"]), ("edit_post", ["ada", self.post.pk])):
                with self.subTest(name, width=width):
                    self.page.set_viewport_size({"width": width, "height": 700})
                    self.page.goto(self.url(reverse(name, args=args)))
                    self.assert_skips()

    def test_the_themes(self):
        for theme in SHIPPED_THEMES:
            with self.subTest(theme):
                Site.objects.update(theme=theme)
                port = urlsplit(self.url("/")).port
                self.page.goto(f"http://ada.localhost:{port}/")
                self.assert_skips()
