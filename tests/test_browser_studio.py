# SPDX-License-Identifier: AGPL-3.0-or-later
from django.test import override_settings
from model_bakery import baker
from playwright.sync_api import expect

from chapisho.models import Membership, Site, User
from tests.browser import BrowserTestCase


# The studio's own start page, which tests.urls replaces.
@override_settings(ROOT_URLCONF="chapisho.urls")
class StudioTest(BrowserTestCase):
    def setUp(self):
        super().setUp()
        user = baker.make(User)
        for name in ("Ada", "Bob"):
            site = Site.objects.create(name=name, slug=name.lower())
            baker.make(Membership, user=user, site=site, role="admin")
        self.sign_in(user)

    def test_the_switcher_leads_to_another_site(self):
        self.page.goto(self.url("/"))
        expect(self.page.get_by_role("link", name="Bob")).to_be_hidden()
        self.page.get_by_role("button", name="Ada").click()
        self.page.get_by_role("link", name="Bob").click()
        self.page.wait_for_url(self.url("/sites/bob/"))
        expect(self.page.get_by_role("button", name="Bob")).to_be_visible()
        # The menu is closed again on the new page.
        expect(self.page.get_by_role("link", name="Ada")).to_be_hidden()

    def test_a_narrow_screen_hides_the_navigation_behind_a_button(self):
        self.page.set_viewport_size({"width": 390, "height": 800})
        self.page.goto(self.url("/sites/ada/"))
        navigation = self.page.get_by_role("navigation")
        expect(navigation).to_be_hidden()
        self.page.get_by_role("button", name="Menu").click()
        expect(navigation).to_be_visible()
        # The switcher opens inside the navigation without closing it.
        self.page.get_by_role("button", name="Ada").click()
        expect(self.page.get_by_role("link", name="Bob")).to_be_visible()
        width = self.page.evaluate("document.documentElement.scrollWidth")
        self.assertLessEqual(width, 390)

    def test_the_account_menu_signs_out(self):
        self.page.goto(self.url("/sites/ada/"))
        self.page.get_by_role("button", name="Account").click()
        self.page.get_by_role("button", name="Sign out").click()
        self.page.wait_for_url(self.url("/login/?next=/"))
        self.assertIsNone(self.logged_in_user())
