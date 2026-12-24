# SPDX-License-Identifier: AGPL-3.0-or-later
"""The studio and a blog on domains of their own, in Chromium."""

from urllib.parse import urlsplit

from django.conf import settings
from ithibati.testing import sign_in_confirmed
from model_bakery import baker
from playwright.sync_api import expect

from chapisho.models import Domain, Site, User
from tests.browser import BrowserTestCase


class HostsTest(BrowserTestCase):
    def setUp(self):
        super().setUp()
        site = Site.objects.create(name="Ada's Notes", slug="ada")
        Domain.objects.create(site=site, host="ada.localhost", is_primary=True)
        Domain.objects.create(site=site, host="www.ada.localhost")
        self.server_port = urlsplit(self.live_server_url).port

    def test_a_blog_opens_on_its_domain_and_knows_no_session(self):
        sign_in_confirmed(self.client, baker.make(User))
        session = self.client.cookies[settings.SESSION_COOKIE_NAME].value
        name = settings.SESSION_COOKIE_NAME
        self.context.add_cookies([{"name": name, "value": session, "url": self.live_server_url}])
        self.page.goto(self.url("/account/passkeys/"))
        self.assertEqual(urlsplit(self.page.url).path, "/account/passkeys/")

        # www redirects to the primary domain.
        with self.page.expect_request(f"http://ada.localhost:{self.server_port}/") as blog:
            self.page.goto(f"http://www.ada.localhost:{self.server_port}/")
        expect(self.page.locator("h1")).to_have_text("Ada's Notes")
        # Tailwind's stylesheet loads from the blog's domain too.
        expect(self.page.locator("h1")).to_have_css("font-weight", "600")
        self.assertNotIn("cookie", blog.value.all_headers())

    def test_an_unknown_domain_answers_404(self):
        response = self.page.goto(f"http://unknown.localhost:{self.server_port}/")
        self.assertEqual(response and response.status, 404)
