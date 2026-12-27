# SPDX-License-Identifier: AGPL-3.0-or-later
"""The link with a plus icon that a form replaces, in Chromium."""

from django.test import override_settings
from django.urls import reverse
from model_bakery import baker
from playwright.sync_api import expect

from chapisho.models import Domain, Membership, Site, User
from tests.browser import BrowserTestCase


@override_settings(ROOT_URLCONF="chapisho.urls")
class AddFormTest(BrowserTestCase):
    def setUp(self):
        super().setUp()
        self.site = Site.objects.create(name="Ada", slug="ada")
        admin = baker.make(User, is_superuser=True)
        baker.make(Membership, user=admin, site=self.site, role="admin")
        self.sign_in(admin)

    def open(self, name: str) -> None:
        self.page.goto(self.url(reverse(name, args=["ada"])))

    def test_the_form_takes_the_place_of_the_plus(self):
        self.open("menu_settings")
        section = self.page.get_by_role("region", name="Social media")
        plus = section.get_by_text("New link")
        address = section.get_by_label("Address")
        expect(address).to_be_hidden()
        place = plus.bounding_box()

        plus.click()
        expect(plus).to_be_hidden()
        expect(address).to_be_focused()
        form = section.locator("form").last.bounding_box()
        assert place and form
        self.assertAlmostEqual(form["y"], place["y"], delta=8)

        address.fill("half")
        section.get_by_role("button", name="Cancel").click()
        expect(address).to_be_hidden()
        expect(section.locator("summary")).to_be_focused()

        self.page.keyboard.press("Enter")
        expect(address).to_be_focused()
        expect(address).to_have_value("")
        # Escape may be meant for the suggestions of the browser, so it discards no text.
        address.fill("half")
        self.page.keyboard.press("Escape")
        expect(address).to_have_value("half")
        address.fill("")
        self.page.keyboard.press("Escape")
        expect(plus).to_be_visible()

    def test_a_refused_form_stays_open_until_somebody_cancels_it(self):
        self.open("menu_settings")
        section = self.page.get_by_role("region", name="Social media")
        section.get_by_text("New link").click()
        section.get_by_label("Address").fill("no address")
        section.get_by_role("button", name="Add the link").click()
        error = section.locator(".error-message")
        expect(error).to_be_visible()
        expect(section.get_by_label("Address")).to_have_value("no address")

        section.get_by_role("button", name="Cancel").click()
        section.get_by_text("New link").click()
        expect(section.get_by_label("Address")).to_have_value("")
        expect(error).to_have_count(0)

        section.get_by_label("Address").fill("https://github.com/ada")
        section.get_by_role("button", name="Add the link").click()
        expect(section.get_by_role("listitem")).to_have_count(1)
        expect(section.get_by_text("New link")).to_be_visible()

    def test_the_form_for_a_domain_is_open_without_one(self):
        self.open("domain_settings")
        field = self.page.get_by_label("Domain", exact=True)
        cancel = self.page.get_by_role("button", name="Cancel")
        expect(field).to_be_visible()
        expect(field).not_to_be_focused()
        expect(cancel).to_have_count(0)
        field.press("Escape")
        expect(field).to_be_visible()

        field.fill("ada.example")
        self.page.get_by_role("button", name="Add the domain").click()
        expect(self.page.get_by_role("listitem").filter(has_text="ada.example")).to_be_visible()
        expect(field).to_be_hidden()

        self.page.get_by_text("New domain").click()
        expect(field).to_be_focused()
        field.fill("ada.test")
        self.page.get_by_role("button", name="Add the domain").click()
        expect(self.page.get_by_text("ada.test", exact=True)).to_be_visible()
        self.assertEqual(Domain.objects.filter(site=self.site).count(), 2)
