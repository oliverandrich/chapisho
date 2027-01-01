# SPDX-License-Identifier: AGPL-3.0-or-later
"""A page as the start of a blog, from the settings to the reader."""

from urllib.parse import urlsplit

from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from model_bakery import baker
from playwright.sync_api import Route, expect

from chapisho.models import Domain, Membership, Page, Post, Site, User
from tests.entries import make_entry
from tests.browser import BrowserTestCase
from tests.test_writing import written
from tests.utils import SHIPPED_THEMES


@override_settings(ROOT_URLCONF="chapisho.urls")
class StartPageTest(BrowserTestCase):
    def test_the_last_of_two_quick_choices_is_saved(self):
        site = Site.objects.create(name="Ada", slug="ada")
        admin = baker.make(User)
        baker.make(Membership, user=admin, site=site, role="admin")
        for name in ("Start", "About"):
            make_entry(
                Page, site=site, draft__title=name, slug=name.lower(), draft__content=written("a")
            ).publish()

        self.sign_in(admin)
        self.page.goto(self.url(reverse("look_settings", args=["ada"])))
        held: list[Route] = []
        self.page.route("**/look/start/", held.append, times=1)
        choice = self.page.get_by_role("combobox", name="Start page")
        choice.select_option("Start")
        choice.select_option("About")
        self.page.wait_for_timeout(100)
        self.assertEqual(len(held), 1)

        about = Page.objects.get(slug="about")
        is_last = lambda response: f"start_page={about.pk}" in (response.request.post_data or "")  # noqa: E731
        with self.page.expect_response(is_last):
            held[0].continue_()
        expect(choice).to_have_value(str(about.pk))
        site.refresh_from_db()
        self.assertEqual(site.start_page, about)

        # The answers have changed the element in place. It still knows what is stored.
        self.page.route("**/look/start/", lambda route: route.abort())
        choice.select_option("Start")
        expect(self.page.get_by_role("alert")).to_contain_text("This did not work.")
        expect(choice).to_have_value(str(about.pk))

    def test_a_page_takes_the_place_of_the_posts(self):
        site = Site.objects.create(name="Ada", slug="ada")
        Domain.objects.create(site=site, host="ada.localhost", is_primary=True)
        admin = baker.make(User)
        baker.make(Membership, user=admin, site=site, role="admin")
        page = make_entry(
            Page,
            site=site,
            draft__title="Start",
            slug="start",
            draft__content=written("Advice for boats"),
        )
        page.draft.revision = 1
        page.draft.save()
        page.publish(timezone.now())
        make_entry(
            Post, site=site, draft__title="Fog", slug="fog", draft__content=written("a")
        ).publish(timezone.now())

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
        for theme in SHIPPED_THEMES:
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
