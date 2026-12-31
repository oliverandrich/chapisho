# SPDX-License-Identifier: AGPL-3.0-or-later
"""Images of the media page in the editor, in Chromium."""

from playwright.sync_api import Locator, expect

from chapisho.models import Folder, Image, User
from tests.test_browser_editor import EditorCase


class PickerTest(EditorCase):
    def setUp(self):
        super().setUp()
        self.trips = Folder.objects.create(site=self.site, name="Trips")
        self.images = {
            name: Image.objects.create(
                site=self.site,
                name=name,
                file=f"images/{name}.jpg",
                width=width,
                height=800,
                uploaded_by=self.user,
                folder=self.trips if name == "sea" else None,
            )
            for name, width in (("icon", 100), ("tea", 1600), ("sea", 1600), ("lake", 1600))
        }
        Image.objects.create(site=self.site, name="theirs", file="images/x.jpg", width=4, height=3)
        self.dialog = self.page.get_by_role("dialog", name="Media")

    def button(self, name: str, where: Locator | None = None) -> Locator:
        return (where or self.page).get_by_role("button", name=name, exact=True)

    def tearDown(self):
        # Nothing was uploaded again.
        self.assertEqual(Image.objects.count(), 5)
        super().tearDown()

    def test_an_empty_block_offers_both_ways_alike(self):
        for block, hint in (
            ("image", "or drop an image here"),
            ("gallery", "or drop images here"),
        ):
            with self.subTest(block=block):
                self.new_post()
                self.text.click()
                self.insert(block)

                shown = self.page.locator(f"[data-block={block}]")
                upload = self.button("Upload", shown)
                library = self.button("From the media", shown)
                expect(shown.get_by_text(hint)).to_be_visible()
                looks = [
                    button.evaluate(
                        """(node) => {
                            const { width, height, top } = node.getBoundingClientRect();
                            const { color, font, borderColor } = getComputedStyle(node);
                            return [Math.round(width), height, top, color, font, borderColor];
                        }"""
                    )
                    for button in (upload, library)
                ]
                self.assertEqual(*looks)

    def test_an_image_comes_from_the_media(self):
        post = self.new_post()
        self.text.click()
        self.insert("image")
        self.button("From the media").click()

        expect(self.dialog.get_by_role("group", name="Images").get_by_role("button")).to_have_count(
            4
        )
        self.dialog.get_by_role("searchbox").fill("sea")
        expect(self.button("tea", self.dialog)).to_have_count(0)
        self.button("sea", self.dialog).click()

        expect(self.dialog).to_be_hidden()
        self.assertIn("images/sea.jpg", self.saved(post))
        self.assertEqual(post.draft.image_ids, {self.images["sea"].pk})

    def test_a_gallery_takes_several_in_the_order_of_the_clicks(self):
        post = self.new_post()
        self.text.click()
        self.insert("gallery")
        self.button("From the media").click()

        self.button("tea", self.dialog).click()
        # The choice stays while somebody looks into a folder.
        self.dialog.get_by_role("link", name="Trips").click()
        expect(self.button("tea", self.dialog)).to_have_count(0)
        self.button("sea", self.dialog).click()
        self.dialog.get_by_role("link", name="All").click()
        self.button("icon", self.dialog).click()
        expect(self.button("icon", self.dialog)).to_have_attribute("aria-pressed", "true")
        self.button("icon", self.dialog).click()
        self.button("Insert (2)", self.dialog).click()

        self.saved(post)
        [gallery] = [n for n in post.draft.content["root"]["children"] if n["type"] == "gallery"]
        expected = [self.images[name].pk for name in ("tea", "sea")]
        self.assertEqual([each["image"] for each in gallery["images"]], expected)

        # A gallery with images gets more from its bar.
        self.button("From the media").click()
        self.button("lake", self.dialog).click()
        self.button("Insert (1)", self.dialog).click()
        self.saved(post)
        self.assertEqual(post.draft.image_ids, {self.images[n].pk for n in ("tea", "sea", "lake")})

    def test_a_closed_dialog_changes_nothing(self):
        post = self.new_post()
        self.text.click()
        self.insert("gallery")
        self.button("From the media").click()
        self.button("tea", self.dialog).click()
        self.page.keyboard.press("Escape")
        expect(self.dialog).to_be_hidden()
        self.saved(post)
        self.assertEqual(post.draft.image_ids, set())

        # The next time nothing is chosen.
        self.button("From the media").click()
        expect(self.button("Insert (0)", self.dialog)).to_be_disabled()
        # A click beside the dialog closes it too.
        self.page.mouse.click(5, 300)
        expect(self.dialog).to_be_hidden()

    def test_the_cover_comes_from_the_media(self):
        self.site.shows_covers = True
        self.site.save()
        post = self.new_post()
        cover = self.page.get_by_role("region", name="Cover image")
        self.button("From the media", cover).click()
        self.button("tea", self.dialog).click()
        self.saved(post)
        self.assertEqual(post.draft.cover["image"], self.images["tea"].pk)

        # The new image is selected, so its bar is there.
        self.button("Remove image", cover).click()
        self.button("From the media", cover).click()
        self.button("sea", self.dialog).click()
        self.saved(post)
        self.assertEqual(post.draft.cover["image"], self.images["sea"].pk)

    def test_the_preview_image_comes_from_the_media(self):
        post = self.new_post()
        self.button("Details").click()
        panel = self.page.get_by_role("complementary", name="Details")
        self.button("From the media", panel).click()
        # Other sites need a larger one.
        expect(self.button("icon", self.dialog)).to_be_disabled()
        self.button("tea", self.dialog).click()

        # The panel is still open.
        expect(self.button("Image 1", panel)).to_have_attribute("aria-pressed", "true")
        self.button("Save the details", panel).click()
        expect(self.page.get_by_text("Saved.", exact=True)).to_be_visible()
        post.refresh_from_db()
        self.assertEqual(post.draft.card_image, self.images["tea"])

    def test_a_lost_session_says_so(self):
        self.new_post()
        self.text.click()
        self.insert("image")
        User.objects.filter(pk=self.user.pk).update(is_active=False)
        self.button("From the media").click()
        expect(self.dialog.get_by_role("alert")).to_contain_text("The server does not answer.")
        self.button("Close", self.dialog).click()
        expect(self.dialog).to_be_hidden()

    def test_the_dialog_fits_on_a_phone(self):
        self.page.set_viewport_size({"width": 360, "height": 700})
        self.new_post()
        self.text.click()
        self.insert("image")
        self.button("From the media").click()
        expect(self.button("tea", self.dialog)).to_be_visible()
        box = self.dialog.bounding_box()
        assert box
        self.assertEqual((box["x"], box["y"], box["width"], box["height"]), (0, 0, 360, 700))
        self.assertEqual(self.page.evaluate("document.documentElement.scrollWidth"), 360)
