# SPDX-License-Identifier: AGPL-3.0-or-later
"""The block for a page of another site."""

from unittest import mock

from playwright.sync_api import expect

from chapisho import bookmarks
from chapisho.microformats import Preview
from chapisho.models import Image, Post
from tests.entries import make_entry
from tests.test_browser_editor import EditorCase
from tests.test_media import showing
from tests.utils import image_file

URL = "https://sea.example/boats"
CARD = {"type": "bookmark", "url": URL, "title": "Old", "description": "", "site": "The Sea"}


class BookmarkTest(EditorCase):
    def setUp(self):
        super().setUp()
        # No test asks a real site.
        page = mock.patch.object(bookmarks, "read_page", side_effect=self.read_page)
        image = mock.patch.object(bookmarks, "read_image", side_effect=lambda *_args: self.data)
        for each in (page, image):
            each.start()
            self.addCleanup(each.stop)
        self.is_there = True
        self.preview = Preview("Boats", "All about boats.", "The Sea", "")
        self.data = image_file((1200, 630)).read()

        self.block = self.page.locator("[data-block=bookmark]")
        self.title = self.page.get_by_label("Title of the page")
        self.image = self.block.locator("img")

    def read_page(self, url: str, deadline: float) -> Preview:
        if not self.is_there:
            raise OSError("The site does not answer.")
        return self.preview

    def add(self, address: str) -> Post:
        post = self.new_post()
        self.text.click()
        self.insert("bookmark")
        self.page.keyboard.type(address)
        self.page.keyboard.press("Enter")
        return post

    def press(self, name: str) -> None:
        self.block.get_by_role("button", name=name).click()

    def node(self, post: Post) -> dict:
        self.saved(post)
        return next(
            node for node in post.draft.content["root"]["children"] if node["type"] == "bookmark"
        )

    def test_a_page_shows_its_details(self):
        post = self.add("sea.example/boats")
        expect(self.title).to_have_value("Boats")
        expect(self.image).to_be_visible()
        # Writing goes on below the card.
        self.page.keyboard.type("Below")

        node = self.node(post)
        image = Image.objects.get()
        self.assertEqual((node["url"], node["image"]), (URL, image.pk))
        self.assertEqual((node["description"], node["site"]), ("All about boats.", "The Sea"))
        html = self.saved(post)
        self.assertLess(html.index("Boats"), html.index("Below"))

    def test_the_words_can_be_changed(self):
        post = self.add(URL)
        expect(self.title).to_have_value("Boats")
        self.title.fill("My boats")
        self.page.get_by_label("Description of the page").fill("")

        node = self.node(post)
        self.assertEqual((node["title"], node["description"]), ("My boats", ""))
        self.page.reload()
        expect(self.title).to_have_value("My boats")

    def test_a_page_that_does_not_answer_gets_its_title_by_hand(self):
        self.is_there = False
        post = self.add(URL)
        expect(self.block.get_by_role("alert")).to_contain_text("could not be loaded")
        expect(self.image).to_be_hidden()
        self.title.fill("My title")
        self.assertEqual(self.node(post)["title"], "My title")

    def test_other_links_are_refused(self):
        self.add("mailto:ada@sea.example")
        alert = self.block.get_by_role("alert").filter(visible=True)
        expect(alert).to_have_text("This link is not supported.")
        expect(self.page.get_by_label("Link to the page")).to_be_visible()

    def test_the_image_can_go(self):
        post = self.add(URL)
        expect(self.image).to_be_visible()
        self.title.click()
        self.press("Remove image")
        expect(self.image).to_be_hidden()
        self.assertEqual(self.node(post)["image"], 0)

    def test_loading_again_replaces_the_details(self):
        post = make_entry(Post, site=self.site, author=self.user, draft__content=showing(CARD))
        self.open(post)
        self.title.click()
        self.press("Load again")
        expect(self.title).to_have_value("Boats")
        expect(self.image).to_be_visible()
        self.assertEqual(self.node(post)["description"], "All about boats.")

    def test_undo_brings_the_old_details_back(self):
        line = {"type": "paragraph", "children": [{"type": "text", "text": "Words"}]}
        content = showing(CARD, line)
        self.open(make_entry(Post, site=self.site, author=self.user, draft__content=content))
        self.title.fill("By hand")
        self.press("Load again")
        expect(self.title).to_have_value("Boats")

        self.text.get_by_text("Words").click()
        self.page.keyboard.press("ControlOrMeta+z")
        expect(self.title).to_have_value("By hand")
        expect(self.image).to_be_hidden()

    def test_loading_again_keeps_what_the_page_does_not_say(self):
        self.preview = Preview("", "", "sea.example", "")
        post = make_entry(Post, site=self.site, author=self.user, draft__content=showing(CARD))
        self.open(post)
        self.title.click()
        self.press("Load again")
        expect(self.image).to_be_visible()
        expect(self.title).to_have_value("Old")

    def test_words_typed_while_the_page_is_on_its_way_stay(self):
        self.open(make_entry(Post, site=self.site, author=self.user, draft__content=showing(CARD)))
        waiting = []
        self.page.route("**/bookmarks/", waiting.append)
        self.title.click()
        self.press("Load again")
        expect(self.block.get_by_role("status")).to_have_text("Loading the page …")
        self.title.fill("Typed")

        waiting[0].continue_()
        expect(self.image).to_be_visible()
        expect(self.title).to_have_value("Typed")
        expect(self.page.get_by_label("Description of the page")).to_have_value("All about boats.")

    def test_an_address_with_missing_slashes_is_repaired(self):
        post = self.add("https:/sea.example/boats")
        expect(self.title).to_have_value("Boats")
        self.assertEqual(self.node(post)["url"], URL)

    def test_the_keyboard_stays_on_the_button(self):
        self.open(make_entry(Post, site=self.site, author=self.user, draft__content=showing(CARD)))
        self.title.focus()
        reload = self.block.get_by_role("button", name="Load again")
        reload.focus()
        self.page.keyboard.press("Enter")
        expect(self.title).to_have_value("Boats")
        expect(reload).to_be_focused()

    def test_a_failed_attempt_keeps_the_details(self):
        self.is_there = False
        post = make_entry(Post, site=self.site, author=self.user, draft__content=showing(CARD))
        self.open(post)
        self.title.click()
        self.press("Load again")
        expect(self.block.get_by_role("alert")).to_contain_text("could not be loaded")
        self.assertEqual(self.node(post)["title"], "Old")

    def test_a_card_inside_of_a_quote_moves_out_of_it(self):
        quote = {"type": "quote", "children": [{"type": "text", "text": "Words"}, CARD]}
        post = make_entry(Post, site=self.site, author=self.user, draft__content=showing(quote))
        self.open(post)
        expect(self.block).to_have_count(1)
        expect(self.text.locator("blockquote").locator("[data-block]")).to_have_count(0)

        self.text.locator("blockquote").click()
        self.page.keyboard.type("More")
        self.assertIn(URL, self.saved(post))

    def test_a_link_alone_in_its_line_becomes_a_card(self):
        post = self.new_post()
        self.text.click()
        self.page.keyboard.type(f"{URL} ")
        expect(self.text.locator("a")).to_have_count(1)
        self.page.keyboard.press("ControlOrMeta+a")
        self.page.get_by_role("button", name="Turn into a link card").click()
        expect(self.title).to_have_value("Boats")
        expect(self.image).to_be_visible()
        expect(self.text.locator("a")).to_have_count(0)
        self.assertEqual(self.node(post)["url"], URL)

        # One step back, and the link is there again.
        self.text.locator("p").last.click()
        self.page.keyboard.press("ControlOrMeta+z")
        expect(self.block).to_have_count(0)
        expect(self.text.locator("a")).to_have_text(URL)

    def test_the_address_of_a_link_is_repaired_for_the_card(self):
        words = [{"type": "text", "text": "Boats"}]
        link = {"type": "link", "url": "https:///sea.example/boats", "children": words}
        content = showing({"type": "paragraph", "children": [link]})
        post = make_entry(Post, site=self.site, author=self.user, draft__content=content)
        self.open(post)
        self.text.click()
        self.page.keyboard.press("ControlOrMeta+a")
        self.page.get_by_role("button", name="Turn into a link card").click()
        expect(self.image).to_be_visible()
        self.assertEqual(self.node(post)["url"], URL)

    def test_only_a_page_alone_in_its_line_can_become_a_card(self):
        def link(url: str) -> dict:
            return {"type": "link", "url": url, "children": [{"type": "text", "text": "Boats"}]}

        words = {"type": "text", "text": "See "}
        for name, children, tag in (
            ("words beside it", [words, link(URL)], "paragraph"),
            ("two links", [link(URL), words, link(URL)], "paragraph"),
            ("no page", [link("mailto:ada@sea.example")], "paragraph"),
            ("a quote", [link(URL)], "quote"),
        ):
            with self.subTest(name):
                content = showing({"type": tag, "children": children})
                self.open(
                    make_entry(Post, site=self.site, author=self.user, draft__content=content)
                )
                self.text.click()
                self.page.keyboard.press("ControlOrMeta+a")
                expect(self.page.get_by_role("button", name="Bold")).to_be_visible()
                expect(self.page.get_by_role("button", name="Turn into a link card")).to_be_hidden()

    def test_a_pasted_address_stays_a_link(self):
        post = self.new_post()
        self.text.click()
        self.paste(URL)
        expect(self.text).to_contain_text(URL)
        expect(self.block).to_have_count(0)
        self.assertIn(URL, self.saved(post))

    def test_the_image_is_no_choice_for_the_preview_of_the_post(self):
        self.add(URL)
        expect(self.image).to_be_visible()
        self.page.get_by_role("button", name="Details").click()
        section = self.page.get_by_role("region", name="When shared")
        expect(section.get_by_role("button", name="Automatic")).to_be_visible()
        expect(section.get_by_role("button", name="Image 1")).to_have_count(0)
