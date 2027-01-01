# SPDX-License-Identifier: AGPL-3.0-or-later
"""The studio and a blog on domains of their own, in Chromium."""

from urllib.parse import urlsplit

from django.test import override_settings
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
        self.page.goto(self.url("/studio/account/passkeys/"))
        self.assertEqual(urlsplit(self.page.url).path, "/studio/account/passkeys/")

        # www redirects to the primary domain.
        with self.page.expect_request(f"http://ada.localhost:{self.server_port}/") as blog:
            self.page.goto(f"http://www.ada.localhost:{self.server_port}/")
        name = self.page.get_by_role("link", name="Ada's Notes")
        expect(name).to_be_visible()
        # The stylesheet of the theme loads from the blog's domain.
        expect(name).to_have_css("font-weight", "800")
        self.assertNotIn("cookie", blog.value.all_headers())

    def test_a_blog_shares_the_domain_of_the_studio(self):
        origin = f"http://ada.localhost:{self.server_port}"
        self.enterContext(override_settings(SITE_URL=origin, ROOT_URLCONF="chapisho.urls"))
        self.sign_in(baker.make(User, is_superuser=True))
        for cookie in self.context.cookies():
            self.context.add_cookies(
                [{"name": cookie["name"], "value": cookie["value"], "url": origin}]
            )

        page = self.page
        page.goto(f"{origin}/studio/")
        page.wait_for_url(f"{origin}/studio/sites/ada/")
        with self.context.expect_page() as opened:
            page.locator(f'a[href="{origin}/"]').click()
        blog = opened.value
        expect(blog).to_have_url(f"{origin}/")
        # The page of the blog with its own style, and nothing of the studio.
        expect(blog.get_by_role("link", name="Ada's Notes")).to_have_css("font-weight", "800")
        expect(blog.get_by_role("link", name="Posts")).to_have_count(0)
        blog.close()

        page.get_by_role("link", name="Posts").click()
        page.wait_for_url(f"{origin}/studio/sites/ada/posts/")

    def test_an_unknown_domain_answers_404(self):
        response = self.page.goto(f"http://unknown.localhost:{self.server_port}/")
        self.assertEqual(response and response.status, 404)
