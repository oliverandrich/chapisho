# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the studio shows after a request without a usable answer, in Chromium."""

from collections.abc import Callable

from django.test import override_settings
from django.urls import reverse
from model_bakery import baker
from playwright.sync_api import Route, expect

from chapisho.models import Image, Membership, Series, Site, User
from tests.browser import BrowserTestCase

PROBLEM = "This did not work. Please check your connection and try again."


def lose(route: Route) -> None:
    route.abort()


def break_down(route: Route) -> None:
    route.fulfill(status=500, content_type="text/html", body="<h1>Server Error (500)</h1>")


@override_settings(ROOT_URLCONF="chapisho.urls")
class FailureTest(BrowserTestCase):
    def setUp(self):
        super().setUp()
        self.site = Site.objects.create(name="Ada", slug="ada")
        admin = baker.make(User)
        baker.make(Membership, user=admin, site=self.site, role="admin")
        self.sign_in(admin)
        self.problem = self.page.get_by_role("alert")

    def go(self, view: str, *args: int) -> None:
        self.page.goto(self.url(reverse(view, args=["ada", *args])))

    def each_failure(self, act: Callable[[], None]) -> None:
        """Lose the request of `act`, and answer it with an error. Every request works after it."""

        for fail in (lose, break_down):
            with self.subTest(fail.__name__):
                self.page.route("**/studio/**", fail)
                act()
                expect(self.problem).to_have_text(PROBLEM)
                self.page.unroute("**/studio/**")

    def test_a_switch_shows_what_is_stored(self):
        self.go("look_settings")
        switch = self.page.get_by_role("checkbox", name="Cover images")
        for is_on in (False, True):
            self.each_failure(switch.click)
            expect(switch).to_be_checked(checked=is_on)

            with self.page.expect_response("**/covers/"):
                switch.click()
            expect(self.page.locator("#messages [role=status]")).to_have_text("Saved.")
            expect(self.problem).to_have_count(0)
            expect(switch).to_be_checked(checked=not is_on)
        self.site.refresh_from_db()
        self.assertFalse(self.site.shows_covers)

    def test_a_form_keeps_its_text(self):
        series = Series.objects.create(site=self.site, name="Trip", slug="trip")
        self.go("edit_series", series.pk)
        name = self.page.get_by_label("Name", exact=True)
        save = self.page.get_by_role("button", name="Save changes")
        name.fill("Journey")
        self.each_failure(save.click)
        expect(name).to_have_value("Journey")

        save.click()
        expect(self.page.locator("#messages [role=status]")).to_have_text("Saved.")
        expect(self.problem).to_have_count(0)
        series.refresh_from_db()
        self.assertEqual(series.name, "Journey")

    def test_a_link_leaves_the_page_and_its_address(self):
        self.go("look_settings")
        address = self.page.url
        self.each_failure(self.page.get_by_role("link", name="Media").click)
        self.assertEqual(self.page.url, address)
        expect(self.page.get_by_role("checkbox", name="Cover images")).to_be_visible()

    def test_the_dialog_of_an_image_shows_it_inside(self):
        image = baker.make(
            Image, site=self.site, name="tea", file="images/x.jpg", width=4, height=3
        )
        self.go("media")
        dialog = self.page.get_by_role("dialog", name="Image")
        link = self.page.get_by_role("link", name="tea")
        self.each_failure(link.click)
        expect(dialog).to_be_hidden()

        link.click()
        dialog.get_by_label("Description").fill("Fog")
        save = dialog.get_by_role("button", name="Save changes")
        self.each_failure(save.click)
        expect(dialog.get_by_role("alert")).to_have_text(PROBLEM)
        expect(dialog.get_by_role("alert")).to_be_in_viewport(ratio=1)
        expect(dialog.get_by_label("Description")).to_have_value("Fog")

        save.click()
        expect(dialog).to_be_hidden()
        expect(self.problem).to_have_count(0)
        image.refresh_from_db()
        self.assertEqual(image.alt, "Fog")
