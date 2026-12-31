# SPDX-License-Identifier: AGPL-3.0-or-later
"""The switches of the studio that save themselves, in Chromium."""

from django.test import override_settings
from django.urls import reverse
from model_bakery import baker
from playwright.sync_api import Route, expect

from chapisho.models import Membership, Site, User
from tests.browser import BrowserTestCase


@override_settings(ROOT_URLCONF="chapisho.urls")
class SwitchTest(BrowserTestCase):
    def setUp(self):
        super().setUp()
        self.site = Site.objects.create(name="Ada", slug="ada")
        admin = baker.make(User)
        baker.make(Membership, user=admin, site=self.site, role="admin")
        self.sign_in(admin)
        self.address = self.url(reverse("look_settings", args=["ada"]))
        self.switch = self.page.get_by_role("checkbox", name="Cover images")

    def is_on(self) -> bool:
        self.site.refresh_from_db()
        return self.site.shows_covers

    def test_a_message_appears_in_an_element_that_stays(self):
        # A screen reader reads what changes in a region that it knows already.
        self.page.goto(self.address)
        region = self.page.locator("#messages[role=status]")
        region.evaluate("element => { element.wasThere = true }")
        self.switch.click()
        expect(region).to_have_text("Saved.")
        self.assertTrue(region.evaluate("element => element.wasThere"))
        expect(region.locator("[role=status]")).to_have_count(0)

    def test_a_click_saves(self):
        self.page.goto(self.address)
        self.switch.click()
        expect(self.page.get_by_role("status")).to_have_text("Saved.")
        self.assertTrue(self.is_on())
        expect(self.switch).to_be_checked()
        expect(self.switch).to_be_focused()

        with self.page.expect_response("**/covers/"):
            self.page.keyboard.press("Space")
        expect(self.switch).not_to_be_checked()
        self.page.reload()
        expect(self.switch).not_to_be_checked()
        self.assertFalse(self.is_on())

    def test_the_only_switch_of_a_page_is_turned_off(self):
        address = reverse("writing_settings", args=["ada"])
        self.page.goto(self.url(address))
        switch = self.page.get_by_role("checkbox", name="Images need an alt text")
        expect(switch).to_be_checked()
        for is_on in (False, True):
            with self.subTest(is_on=is_on):
                # Without a token in the form, the request of an empty box holds no field at all.
                with self.page.expect_response(f"**{address}"):
                    switch.click()
                expect(self.page.get_by_role("status")).to_have_text("Saved.")
                self.site.refresh_from_db()
                self.assertEqual(self.site.requires_alt_texts, is_on)
                self.page.reload()
                expect(switch).to_be_checked(checked=is_on)

    def test_a_click_saves_after_another_tab_changed_the_token(self):
        self.page.goto(self.address)

        # A sign-in in another tab replaces the token in the cookie of both.
        self.context.clear_cookies(name="csrftoken")
        other = self.context.new_page()
        other.goto(self.address)
        other.close()
        with self.page.expect_response("**/covers/") as response:
            self.switch.click()

        self.assertNotEqual(response.value.status, 403)
        expect(self.page.get_by_role("status")).to_have_text("Saved.")
        self.assertTrue(self.is_on())

    def test_a_second_click_waits_for_the_answer(self):
        held: list[Route] = []
        self.page.goto(self.address)
        self.page.route("**/covers/", held.append)
        self.switch.click()
        self.switch.click()
        self.page.wait_for_timeout(200)
        self.assertEqual(len(held), 1)

        held[0].continue_()
        expect(self.page.get_by_role("status")).to_have_text("Saved.")
        expect(self.switch).to_be_checked()
        self.assertTrue(self.is_on())

        with self.page.expect_request("**/covers/"):
            self.switch.click()
