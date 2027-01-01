# SPDX-License-Identifier: AGPL-3.0-or-later
"""Two windows with the same entry, of one person and of two."""

from datetime import timedelta

from django.conf import settings
from django.utils import timezone
from ithibati.testing import sign_in_confirmed
from model_bakery import baker
from playwright.sync_api import APIResponse, Page, Route, expect

from chapisho.models import Membership, User
from tests.entries import update_draft
from tests.test_browser_editor import EditorCase


class LockTest(EditorCase):
    def setUp(self):
        super().setUp()
        self.post = self.new_post()
        self.ready(self.page)

    def ready(self, page: Page) -> None:
        expect(page.locator("#text")).to_have_attribute("contenteditable", "true")

    def second(self) -> Page:
        other = self.context.new_page()
        other.goto(self.page.url)
        return other

    def type(self, page: Page, text: str) -> None:
        page.locator("#text").click()
        page.keyboard.type(text)
        page.keyboard.press("ControlOrMeta+s")

    def test_a_second_tab_shows_the_text_and_can_take_over(self):
        self.type(self.page, "mine")
        expect(self.page.locator("#save-state")).to_have_text("Saved")
        other = self.second()
        expect(other.get_by_text("you have been editing this in another window")).to_be_visible()
        expect(other.locator(".entry-text")).to_have_text("mine")
        expect(other.locator("#text")).to_have_count(0)

        other.get_by_role("button", name="Continue here").click()
        self.ready(other)
        self.type(other, "Now ")
        expect(other.locator("#save-state")).to_have_text("Saved")

        # The first tab notices it, and its text stays there to be copied.
        self.type(self.page, " lost")
        expect(self.page.locator("#save-problem")).to_contain_text("open in another window now")
        expect(self.page.locator("#text")).to_have_attribute("contenteditable", "false")
        expect(self.page.locator("#text")).to_contain_text("lost")
        self.post.refresh_from_db()
        self.assertNotIn("lost", str(self.post.draft.content))

    def test_an_idle_tab_notices_it_without_a_save(self):
        # The clock has to be there before the page sets its interval.
        self.page.clock.install()
        self.page.reload()
        self.ready(self.page)
        now = timezone.now()
        update_draft(self.post, window="other", held_by=self.user, held_since=now, seen_at=now)
        self.page.clock.run_for(31_000)
        expect(self.page.locator("#save-problem")).to_contain_text("open in another window now")

    def test_a_window_that_lost_the_entry_never_gets_it_back(self):
        self.page.clock.install()
        self.page.reload()
        self.ready(self.page)
        now = timezone.now()
        update_draft(self.post, window="other", held_by=self.user, held_since=now, seen_at=now)
        self.type(self.page, "late")
        expect(self.page.locator("#save-problem")).to_contain_text("open in another window now")

        # The other window closes without a change, so the revision is still the same.
        update_draft(self.post, window="", held_by=None, held_since=None, seen_at=None)
        self.page.clock.run_for(61_000)
        self.wait_for_requests()
        self.post.draft.refresh_from_db()
        self.assertEqual(self.post.draft.window, "")

    def test_a_reload_and_a_publication_keep_the_lock(self):
        self.page.reload()
        self.ready(self.page)
        self.type(self.page, "Text")
        expect(self.page.locator("#save-state")).to_have_text("Saved")
        self.open_details()
        self.page.get_by_role("button", name="Publish", exact=True).click()
        expect(self.page.get_by_text("Published.", exact=True)).to_be_visible()
        self.ready(self.page)

    def test_leaving_frees_the_entry(self):
        address = self.page.url
        self.type(self.page, "last words")
        self.page.get_by_role("link", name="Posts").click()
        self.page.wait_for_url("**/posts/")
        self.wait_for_requests()
        self.post.refresh_from_db()
        self.assertIn("last words", str(self.post.draft.content))
        self.assertEqual(self.post.draft.window, "")

        self.page.go_back()
        self.ready(self.page)
        self.assertEqual(self.page.url, address)

    def test_somebody_else_waits_until_it_is_free(self):
        User.objects.filter(pk=self.user.pk).update(name="Ada")
        eve = baker.make(User)
        baker.make(Membership, user=eve, site=self.site, role="editor")
        other = self.new_page()
        sign_in_confirmed(self.client, eve)
        name = settings.SESSION_COOKIE_NAME
        cookie = {"name": name, "value": self.client.cookies[name].value}
        other.context.add_cookies([{**cookie, "url": self.live_server_url}])
        other.clock.install()
        other.goto(self.page.url)
        expect(other.get_by_text("Ada has been editing this")).to_be_visible()

        update_draft(self.post, seen_at=timezone.now() - timedelta(minutes=3))
        other.clock.run_for(11_000)
        other.get_by_role("link", name="Edit").click()
        self.ready(other)

    def test_only_the_text_waits_for_the_lock(self):
        held: list[Route] = []
        self.page.route("**/lock/", held.append)
        self.page.reload()
        # The script has replaced the plain field.
        self.open_details()
        tags = self.page.get_by_role("combobox", name="Tags")
        expect(tags).to_be_visible()
        expect(self.page.locator("#text")).not_to_have_attribute("contenteditable", "true")

        while len(held) < 2:
            self.page.wait_for_timeout(20)
        # The first one is that of the page before the reload.
        for route in held:
            route.continue_()
        self.ready(self.page)

    def open_without_an_answer(self) -> tuple[Route, APIResponse]:
        """The server gives the entry to the window, which does not learn it yet."""

        address = self.page.url
        self.page.goto(self.url("/studio/sites/ada/posts/"))
        answered: list[tuple[Route, APIResponse]] = []

        def keep_the_answer(route: Route) -> None:
            answered.append((route, route.fetch()))

        self.page.route("**/lock/", keep_the_answer, times=1)
        self.page.goto(address)
        while not answered:
            self.page.wait_for_timeout(20)
        expect(self.page.locator("#text")).not_to_have_attribute("contenteditable", "true")
        return answered[0]

    def test_a_button_pressed_early_waits_for_the_editor(self):
        self.type(self.page, "Some words")
        expect(self.page.locator("#save-state")).to_have_text("Saved")
        route, response = self.open_without_an_answer()
        self.page.locator("[data-title]").fill("Typed early")
        self.open_details()
        self.page.locator("#details").get_by_role("button", name="Publish").click()

        route.fulfill(response=response)
        expect(self.page.get_by_text("Published.")).to_be_visible()
        self.post.refresh_from_db()
        self.assertEqual(self.post.title, "Typed early")

    def test_leaving_before_the_editor_is_ready_frees_the_entry(self):
        address = self.page.url
        self.open_without_an_answer()

        # The page of another post takes the name that the first one left in the tab.
        self.new_post()
        self.page.goto(address)
        self.ready(self.page)

    def test_writing_goes_on_without_an_answer_about_the_lock(self):
        self.page.route("**/lock/", lambda route: route.abort())
        update_draft(self.post, window="")
        self.page.reload()
        self.ready(self.page)
        self.type(self.page, "offline")
        expect(self.page.locator("#save-state")).to_have_text("Saved")
