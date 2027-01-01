# SPDX-License-Identifier: AGPL-3.0-or-later
"""A superadmin creates two sites, and an invited contributor sees one of them."""

from django.test import override_settings
from model_bakery import baker
from playwright.sync_api import expect

from chapisho.models import Membership, User
from tests.browser import PasskeyBrowserTestCase
from tests.utils import OPEN_TO_CONTRIBUTORS, site_urls


# The studio's own start page, which tests.urls replaces.
@override_settings(ROOT_URLCONF="chapisho.urls")
class TwoSitesTest(PasskeyBrowserTestCase):
    def create_site(self, name: str) -> None:
        self.page.goto(self.url("/studio/new-site/"))
        self.page.get_by_label("Name").fill(name)
        self.page.get_by_label("Domain").fill(f"{name.lower()}.localhost")
        self.page.get_by_role("button", name="Create the site").click()
        self.page.wait_for_url(self.url(f"/studio/sites/{name.lower()}/"))

    def invite_contributor(self) -> str:
        """The link of an invitation to the site the page shows."""

        self.page.get_by_role("link", name="Access").click()
        self.page.get_by_text("Invite a person").click()
        self.page.get_by_label("Whom is the link for?").fill("Joan")
        self.page.get_by_label("Role", exact=True).select_option("contributor")
        self.page.get_by_role("button", name="Create an invitation").click()
        return self.page.locator("[data-invitation-link]").inner_text()

    def register(self, link: str, username: str) -> None:
        self.page.goto(link)
        self.page.fill("#username", username)
        self.page.get_by_role("button", name="Create a passkey").click()
        self.page.click("[data-codes-saved] button")
        self.page.click("[data-continue]")

    def status_of(self, path: str) -> int:
        # The request carries the session cookie of the page.
        return self.page.request.get(self.url(path)).status

    def test_an_invited_contributor_sees_one_of_two_sites(self):
        if User.USERNAME_FIELD == "email":
            self.skipTest("The link goes out by mail.")

        self.sign_in(baker.make(User, is_superuser=True))
        self.create_site("Bob")
        self.create_site("Ada")
        link = self.invite_contributor()
        self.context.clear_cookies()

        self.register(link, "joan")

        self.page.wait_for_url(self.url("/studio/sites/ada/"))
        membership = Membership.objects.get(user__username="joan")
        self.assertEqual(
            (str(membership.user), membership.site.slug, membership.role),
            ("joan", "ada", "contributor"),
        )

        navigation = self.page.get_by_role("navigation").get_by_role("link")
        expect(navigation).to_have_text(["Overview", "Posts", "Media", "Trash"])
        self.page.get_by_role("button", name="Ada").click()
        expect(self.page.locator("#sites").get_by_role("link")).to_have_count(1)

        for name, path in site_urls("ada"):
            with self.subTest(path=path):
                is_forbidden = self.status_of(path) == 403
                self.assertEqual(is_forbidden, name not in OPEN_TO_CONTRIBUTORS)

        for _name, path in site_urls("bob"):
            with self.subTest(path=path):
                self.assertEqual(self.status_of(path), 404)
