# SPDX-License-Identifier: AGPL-3.0-or-later
"""The media page of the studio, in Chromium."""

import re

from django.test import override_settings
from model_bakery import baker
from playwright.sync_api import Locator, expect

from chapisho.models import Folder, Image, Membership, Post, Site, User
from tests.entries import make_entry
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
        self.page.goto(self.url("/studio/sites/ada/media/"))
        self.bar = self.page.get_by_role("form", name="Selection")

    def use(self, name: str) -> None:
        image = {"type": "image", "image": Image.objects.get(name=name).pk}
        content = {"root": {"type": "root", "children": [image]}}
        make_entry(
            Post, site=self.site, draft__title="Post", draft__content=content, draft__revision=1
        )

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
        expect(page.locator("#hits")).to_have_text("4 results")
        self.box("tea 1").check()
        expect(self.bar).to_contain_text("1 selected")
        self.button("Select all").click()
        expect(self.bar).to_contain_text("4 selected")
        self.box("sea 2").uncheck()
        self.delete(3)

        expect(page.get_by_text("3 images are deleted.")).to_be_visible()
        expect(self.bar).to_be_hidden()
        self.assertEqual(set(Image.objects.values_list("name", flat=True)), {"tea 3", "sea 2"})
        expect(page).to_have_url(self.url("/studio/sites/ada/media/?use=unused"))

    def test_the_texts_of_an_image_are_edited_in_a_dialog(self):
        page = self.page
        page.get_by_role("searchbox").fill("tea")
        expect(page.locator("#hits")).to_have_text("3 results")
        self.box("tea 5").check()
        dialog = page.get_by_role("dialog", name="Image")
        page.get_by_role("link", name="tea 1").click()
        expect(dialog.get_by_label("Name")).to_have_value("tea 1")
        # The hint stands in the line of its label.
        credit = dialog.get_by_label("Credit", exact=True)
        expect(credit).to_have_accessible_description("Author, photographer")
        label = dialog.get_by_text("Credit", exact=True).bounding_box()
        hint = dialog.get_by_text("Author, photographer").bounding_box()
        assert label and hint
        self.assertGreater(hint["x"], label["x"] + label["width"])
        self.assertLess(hint["y"], label["y"] + label["height"])
        dialog.get_by_label("Description").fill("At six")
        dialog.get_by_label("Link of the credit").fill("https://example.org/")
        self.button("Save changes").click()

        # The dialog tells what is missing and keeps the rest.
        expect(dialog.get_by_text("The link needs a text.")).to_be_visible()
        expect(dialog.get_by_label("Description")).to_have_value("At six")
        dialog.get_by_label("Credit", exact=True).fill("Jane")
        self.button("Save changes").click()
        expect(dialog).to_be_hidden()
        expect(page.get_by_text("Saved.", exact=True)).to_be_visible()
        image = Image.objects.get(name="tea 1")
        self.assertEqual((image.alt, image.credit), ("At six", "Jane"))

        # The list is as it was.
        expect(page).to_have_url(self.url("/studio/sites/ada/media/?q=tea"))
        expect(self.box("tea 5")).to_be_checked()

        # The next image has its own texts, and closing drops them.
        page.get_by_role("link", name="tea 3").click()
        expect(dialog.get_by_label("Description")).to_have_value("")
        expect(dialog.get_by_role("link", name="Post")).to_be_visible()
        dialog.get_by_label("Description").fill("Lost")
        # A click beside the dialog closes it only while nothing is written.
        page.mouse.click(5, 300)
        expect(dialog).to_be_visible()
        self.button("Close").click()
        expect(dialog).to_be_hidden()
        page.get_by_role("link", name="tea 3").click()
        expect(dialog.get_by_label("Description")).to_have_value("")
        page.mouse.click(5, 300)
        expect(dialog).to_be_hidden()

    def test_the_dialog_has_its_button_at_the_bottom_right(self):
        page = self.page
        dialog = page.get_by_role("dialog", name="Image")
        for width in (360, 1200):
            with self.subTest(width):
                page.set_viewport_size({"width": width, "height": 600})
                page.goto(self.url("/studio/sites/ada/media/"))
                page.get_by_role("link", name="tea 3").click()
                expect(dialog.get_by_label("Name")).to_be_visible()

                # It is in sight although the dialog scrolls.
                self.assertTrue(dialog.evaluate("(node) => node.scrollHeight > node.clientHeight"))
                outer = dialog.bounding_box()
                button = self.button("Save changes").bounding_box()
                assert outer and button
                right = outer["x"] + outer["width"] - button["x"] - button["width"]
                bottom = outer["y"] + outer["height"] - button["y"] - button["height"]
                self.assertTrue(0 < right < 45 and 0 < bottom < 30, (right, bottom))

                image = dialog.locator("picture").bounding_box()
                uses = dialog.get_by_role("region", name="Used in").bounding_box()
                assert image and uses
                self.assertEqual(uses["x"], image["x"])
                self.assertGreater(uses["y"], image["y"] + image["height"])

    def test_a_text_that_was_not_saved_stays_in_the_dialog(self):
        page = self.page
        dialog = page.get_by_role("dialog", name="Image")
        page.get_by_role("link", name="tea 1").click()
        dialog.get_by_label("Description").fill("Fog")
        dialog.get_by_label("Link of the credit").fill("https://example.org/")
        self.button("Save changes").click()
        expect(dialog.get_by_text("The link needs a text.")).to_be_visible()
        # The answer holds the text, but nobody saved it.
        page.mouse.click(5, 300)
        expect(dialog).to_be_visible()

        # The answers after a sign-out and after an error hold no list.
        dialog.get_by_label("Credit", exact=True).fill("Jane")
        cookies = self.context.cookies()
        self.context.clear_cookies(name="sessionid")
        self.button("Save changes").click()
        expect(dialog.get_by_role("alert")).to_contain_text("Nothing was saved.")
        expect(dialog.get_by_label("Description")).to_have_value("Fog")
        expect(page.get_by_role("link", name="tea 5", include_hidden=True)).to_have_count(1)

        self.context.add_cookies([{**cookie} for cookie in cookies])  # type: ignore[arg-type]
        self.button("Save changes").click()
        expect(dialog).to_be_hidden()
        self.assertEqual(Image.objects.get(name="tea 1").alt, "Fog")

        page.get_by_role("link", name="tea 1").click()
        expect(dialog.get_by_label("Description")).to_have_value("Fog")
        expect(dialog.get_by_role("alert")).to_have_count(0)

    def test_escape_keeps_a_text_that_nobody_saved(self):
        page = self.page
        dialog = page.get_by_role("dialog", name="Image")
        page.get_by_role("link", name="tea 1").click()
        expect(dialog).to_be_visible()
        page.keyboard.press("Escape")
        expect(dialog).to_be_hidden()

        page.get_by_role("link", name="tea 1").click()
        dialog.get_by_label("Description").fill("Fog")
        # Browsers let a page refuse only some of these.
        for _press in range(4):
            page.keyboard.press("Escape")
            page.wait_for_timeout(50)
        expect(dialog).to_be_visible()
        expect(dialog.get_by_label("Description")).to_have_value("Fog")
        dialog.get_by_role("button", name="Close").click()
        expect(dialog).to_be_hidden()

    def test_an_image_deleted_meanwhile_opens_no_dialog(self):
        Image.objects.get(name="tea 1").delete()
        self.page.get_by_role("link", name="tea 1").click()
        expect(self.page.get_by_role("link", name="tea 1")).to_have_count(0)
        expect(self.page.get_by_role("link", name="tea 5")).to_be_visible()
        expect(self.page.get_by_role("dialog")).to_have_count(0)

    def test_an_image_has_a_page_of_its_own(self):
        image = Image.objects.get(name="tea 1")
        address = self.url(f"/studio/sites/ada/media/{image.pk}/?q=tea")
        self.page.set_viewport_size({"width": 1920, "height": 1000})
        self.page.goto(address)
        # The area of the image takes most of the room, up to the width that `sizes` names.
        box = self.page.get_by_role("main").locator("picture").bounding_box()
        assert box
        self.assertGreater(box["width"], 800)
        self.assertLessEqual(box["width"], 850)

        self.page.get_by_label("Link of the credit").fill("https://example.org/")
        self.button("Save changes").click()
        expect(self.page.get_by_text("The link needs a text.")).to_be_visible()
        expect(self.page.get_by_role("heading", name="Image")).to_be_visible()

        self.page.get_by_label("Credit", exact=True).fill("Jane")
        self.button("Save changes").click()
        expect(self.page).to_have_url(self.url("/studio/sites/ada/media/?q=tea"))
        expect(self.page.get_by_role("heading", name="Media")).to_be_visible()
        image.refresh_from_db()
        self.assertEqual(image.credit, "Jane")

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
                page.goto(self.url("/studio/sites/ada/media/"), wait_until="networkidle")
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

    def test_small_tiles_keep_the_selection(self):
        image = self.page.locator("li img").first
        width = image.evaluate("(node) => node.clientWidth")
        self.box("tea 1").check()
        self.button("Small tiles").click()
        expect(self.button("Small tiles")).to_have_attribute("aria-pressed", "true")
        self.assertLess(image.evaluate("(node) => node.clientWidth"), width)
        expect(self.bar).to_contain_text("1 selected")

    def test_the_list_opens_the_dialog_and_keeps_the_selection(self):
        page = self.page
        self.box("tea 1").check()
        self.button("List").click()
        expect(self.button("List")).to_have_attribute("aria-pressed", "true")
        expect(self.bar).to_contain_text("1 selected")

        # The whole row opens the dialog, and its box does not.
        row = page.get_by_role("listitem").filter(has_text="tea 3")
        box = row.bounding_box()
        assert box
        row.click(position={"x": box["width"] - 8, "y": box["height"] / 2})
        dialog = page.get_by_role("dialog", name="Image")
        expect(dialog.get_by_role("link", name="Post")).to_be_visible()
        dialog.get_by_label("Description").fill("At six")
        self.button("Save changes").click()
        expect(dialog).to_be_hidden()
        expect(self.button("List")).to_have_attribute("aria-pressed", "true")
        expect(self.box("tea 1")).to_be_checked()

        page.set_viewport_size({"width": 360, "height": 640})
        self.assertEqual(page.evaluate("document.documentElement.scrollWidth"), 360)

    def test_images_move_into_folders(self):
        page = self.page
        self.box("tea 1").check()
        self.box("tea 3").check()
        self.button("Move").click()
        page.get_by_label("New folder").fill("Trips")
        # This Enter only ends the input of a word, such as in Japanese.
        page.get_by_label("New folder").evaluate(
            """(node) => node.dispatchEvent(new KeyboardEvent("keydown",
                { key: "Enter", isComposing: true, bubbles: true, cancelable: true }))"""
        )
        page.wait_for_timeout(300)
        self.assertFalse(Folder.objects.exists())

        # Enter creates the folder. It neither deletes nor does nothing.
        page.get_by_label("New folder").press("Enter")
        expect(page.get_by_text("2 images are moved to “Trips”.")).to_be_visible()

        page.get_by_role("link", name="Trips").click()
        expect(page.get_by_role("checkbox")).to_have_count(2)
        page.get_by_role("searchbox").fill("tea 1")
        expect(page.get_by_text("1 result")).to_be_visible()
        expect(page).to_have_url(re.compile("folder="))

        # The filters go, and the folder stays.
        page.get_by_role("link", name="Reset the filters").click()
        expect(page.get_by_role("checkbox")).to_have_count(2)
        expect(page).to_have_url(re.compile("folder="))

        self.box("tea 1").check()
        self.button("Move").click()
        self.button("No folder").click()
        expect(page.get_by_text("1 image is in no folder now.")).to_be_visible()
        self.assertEqual(Image.objects.get(folder__name="Trips").name, "tea 3")

    def test_a_folder_is_created_renamed_and_deleted(self):
        page = self.page
        self.button("New folder").click()
        page.get_by_label("Name of the folder").fill("Trips")
        self.button("Create the folder").click()
        expect(page.get_by_text("This folder is empty.")).to_be_visible()

        self.button("Change the folder Trips").click()
        page.locator("#change-folder").get_by_label("Name of the folder").fill("Travel")
        self.button("Save the name").click()
        expect(page.get_by_role("link", name="Travel")).to_be_visible()

        self.button("Change the folder Travel").click()
        self.button("Delete the folder").click()
        expect(page.get_by_role("link", name="Travel")).to_have_count(0)
        self.assertEqual(Image.objects.count(), 5)
