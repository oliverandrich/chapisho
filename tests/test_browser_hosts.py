# SPDX-License-Identifier: AGPL-3.0-or-later
"""The studio and a blog on domains of their own, in Chromium."""

from urllib.parse import urlsplit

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
        self.sign_in(baker.make(User))
        self.page.goto(self.url("/account/passkeys/"))
        self.assertEqual(urlsplit(self.page.url).path, "/account/passkeys/")

        # www redirects to the primary domain.
        with self.page.expect_request(f"http://ada.localhost:{self.server_port}/") as blog:
            self.page.goto(f"http://www.ada.localhost:{self.server_port}/")
        name = self.page.get_by_role("link", name="Ada's Notes")
        expect(name).to_be_visible()
        # The stylesheet of the theme loads from the blog's domain.
        expect(name).to_have_css("font-weight", "800")
        self.assertNotIn("cookie", blog.value.all_headers())

    def test_an_unknown_domain_answers_404(self):
        response = self.page.goto(f"http://unknown.localhost:{self.server_port}/")
        self.assertEqual(response and response.status, 404)
