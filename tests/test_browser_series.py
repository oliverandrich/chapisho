# SPDX-License-Identifier: AGPL-3.0-or-later
"""The box of a series in the editor and on the blog, and the order of its parts."""

import re

from django.utils.text import slugify
from playwright.sync_api import expect

from chapisho.models import Domain, Membership, Post, Series
from tests.entries import make_entry
from tests.test_browser_editor import EditorCase
from tests.test_writing import written


class SeriesTest(EditorCase):
    def setUp(self):
        super().setUp()
        Domain.objects.create(site=self.site, host="ada.localhost", is_primary=True)
        self.first = self.part("First")

    def part(self, title: str) -> Post:
        post = make_entry(
            Post,
            site=self.site,
            author=self.user,
            draft__title=title,
            slug=slugify(title),
            draft__revision=1,
        )
        post.draft.content = written(f"Words of {title}")
        post.draft.save()
        post.publish()
        post.set_series("Walks")
        post.save()
        return post

    def test_from_the_details_to_the_blog(self):
        page = self.page
        details = page.locator("#details-form")
        post = make_entry(
            Post,
            site=self.site,
            author=self.user,
            draft__title="Second",
            draft__content=written("Text"),
            draft__revision=1,
        )
        self.open(post)
        page.get_by_role("button", name="Details").click()
        # Few posts belong to a series, so the choice waits behind a line that opens it.
        choice = page.get_by_label("Series", exact=True)
        expect(choice).to_be_hidden()
        line = details.locator("summary").filter(has_text="Series")
        expect(line).to_have_text("Series", use_inner_text=True)
        line.click()
        name = page.get_by_label("Name of the new series")
        expect(name).to_be_hidden()
        choice.select_option("New series …")
        expect(name).to_be_visible()

        # A refused form shows the error.
        details.get_by_role("button", name="Save the details").click()
        expect(page.get_by_text("A new series needs a name.")).to_be_visible()

        choice.select_option("Walks")
        expect(name).to_be_hidden()
        # The closed line names the choice, also before it is saved.
        expect(line).to_have_text("Series", use_inner_text=True)
        line.click()
        expect(line).to_have_text("Series: Walks", use_inner_text=True)
        details.get_by_role("button", name="Publish").click()
        expect(page.get_by_text("Published.", exact=True)).to_be_visible()
        expect(line).to_have_text("Series: Walks", use_inner_text=True)
        expect(choice).to_be_hidden()

        # The box moves from the end to the place that somebody chose.
        self.open(post)
        self.text.click()
        page.keyboard.press("Enter")
        self.insert("series")
        block = page.locator('[data-block="series"]')
        block.get_by_role("button", name="Move up").click()
        expect(block.get_by_role("listitem")).to_have_text(["First", "Second"])
        self.saved(post)
        self.open_details()
        details.get_by_role("button", name="Update").click()
        expect(page.get_by_text("Updated. Readers see the new text.")).to_be_visible()

        post.refresh_from_db()
        page.goto(self.url(f"/{post.address}/").replace("localhost", "ada.localhost"))
        box = page.get_by_role("navigation", name="Series")
        expect(box).to_have_count(1)
        expect(box.locator("li")).to_have_text(["First", "Second"])
        expect(page.locator(".e-content > :first-child")).to_have_class("series")
        box.get_by_role("link", name="First").click()
        expect(page.get_by_text("Words of First")).to_be_visible()
        page.get_by_role("link", name="Walks").click()
        expect(page.get_by_role("heading", name="Walks")).to_be_visible()

    def test_the_plus_opens_the_form_for_a_new_series(self):
        Membership.objects.update(role="editor")
        page = self.page
        page.goto(self.url("/studio/sites/ada/series/"))
        page.get_by_text("New series", exact=True).click()
        page.get_by_label("Name").fill("By bike")
        page.get_by_role("button", name="Add the series").click()
        expect(page.get_by_role("link", name="By bike")).to_be_visible()
        expect(page.get_by_label("Name")).to_be_hidden()

    def test_the_arrows_order_the_parts_and_keep_the_input(self):
        Membership.objects.update(role="editor")
        self.part("Second")
        page = self.page
        page.goto(self.url(f"/studio/sites/ada/series/{Series.objects.get().pk}/"))
        description = page.get_by_label("Description")
        description.click()
        page.keyboard.type("Not saved")
        page.get_by_role("button", name="Move Second up").click()
        parts = page.locator("#parts li a")
        expect(parts).to_have_text(["Second", "First"])
        expect(description).to_have_text("Not saved")
        expect(page).to_have_url(re.compile(r"/series/\d+/$"))
