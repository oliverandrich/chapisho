# SPDX-License-Identifier: AGPL-3.0-or-later
"""How a page of the studio takes in the answer to a form, in Chromium."""

from tempfile import TemporaryDirectory

from django.conf import settings
from django.test import override_settings
from django.urls import reverse
from model_bakery import baker
from playwright.sync_api import Locator, expect

from chapisho.models import Link, Membership, Site, Tag, User
from tests.browser import BrowserTestCase
from tests.utils import image_file, stored_image

ROWS = 12


@override_settings(ROOT_URLCONF="chapisho.urls")
class ScrollTest(BrowserTestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.enterContext(override_settings(MEDIA_ROOT=folder))
        super().setUp()
        self.page.set_viewport_size({"width": 1000, "height": 500})
        self.site = Site.objects.create(name="Ada", slug="ada")
        self.admin = baker.make(User, username="ada", is_superuser=True)
        self.sign_in(self.admin)

    def open(self, name: str) -> None:
        self.page.goto(self.url(reverse(name, args=["ada"])))

    def button(self, name: str) -> Locator:
        return self.page.get_by_role("button", name=name, exact=True)

    def assert_stays(self, button: Locator, result: Locator, count: int = 1) -> None:
        """Presses the button and expects the page in place, with `count` of the result."""

        button.scroll_into_view_if_needed()
        before = self.page.evaluate("scrollY")
        self.assertGreater(before, 100)

        self.page.evaluate(
            "window.done = new Promise((resolve) =>"
            " document.addEventListener('htmx:finally:request', resolve, { once: true })); 0"
        )
        button.click()
        self.page.evaluate("window.done.then(() => true)")

        expect(result).to_have_count(count)
        # A row that comes or goes above moves the page by its own height at most.
        self.assertAlmostEqual(self.page.evaluate("scrollY"), before, delta=100)

    def test_the_team(self):
        for number in range(ROWS):
            user = baker.make(User, username=f"user{number:02}")
            baker.make(Membership, user=user, site=self.site, role="author")
        self.open("team")

        self.button("Change the role of user10").click()
        self.page.get_by_role("combobox", name="Role of user10", exact=True).select_option("editor")
        self.assert_stays(self.button("Save the role"), self.page.get_by_text("Saved."))
        self.button("Remove user09").click()
        self.assert_stays(self.button("Remove from the team"), self.button("Remove user09"), 0)

    def test_a_new_invitation_link_comes_into_view(self):
        for number in range(ROWS):
            user = baker.make(User, username=f"user{number:02}")
            baker.make(Membership, user=user, site=self.site, role="author")
        self.open("team")

        self.page.get_by_text("Invite a person").click()
        self.page.get_by_label("Whom is the link for?").fill("Bob")
        self.button("Create an invitation").click()

        expect(self.page.locator("[data-invitation-link]")).to_be_in_viewport()

    def test_the_tags(self):
        for number in range(ROWS):
            Tag.objects.create(site=self.site, name=f"tag{number:02}", slug=f"tag{number:02}")
        self.open("tags")

        self.button("Delete tag05").click()
        self.assert_stays(self.button("Delete for good"), self.button("Delete tag05"), 0)

    def test_the_media(self):
        for number in range(ROWS):
            stored_image(self.site, self.admin, image_file((40 + number, 30)))
        self.open("media")

        rows = self.page.get_by_role("main").get_by_role("listitem")
        rows.nth(8).get_by_role("checkbox").check()
        self.assert_stays(self.button("Move to the trash"), rows, ROWS - 1)

    def test_the_menus(self):
        for number in range(ROWS):
            fields = {"title": f"Link {number}", "url": "https://sea.example/"}
            Link.objects.create(site=self.site, place="menu", position=number, **fields)
        self.open("menu_settings")

        self.assert_stays(self.button("Move Link 11 up"), self.button("Move Link 11 down"))

        # The error stands at its field, far below the top.
        footer = self.page.get_by_role("region", name="Footer")
        footer.get_by_text("New link").click()
        error = footer.get_by_text("Choose a page or enter an address.")
        self.assert_stays(footer.get_by_role("button", name="Add the link"), error)
        expect(error).to_be_in_viewport()

    def test_a_message_far_below_the_top(self):
        self.open("card_settings")
        saved = self.page.get_by_text("Saved.")
        self.assert_stays(self.button("Save the preview images"), saved)
        expect(saved).to_be_in_viewport()

    def test_the_other_forms_of_a_page_keep_their_input(self):
        for number in range(3):
            fields = {"title": f"Link {number}", "url": "https://sea.example/"}
            Link.objects.create(site=self.site, place="menu", position=number, **fields)
        self.open("menu_settings")
        page = self.page
        menu, footer = (page.get_by_role("region", name=name) for name in ("Main menu", "Footer"))
        for place in (menu, footer):
            place.get_by_text("New link").click()
            place.get_by_label("Address").fill("half.exam")

        steps = page.evaluate("history.length")
        self.button("Move Link 2 up").click()
        expect(menu.get_by_role("listitem").nth(1)).to_contain_text("Link 2")
        self.button("Remove Link 0").click()
        expect(menu.get_by_role("listitem")).to_have_count(2)
        expect(menu.get_by_label("Address")).to_have_value("half.exam")

        menu.get_by_label("Text").fill("Half")
        menu.get_by_role("button", name="Add the link").click()
        expect(menu.get_by_role("listitem")).to_have_count(3)
        expect(footer.get_by_label("Address")).to_have_value("half.exam")
        # The way back leads to the page before, not through each change.
        self.assertEqual(page.evaluate("history.length"), steps)

        self.open("look_settings")
        page.get_by_role("checkbox", name="Cover images").check()
        expect(page.get_by_text("Saved.")).to_be_visible()
        self.button("Use Plain").click()
        expect(self.button("Use Plain")).to_have_count(0)
        expect(page.get_by_role("checkbox", name="Cover images")).to_be_checked()
        self.site.refresh_from_db()
        self.assertTrue(self.site.shows_covers)
        self.assertEqual(self.site.theme, "plain")

    def test_a_section_missing_in_the_answer_loads_the_page_anew(self):
        fields = {"site": self.site, "place": "menu", "url": "https://sea.example/"}
        links = [Link.objects.create(title=f"Link {n}", position=n, **fields) for n in range(2)]
        self.open("menu_settings")
        rows = self.page.get_by_role("region", name="Main menu").get_by_role("listitem")

        # Another tab has removed the link meanwhile, so the answer is an error page.
        links[0].delete()
        self.button("Remove Link 0").click()
        expect(rows).to_have_count(1)
        expect(rows).to_contain_text("Link 1")
        # Before the new page has its scripts, the browser would send the form itself.
        self.page.wait_for_load_state()

        self.page.context.clear_cookies(name=settings.SESSION_COOKIE_NAME)
        self.button("Remove Link 1").click()
        self.page.wait_for_url("**/?next=" + reverse("menu_settings", args=["ada"]))
        self.assertTrue(Link.objects.filter(title="Link 1").exists())

    def test_another_page_starts_at_the_top(self):
        page = self.page
        page.set_viewport_size({"width": 1000, "height": 100})
        page.goto(self.url(reverse("new_site")))
        page.get_by_label("Name").fill("Bob")
        page.get_by_label("Domain").fill("bob.example")
        self.button("Create the site").scroll_into_view_if_needed()
        self.assertGreater(page.evaluate("scrollY"), 100)

        self.button("Create the site").click()

        page.wait_for_url(self.url(reverse("site", args=["bob"])))
        expect(page.get_by_role("heading", level=1)).to_be_in_viewport()
        self.assertGreater(page.evaluate("document.documentElement.scrollHeight"), 200)
        self.assertEqual(page.evaluate("scrollY"), 0)
