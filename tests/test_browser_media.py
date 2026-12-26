# SPDX-License-Identifier: AGPL-3.0-or-later
"""The media page of the studio, in Chromium."""

from django.test import override_settings
from model_bakery import baker
from playwright.sync_api import Locator, expect

from chapisho.models import Image, Membership, Post, Site, User
from tests.browser import BrowserTestCase


@override_settings(ROOT_URLCONF="chapisho.urls")
class SelectionTest(BrowserTestCase):
    def setUp(self):
        super().setUp()
        user = baker.make(User)
        self.site = Site.objects.create(name="Ada", slug="ada")
        baker.make(Membership, user=user, site=self.site, role="editor")
        # The newest one comes first.
        for name in ("tea 5", "sea 4", "tea 3", "sea 2", "tea 1"):
            baker.make(Image, site=self.site, name=name, file="images/x.jpg", width=4, height=3)
        self.use("tea 3")
        self.sign_in(user)
        self.page.goto(self.url("/sites/ada/media/"))
        self.bar = self.page.get_by_role("form", name="Selection")

    def use(self, name: str) -> None:
        image = {"type": "image", "image": Image.objects.get(name=name).pk}
        content = {"root": {"type": "root", "children": [image]}}
        baker.make(Post, site=self.site, title="Post", content=content, revision=1)

    def box(self, name: str) -> Locator:
        return self.page.get_by_role("checkbox", name=f"Select {name}")

    def button(self, name: str) -> Locator:
        return self.page.get_by_role("button", name=name, exact=True)

    def delete(self, count: int) -> None:
        self.button("Delete").click()
        self.button(f"Delete for good ({count})").click()

    def test_the_unused_images_go_at_once(self):
        page = self.page
        expect(self.bar).to_be_hidden()
        page.get_by_role("combobox", name="Use").select_option("Unused images")
        expect(page.get_by_role("status")).to_have_text("4 entries")
        self.box("tea 1").check()
        expect(self.bar).to_contain_text("1 selected")
        self.button("Select all").click()
        expect(self.bar).to_contain_text("4 selected")
        self.box("sea 2").uncheck()
        self.delete(3)

        expect(page.get_by_text("3 images are deleted.")).to_be_visible()
        expect(self.bar).to_be_hidden()
        self.assertEqual(set(Image.objects.values_list("name", flat=True)), {"tea 3", "sea 2"})
        expect(page).to_have_url(self.url("/sites/ada/media/?use=unused"))

    def test_the_selection_follows_the_list(self):
        self.box("tea 1").check()
        # A click with Shift selects everything since the last one.
        self.box("sea 4").click(modifiers=["Shift"])
        expect(self.bar).to_contain_text("4 selected")

        self.page.get_by_role("searchbox").fill("sea")
        expect(self.box("tea 1")).to_have_count(0)
        expect(self.bar).to_contain_text("2 selected")
        self.button("Clear the selection").click()
        expect(self.bar).to_be_hidden()

        self.page.get_by_role("searchbox").fill("tea")
        expect(self.box("tea 1")).to_be_visible()
        self.assertEqual(self.page.locator("input:checked").count(), 0)

    def test_the_range_includes_both_ends_in_each_direction(self):
        for first, last in (("tea 1", "sea 4"), ("sea 4", "tea 1")):
            with self.subTest(first=first):
                self.box("tea 5").check()
                self.button("Select all").click()
                self.box(first).uncheck()
                self.box(first).check()
                # The end was selected before, and the click takes the whole range away.
                self.box(last).click(modifiers=["Shift"])
                expect(self.bar).to_contain_text("1 selected")

    def test_enter_on_a_box_deletes_nothing(self):
        self.box("tea 1").check()
        self.box("tea 1").press("Enter")
        self.page.wait_for_timeout(300)
        expect(self.bar).to_contain_text("1 selected")
        self.assertEqual(Image.objects.count(), 5)

    def test_an_image_in_use_is_selected_but_stays(self):
        self.box("tea 3").check()
        self.button("Delete").click()
        expect(self.page.get_by_text("Images in use stay.")).to_be_visible()
        expect(self.button("Delete for good (0)")).to_be_disabled()
        self.page.keyboard.press("Escape")

        self.box("tea 1").check()
        expect(self.bar).to_contain_text("2 selected")
        # Somebody uses another one meanwhile.
        self.box("tea 5").check()
        self.use("tea 5")
        self.delete(2)
        expect(self.page.get_by_text("1 image is deleted.")).to_be_visible()
        expect(self.page.get_by_text("2 images are in use and stay.")).to_be_visible()
        self.assertEqual(Image.objects.count(), 4)

    def test_the_bar_stays_at_the_top_and_moves_nothing(self):
        page = self.page
        for width in (360, 1200):
            with self.subTest(width):
                page.set_viewport_size({"width": width, "height": 500})
                page.goto(self.url("/sites/ada/media/"), wait_until="networkidle")
                box = self.box("tea 5")
                before = box.bounding_box()
                box.evaluate("(node) => node.click()")
                self.assertEqual(box.bounding_box(), before)
                # Right at the top, above the heading or in place of the header of a phone.
                bar = self.bar.bounding_box()
                heading = page.get_by_role("heading", name="Media").bounding_box()
                assert bar and heading
                self.assertEqual(bar["y"], 0)
                self.assertLessEqual(bar["height"], heading["y"])

                page.evaluate("scrollTo(0, 99999)")
                self.assertEqual(self.bar.bounding_box(), bar)
                self.box("tea 1").check()
                expect(self.bar).to_contain_text("2 selected")
                self.assertEqual(page.evaluate("document.documentElement.scrollWidth"), width)
