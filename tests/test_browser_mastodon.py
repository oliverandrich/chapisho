# SPDX-License-Identifier: AGPL-3.0-or-later
"""The way to the server of an account on Mastodon and back, in Chromium."""

from html import escape
from unittest import mock
from urllib.parse import parse_qs, urlencode, urlsplit

from django.test import override_settings
from django.urls import reverse
from model_bakery import baker
from playwright.sync_api import Route, expect

from chapisho import outbound
from chapisho.models import Domain, Membership, Site, User
from tests.browser import BrowserTestCase
from tests.test_mastodon import HOST, Mastodon


@override_settings(ROOT_URLCONF="chapisho.urls")
class ConnectTest(BrowserTestCase):
    def test_connect_and_disconnect(self):
        server = Mastodon()
        path = "/api/v1/accounts/verify_credentials"
        server.answers[path][1]["source"] = {"attribution_domains": ["ada.example"]}
        self.enterContext(mock.patch.object(outbound, "request", server.request))
        # The server leads back to the studio, which is the test server here.
        self.enterContext(override_settings(SITE_URL=self.url("/").rstrip("/")))
        site = Site.objects.create(name="Ada", slug="ada")
        Domain.objects.create(site=site, host="blog.ada.example", is_primary=True)
        admin = baker.make(User)
        baker.make(Membership, user=admin, site=site, role="admin")

        def ask(route: Route) -> None:
            asked = {
                name: found[0]
                for name, found in parse_qs(urlsplit(route.request.url).query).items()
            }
            answer = urlencode({"code": "code-1", "state": asked["state"]})
            address = escape(f"{asked['redirect_uri']}?{answer}")
            route.fulfill(content_type="text/html", body=f'<a href="{address}">Authorize</a>')

        self.page.route(f"https://{HOST}/**", ask)
        self.sign_in(admin)
        self.page.goto(self.url(reverse("site_settings", args=["ada"])))
        self.page.get_by_role("link", name="Networks").click()
        self.page.get_by_label("Your server").fill(f"@ada@{HOST}")
        self.page.get_by_role("button", name="Connect").click()
        self.page.get_by_role("link", name="Authorize").click()

        expect(self.page.get_by_role("status")).to_have_text("The account is connected.")
        account = self.page.get_by_role("link", name=f"@ada@{HOST}")
        expect(account).to_have_attribute("href", f"https://{HOST}/@ada")

        # The page asks the server on its own.
        credit = self.page.get_by_role("region", name="Name below shared links")
        expect(credit).to_contain_text(f"@ada@{HOST} allows blog.ada.example")

        self.page.get_by_role("button", name="Disconnect", exact=True).click()
        effect = "The blog no longer shares posts and collects no reactions."
        expect(self.page.get_by_text(effect)).to_be_visible()
        expect(account).to_be_visible()
        self.page.get_by_role("button", name="Disconnect the account").click()
        expect(self.page.get_by_role("status")).to_have_text("The account is disconnected.")
        expect(self.page.get_by_label("Your server")).to_be_visible()
