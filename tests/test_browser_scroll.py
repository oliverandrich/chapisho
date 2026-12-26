# SPDX-License-Identifier: AGPL-3.0-or-later
"""A form that leads back to its page leaves it where it is, in Chromium."""

from tempfile import TemporaryDirectory

from django.test import override_settings
from django.urls import reverse
from model_bakery import baker
from playwright.sync_api import Locator, expect

from chapisho import images
from chapisho.models import Link, Membership, Site, Tag, User
from tests.browser import BrowserTestCase
from tests.utils import image_file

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

        self.page.get_by_role("combobox", name="Role of user10", exact=True).select_option("editor")
        self.assert_stays(self.button("Change the role of user10"), self.page.get_by_text("Saved."))
        self.assert_stays(self.button("Remove user09"), self.button("Remove user09"), 0)

    def test_a_new_invitation_link_comes_into_view(self):
        for number in range(ROWS):
            user = baker.make(User, username=f"user{number:02}")
            baker.make(Membership, user=user, site=self.site, role="author")
        self.open("team")

        self.page.get_by_label("Whom is the link for?").fill("Bob")
        self.button("Create an invitation").click()

        expect(self.page.locator("[data-invitation-link]")).to_be_in_viewport()

    def test_the_tags(self):
        for number in range(ROWS):
            Tag.objects.create(site=self.site, name=f"tag{number:02}", slug=f"tag{number:02}")
        self.open("tags")

        self.page.locator("summary", has_text="Rename").nth(5).click()
        self.page.get_by_role("textbox").last.fill("Sea")
        self.assert_stays(self.button("Save the name"), self.page.get_by_text("Sea", exact=True))

    def test_the_media(self):
        for _number in range(ROWS):
            images.store(self.site, self.admin, image_file())
        self.open("media")

        self.page.locator("summary", has_text="Delete").nth(8).click()
        rows = self.page.get_by_role("main").get_by_role("listitem")
        self.assert_stays(self.button("Delete for good"), rows, ROWS - 1)

    def test_the_settings(self):
        for number in range(3):
            fields = {"title": f"Link {number}", "url": "https://sea.example/"}
            Link.objects.create(site=self.site, place="menu", position=number, **fields)
        self.open("site_settings")

        saved = self.page.get_by_text("Saved.")
        steps = self.page.evaluate("history.length")
        self.assert_stays(self.button("Move Link 2 up"), self.button("Move Link 2 down"))
        self.assertEqual(self.page.evaluate("history.length"), steps)
        self.assert_stays(self.button("Save the choice"), saved)
        expect(saved).to_be_in_viewport()

        # The error stands at its field, far below the top.
        self.assert_stays(
            self.button("Add the domain"), self.page.get_by_text("This field is required.")
        )
        expect(self.page.get_by_text("This field is required.")).to_be_in_viewport()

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
