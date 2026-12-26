# SPDX-License-Identifier: AGPL-3.0-or-later
from urllib.parse import urlsplit

from model_bakery import baker
from playwright.sync_api import FilePayload, Route, expect

from chapisho.models import Domain, Image, Post, Site
from tests.test_browser_editor import EditorCase
from tests.utils import image_file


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
        return post.cover

    def test_a_cover_is_added_described_replaced_and_removed(self):
        post = self.new_post()
        self.choose("Add a cover image")
        expect(self.picture).to_have_js_property("naturalWidth", 1200)
        self.section.get_by_label("Caption").fill("At six")
        self.section.get_by_label("Describe the image").fill("Fog")
        first = Image.objects.get()
        self.assertEqual(self.cover(post), {"image": first.pk, "alt": "Fog", "caption": "At six"})

        # The page draws it before any script runs.
        self.open(post)
        expect(self.picture).to_be_visible()
        expect(self.section.get_by_label("Caption")).to_have_value("At six")
        self.assertEqual(self.cover(post)["image"], first.pk)

        self.choose("Replace", (900, 900))
        expect(self.picture).to_have_attribute("height", "900")
        cover = self.cover(post)
        self.assertNotEqual(cover["image"], first.pk)
        self.assertEqual(cover["alt"], "Fog")

        self.section.get_by_role("button", name="Remove").click()
        expect(self.picture).to_be_hidden()
        self.assertEqual(self.cover(post), {})
        expect(self.section.get_by_role("button", name="Add a cover image")).to_be_focused()

    def test_a_refused_file_is_explained(self):
        post = self.new_post()
        with self.page.expect_file_chooser() as chooser:
            self.section.get_by_role("button", name="Add a cover image").click()
        chooser.value.set_files({"name": "a.jpg", "mimeType": "image/jpeg", "buffer": b"x"})
        expect(self.section.get_by_role("alert")).to_contain_text("no image")
        expect(self.section.get_by_role("button", name="Add a cover image")).to_be_visible()
        self.assertEqual(self.cover(post), {})

    def test_publishing_waits_for_the_upload(self):
        self.new_post()
        held: list[Route] = []
        self.page.route("**/images/", held.append)
        self.choose("Add a cover image")
        expect(self.section).to_have_attribute("aria-busy", "true")

        self.page.get_by_role("button", name="Details").click()
        self.page.get_by_role("button", name="Save the details").click()
        expect(self.page.locator("#save-problem")).to_contain_text("still uploading")
        held[0].continue_()
        expect(self.section).to_have_attribute("aria-busy", "false")
        expect(self.page.locator("#save-problem")).to_be_empty()

    def test_a_caption_typed_before_the_scripts_arrive_is_saved(self):
        image = baker.make(Image, site=self.site, file="images/x.jpg", width=4, height=3)
        cover = {"image": image.pk, "alt": "", "caption": ""}
        post = Post.objects.create(site=self.site, author=self.user, cover=cover)
        held: list[Route] = []
        self.page.route("**/lexical.mjs", held.append)
        self.page.goto(self.url(f"/sites/ada/posts/{post.pk}/"), wait_until="commit")
        self.section.get_by_label("Caption").fill("Early")

        while not held:
            self.page.wait_for_timeout(20)
        held[0].continue_()
        expect(self.page.locator("#save-state")).to_have_text("Saved")
        post.refresh_from_db()
        self.assertEqual(post.cover, cover | {"caption": "Early"})

    def test_a_cover_deleted_meanwhile_can_be_removed(self):
        post = Post.objects.create(
            site=self.site, author=self.user, cover={"image": 1, "alt": "", "caption": ""}
        )
        self.open(post)
        expect(self.section.get_by_role("alert")).to_contain_text("no longer exists")
        self.section.get_by_role("button", name="Remove").click()
        expect(self.section.get_by_role("alert")).to_have_count(0)
        self.assertEqual(self.cover(post), {})

    def test_readers_see_the_published_cover(self):
        Domain.objects.create(site=self.site, host="ada.localhost", is_primary=True)
        post = self.new_post()
        self.page.get_by_label("Title").fill("Morning")
        self.choose("Add a cover image", (1600, 900))
        self.section.get_by_label("Caption").fill("At six")
        self.cover(post)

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
