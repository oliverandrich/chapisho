# SPDX-License-Identifier: AGPL-3.0-or-later
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from model_bakery import baker
from playwright.sync_api import FilePayload, Route, expect

from chapisho.models import Domain, Image, Post, Site
from tests.entries import make_entry
from tests.test_browser_editor import EditorCase
from tests.utils import image_file, stored_image


class CoverTest(EditorCase):
    def setUp(self):
        super().setUp()
        Site.objects.filter(pk=self.site.pk).update(shows_covers=True)
        self.section = self.page.get_by_role("region", name="Cover image")
        self.picture = self.section.locator("img")

    def choose(self, button: str, size: tuple[int, int] = (1200, 800)) -> None:
        file: FilePayload = {
            "name": "a.jpg",
            "mimeType": "image/jpeg",
            "buffer": image_file(size).read(),
        }
        with self.page.expect_file_chooser() as chooser:
            self.section.get_by_role("button", name=button).click()
        chooser.value.set_files(file)

    def cover(self, post: Post) -> dict:
        expect(self.section).to_have_attribute("aria-busy", "false")
        self.saved(post)
        return post.draft.cover

    def test_a_cover_is_added_described_and_removed(self):
        post = self.new_post()
        self.choose("Upload")
        expect(self.picture).to_have_js_property("naturalWidth", 1200)
        self.section.get_by_label("Caption").fill("At six")
        label = self.section.get_by_role("button", name="Alt text missing")
        expect(label).to_be_visible()
        self.picture.click()
        self.describe_image(self.section, "Fog")
        expect(label).to_be_hidden()
        cover = self.cover(post)
        first = Image.objects.get()
        self.assertEqual(cover, {"image": first.pk, "caption": "At six"})
        self.assertEqual(first.alt, "Fog")

        # The page draws it before any script runs.
        self.open(post)
        expect(self.picture).to_be_visible()
        expect(self.section.get_by_label("Caption")).to_have_value("At six")
        expect(self.picture).to_have_attribute("alt", "Fog")
        self.assertEqual(self.cover(post)["image"], first.pk)

        # Its bar appears with a click, as the one of a block in the text does.
        remove = self.section.get_by_role("button", name="Remove image")
        expect(remove).to_be_hidden()
        self.picture.click()
        remove.click()
        expect(self.picture).to_be_hidden()
        self.assertEqual(self.cover(post), {})
        expect(self.section.get_by_role("button", name="Upload")).to_be_focused()

    def test_a_selected_cover_looks_like_a_selected_block(self):
        post = self.new_post()
        self.text.click()
        self.insert("image")
        self.upload("a.jpg")
        self.choose("Upload")
        self.cover(post)

        block = self.page.locator("[data-block=image]")
        looks = []
        for image in (block.locator("img"), self.picture):
            # The bar is above the image, which may be as high as the window.
            image.evaluate("(node) => node.scrollIntoView({ block: 'center' })")
            image.click()
            frames = self.page.locator(".block-frame").evaluate_all(
                """(nodes) => nodes
                    .map((node) => [node, getComputedStyle(node).outlineColor])
                    .filter(([node]) => node.checkVisibility())
                    .filter(([, color]) => color !== "rgba(0, 0, 0, 0)")
                    .map(([, color]) => color)"""
            )
            self.assertEqual(len(frames), 1)
            bar = self.page.get_by_role("toolbar")
            expect(bar).to_have_count(1)
            box, header = bar.bounding_box(), self.page.get_by_role("banner").bounding_box()
            assert box and header
            self.assertGreaterEqual(box["y"], header["y"] + header["height"])
            # The frame of the bar has the colour of the frame around its image.
            self.assertIn(frames[0], bar.evaluate("(node) => getComputedStyle(node).boxShadow"))
            looks.append(frames)
        self.assertEqual(*looks)

    def test_a_refused_file_is_explained(self):
        post = self.new_post()
        with self.page.expect_file_chooser() as chooser:
            self.section.get_by_role("button", name="Upload").click()
        chooser.value.set_files({"name": "a.jpg", "mimeType": "image/jpeg", "buffer": b"x"})
        expect(self.section.get_by_role("alert")).to_contain_text("no image")
        expect(self.section.get_by_role("button", name="Upload")).to_be_visible()
        self.assertEqual(self.cover(post), {})

    def test_a_file_dropped_above_the_text_becomes_the_cover(self):
        post = self.new_post()
        numbers = []
        for selector in ("#cover", "[data-title]", "#cover img"):
            with self.subTest(selector=selector):
                self.drop(selector, "JPEG")
                expect(self.section).to_have_attribute("aria-busy", "false")
                expect(self.picture).to_be_visible()
                numbers.append(self.cover(post)["image"])
                self.assertEqual(numbers[-1], Image.objects.latest("pk").pk)
        self.assertEqual(len(set(numbers)), 3)

        # The text keeps the files that somebody drops there.
        self.drop("#text", "JPEG")
        expect(self.page.locator("[data-block=image]")).to_be_visible()
        self.assertEqual(self.cover(post)["image"], numbers[-1])

    def test_a_real_drop_reaches_one_place_only(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name, "a.jpg")
        path.write_bytes(image_file((600, 400)).read())

        # The image takes the place of the empty paragraph before the event reaches the page.
        post = self.new_post()
        expect(self.text).to_have_attribute("contenteditable", "true")
        self.drag(self.text.locator("p"), path, "dragEnter", "dragOver", "drop")
        expect(self.page.locator("[data-block=image] img")).to_be_visible()
        self.assertEqual(self.cover(post), {})
        self.assertEqual(Image.objects.count(), 1)

        path.write_bytes(image_file((600, 400), red=90).read())
        self.drag(self.page.get_by_label("Title"), path, "dragEnter", "dragOver", "drop")
        expect(self.picture).to_be_visible()
        self.assertEqual(self.cover(post)["image"], Image.objects.latest("pk").pk)
        self.assertEqual(Image.objects.count(), 2)

    def test_an_image_dragged_out_of_the_text_is_no_cover(self):
        post = self.new_post()
        # Chrome gives an image of a page as a file too, next to its HTML. Playwright leaves it out.
        self.page.evaluate(
            """() => {
                const data = new DataTransfer();
                data.items.add(new File(["x"], "a.jpg", { type: "image/jpeg" }));
                data.setData("text/html", "<img>");
                const options = { dataTransfer: data, bubbles: true, cancelable: true };
                const title = document.querySelector("[data-title]");
                title.dispatchEvent(new DragEvent("drop", options));
            }"""
        )
        # An upload would end with a message, since the file is no image.
        self.page.wait_for_timeout(500)
        expect(self.section.get_by_role("alert")).to_have_count(0)
        self.assertEqual(self.cover(post), {})

    def test_the_place_for_a_dropped_file_is_marked(self):
        self.new_post()
        drag = """(name) => {
            const data = new DataTransfer();
            data.items.add(new File(["x"], "a.jpg", { type: "image/jpeg" }));
            const options = { dataTransfer: data, bubbles: true, cancelable: true };
            document.querySelector("[data-title]").dispatchEvent(new DragEvent(name, options));
        }"""
        for name, expected in (("dragover", "dashed"), ("dragleave", "none")):
            with self.subTest(name):
                self.page.evaluate(drag, name)
                expect(self.section).to_have_css("outline-style", expected)

    def test_publishing_waits_for_the_upload(self):
        self.new_post()
        held: list[Route] = []
        self.page.route("**/images/", held.append)
        self.choose("Upload")
        expect(self.section).to_have_attribute("aria-busy", "true")

        self.page.get_by_role("button", name="Details").click()
        self.page.get_by_role("button", name="Publish", exact=True).last.click()
        expect(self.page.locator("#save-problem")).to_contain_text("still uploading")
        held[0].continue_()
        expect(self.section).to_have_attribute("aria-busy", "false")
        expect(self.page.locator("#save-problem")).to_be_empty()

    def test_a_new_cover_does_not_take_the_old_description(self):
        old = stored_image(self.site, self.user, image_file((900, 600)))
        Image.objects.filter(pk=old.pk).update(alt="Fog")
        cover = {"image": old.pk, "caption": ""}
        post = make_entry(Post, site=self.site, author=self.user, draft__cover=cover)
        self.open(post)
        expect(self.picture).to_have_attribute("alt", "Fog")

        self.drop("[data-title]", "JPEG")
        expect(self.picture).to_have_attribute("alt", "")
        self.assertNotEqual(self.cover(post)["image"], old.pk)
        self.assertEqual(sorted(Image.objects.values_list("alt", flat=True)), ["", "Fog"])

    def test_a_caption_typed_before_the_scripts_arrive_is_saved(self):
        image = baker.make(
            Image, site=self.site, file="images/x.jpg", width=4, height=3, uploaded_by=self.user
        )
        cover = {"image": image.pk, "caption": ""}
        post = make_entry(Post, site=self.site, author=self.user, draft__cover=cover)
        held: list[Route] = []
        self.page.route("**/lexical.mjs", held.append)
        self.page.goto(self.url(f"/studio/sites/ada/posts/{post.pk}/"), wait_until="commit")
        self.section.get_by_label("Caption").fill("Early")

        while not held:
            self.page.wait_for_timeout(20)
        held[0].continue_()
        expect(self.page.locator("#save-state")).to_have_text("Saved")
        post.refresh_from_db()
        self.assertEqual(post.draft.cover, cover | {"caption": "Early"})

    def test_a_cover_deleted_meanwhile_can_be_removed(self):
        post = make_entry(
            Post, site=self.site, author=self.user, draft__cover={"image": 1, "caption": ""}
        )
        self.open(post)
        expect(self.section.get_by_role("alert")).to_contain_text("no longer exists")
        self.section.get_by_role("button", name="Remove image").click()
        expect(self.section.get_by_role("alert")).to_have_count(0)
        self.assertEqual(self.cover(post), {})

    def test_readers_see_the_published_cover(self):
        Domain.objects.create(site=self.site, host="ada.localhost", is_primary=True)
        post = self.new_post()
        self.page.get_by_label("Title").fill("Morning")
        self.page.get_by_role("textbox", name="Content").click()
        self.page.keyboard.type("Some words")
        self.choose("Upload", (1600, 900))
        self.section.get_by_label("Caption").fill("At six")
        self.cover(post)

        # Nobody has described it yet, which stops the publication.
        self.page.get_by_role("banner").get_by_role("button", name="Publish").click()
        panel = self.page.get_by_role("complementary", name="Details")
        panel.get_by_role("button", name="Publish", exact=True).click()
        expect(panel.get_by_text("1 image has no alt text yet.")).to_be_visible()
        panel.get_by_role("button", name="Close").click()
        self.section.get_by_role("button", name="Alt text missing").click()
        self.save_description("Fog")

        # The panel offers the cover as the image for other sites.
        self.page.get_by_role("banner").get_by_role("button", name="Publish").click()
        panel = self.page.get_by_role("complementary", name="Details")
        expect(panel.get_by_role("button", name="Image 1")).to_be_visible()
        panel.get_by_role("button", name="Publish", exact=True).click()
        expect(self.page.locator("p[role=status]")).to_have_text("Published.")

        post.refresh_from_db()
        port = urlsplit(self.live_server_url).port
        self.page.goto(f"http://ada.localhost:{port}/{post.address}/")
        figure = self.page.get_by_role("article").get_by_role("figure")
        expect(figure).to_contain_text("At six")
        # It is wider than the text.
        width = "(image) => image.decode().then(() => image.clientWidth)"
        self.assertEqual(figure.locator("img").evaluate(width), 1020)
