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

    def test_a_lost_connection_turns_the_switch_back(self):
        self.page.goto(self.address)
        self.page.route("**/covers/", lambda route: route.abort())
        self.switch.click()
        expect(self.switch).not_to_be_checked()

        self.page.unroute("**/covers/")
        self.switch.click()
        expect(self.page.get_by_role("status")).to_have_text("Saved.")
        self.assertTrue(self.is_on())

    def test_a_second_click_waits_for_the_answer(self):
        held: list[Route] = []
        self.page.goto(self.address)
        self.page.route("**/covers/", held.append)
        self.switch.click()
        self.switch.click()
        self.page.keyboard.press("Space")
        expect(self.switch).to_be_checked()
        self.assertEqual(len(held), 1)

        held[0].continue_()
        expect(self.page.get_by_role("status")).to_have_text("Saved.")
        expect(self.switch).to_be_checked()
        self.assertTrue(self.is_on())

        with self.page.expect_request("**/covers/"):
            self.switch.click()

    def test_a_click_before_the_script_is_there(self):
        held: list[Route] = []
        self.page.route("**/switches*.mjs", held.append)
        self.page.goto(self.address, wait_until="commit")
        self.switch.click()
        self.page.wait_for_timeout(100)
        for route in held:
            route.continue_()

        expect(self.page.get_by_role("status")).to_have_text("Saved.")
        self.assertTrue(self.is_on())

    def test_a_click_before_the_page_is_loaded_is_sent_once(self):
        held: list[Route] = []
        sent: list[Route] = []
        self.page.add_init_script(
            "document.addEventListener('DOMContentLoaded', () => {"
            " const image = new Image(); image.src = '/late.png'; document.body.append(image); })"
        )
        self.page.route("**/late.png", held.append)
        self.page.route("**/covers/", sent.append)
        self.page.goto(self.address, wait_until="domcontentloaded")
        self.switch.click()
        expect(self.page.locator("form[aria-busy=true]")).to_have_count(1)

        held[0].abort()
        self.page.wait_for_load_state("load")
        sent[0].continue_()
        expect(self.page.get_by_role("status")).to_have_text("Saved.")
        self.page.wait_for_timeout(200)
        self.assertEqual(len(sent), 1)
