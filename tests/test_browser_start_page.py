# SPDX-License-Identifier: AGPL-3.0-or-later
"""A page as the start of a blog, from the settings to the reader."""

from urllib.parse import urlsplit

from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from model_bakery import baker
from playwright.sync_api import expect

from chapisho.models import Domain, Membership, Page, Post, Site, User
from tests.browser import BrowserTestCase
from tests.test_writing import written


@override_settings(ROOT_URLCONF="chapisho.urls")
class StartPageTest(BrowserTestCase):
    def test_a_page_takes_the_place_of_the_posts(self):
        site = Site.objects.create(name="Ada", slug="ada")
        Domain.objects.create(site=site, host="ada.localhost", is_primary=True)
        admin = baker.make(User)
        baker.make(Membership, user=admin, site=site, role="admin")
        page = Page(site=site, title="Start", slug="start", content=written("Advice for boats"))
        page.revision = 1
        page.publish(timezone.now())
        Post(site=site, title="Fog", slug="fog", content=written("a")).publish(timezone.now())

        self.sign_in(admin)
        self.page.goto(self.url(reverse("look_settings", args=["ada"])))
        self.page.get_by_role("combobox", name="Start page").select_option("Start")
        expect(self.page.get_by_role("status")).to_have_text("Saved.")

        self.page.get_by_role("link", name="Menus").click()
        self.page.locator("#menu").get_by_text("New link").click()
        menu = self.page.locator("#menu")
        address = menu.get_by_label("Address")
        address.fill("no address")
        for target in ("Archive", "Start", "Latest posts"):
            menu.get_by_label("Page").select_option("Another address")
            expect(address).to_be_visible()
            menu.get_by_label("Page").select_option(target)
            expect(address).to_be_hidden()
        menu.get_by_role("button", name="Add the link").click()
        expect(self.page.locator("#menu-links")).to_contain_text("Blog")

        blog = f"http://ada.localhost:{urlsplit(self.url('/')).port}"
        for theme in ("default", "plain"):
            with self.subTest(theme):
                Site.objects.update(theme=theme)
                self.page.goto(f"{blog}/start/")
                expect(self.page).to_have_url(f"{blog}/")
                expect(self.page).to_have_title("Ada")
                expect(self.page.get_by_text("Advice for boats")).to_be_visible()
                expect(self.page.get_by_role("heading")).to_have_count(0)

                self.page.get_by_role("link", name="Blog").click()
                expect(self.page).to_have_url(f"{blog}/blog/")
                expect(self.page).to_have_title("Blog – Ada")
                expect(self.page.get_by_role("link", name="Fog")).to_be_visible()
