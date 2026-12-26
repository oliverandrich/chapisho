# SPDX-License-Identifier: AGPL-3.0-or-later
import re

from django.test import override_settings
from model_bakery import baker
from playwright.sync_api import expect

from chapisho.models import Membership, Post, Site, User
from tests.browser import BrowserTestCase


# The studio's own start page, which tests.urls replaces.
@override_settings(ROOT_URLCONF="chapisho.urls")
class StudioTest(BrowserTestCase):
    def setUp(self):
        super().setUp()
        user = baker.make(User, username="grace")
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


@override_settings(ROOT_URLCONF="chapisho.urls")
class SearchTest(BrowserTestCase):
    def setUp(self):
        super().setUp()
        user = baker.make(User)
        site = Site.objects.create(name="Ada", slug="ada")
        baker.make(Membership, user=user, site=site, role="admin")
        self.sign_in(user)
        for title, status in (("Tea", "draft"), ("Green tea", "review"), ("Milk", "review")):
            baker.make(Post, site=site, title=title, status=status, revision=1)

    def test_the_list_follows_the_search_and_the_menu(self):
        page, start = self.page, self.url("/sites/ada/posts/")
        page.goto(start)
        field, rows = page.get_by_role("searchbox"), page.locator("#found li")
        expect(rows).to_have_count(3)

        # Nobody presses Enter, and the field keeps its focus and its text.
        field.press_sequentially("tea", delay=60)
        expect(rows).to_have_count(2)
        expect(page.get_by_role("status")).to_have_text("2 entries")
        expect(field).to_be_focused()
        expect(field).to_have_value("tea")
        expect(page).to_have_url(f"{start}?q=tea")

        page.get_by_role("combobox", name="Status").select_option("In review")
        expect(rows).to_have_count(1)
        expect(page).to_have_url(f"{start}?q=tea&status=review")

        page.get_by_role("combobox", name="Period").select_option(index=1)
        page.get_by_role("combobox", name="Kind").select_option("Article")
        expect(page).to_have_url(re.compile(r"status=review&kind=article&period=\d{4}$"))
        expect(rows).to_have_count(1)

        # The address alone brings the same list.
        page.reload()
        expect(rows).to_have_count(1)
        expect(field).to_have_value("tea")

        page.get_by_role("link", name="Reset the filters").click()
        expect(rows).to_have_count(3)
        expect(field).to_have_value("")
        expect(page).to_have_url(start)


@override_settings(ROOT_URLCONF="chapisho.urls")
class SiteLifeTest(BrowserTestCase):
    def test_a_superadmin_creates_changes_and_deletes_a_site(self):
        self.sign_in(baker.make(User, is_superuser=True))
        page = self.page
        page.goto(self.url("/"))
        page.get_by_role("link", name="Create a site").click()
        page.get_by_label("Name").fill("Ada's Notes")
        page.get_by_label("Domain").fill("ada.localhost")
        page.get_by_role("button", name="Create the site").click()
        page.wait_for_url(self.url("/sites/adas-notes/"))

        page.get_by_role("link", name="Settings").click()
        page.get_by_label("Domain", exact=True).fill("Bücher.localhost")
        page.get_by_role("button", name="Add the domain").click()
        page.get_by_role("button", name="Make xn--bcher-kva.localhost the primary").click()

        # The domain that lost the place offers to take it back.
        button = page.get_by_role("button", name="Make ada.localhost the primary")
        expect(button).to_be_visible()

        page.get_by_label("Name", exact=True).fill("Ada")
        page.get_by_role("button", name="Save changes").click()
        expect(page.get_by_role("status")).to_have_text("Saved.")

        # The address in the browser stays usable after a boosted visit to the account pages.
        page.get_by_role("button", name="Account").click()
        page.get_by_role("link", name="Passkeys").click()
        page.get_by_role("link", name="Settings").click()

        page.get_by_role("link", name="Delete the site").click()
        page.get_by_label("Name of the site", exact=True).fill("Ada")
        page.get_by_role("button", name="Delete for good").click()
        expect(page.get_by_role("link", name="Create a site")).to_be_visible()
        self.assertFalse(Site.objects.exists())
