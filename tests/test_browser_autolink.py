# SPDX-License-Identifier: AGPL-3.0-or-later
"""Addresses that somebody types or pastes become links."""

from playwright.sync_api import expect

from chapisho.models import Post
from tests.entries import make_entry
from tests.test_browser_editor import EditorCase
from tests.test_media import showing

URL = "https://sea.example/boats"
LINK = f'<a href="{URL}">{URL}</a>'


class AutolinkCase(EditorCase):
    def setUp(self):
        super().setUp()
        self.keyboard = self.page.keyboard

    def start(self, *nodes: dict) -> Post:
        post = make_entry(Post, site=self.site, author=self.user, draft__content=showing(*nodes))
        self.open(post)
        return post

    def write(self, text: str) -> Post:
        post = self.new_post()
        self.text.click()
        self.keyboard.type(text)
        return post


class TypingTest(AutolinkCase):
    def test_a_space_or_a_new_line_completes_an_address(self):
        for key, html in (
            ("Space", f"<p>See {LINK} on</p>"),
            ("Enter", f"<p>See {LINK}</p><p>on</p>"),
            ("Shift+Enter", f"<p>See {LINK}<br>on</p>"),
        ):
            with self.subTest(key):
                post = self.write(f"See {URL}")
                expect(self.text.locator("a")).to_have_count(0)
                self.keyboard.press(key)
                expect(self.text.locator("a")).to_have_text(URL)
                self.keyboard.type("on")
                self.assertEqual(self.saved(post), html)

    def test_where_an_address_ends(self):
        for text, url, shown in (
            (f"{URL}.", URL, URL),
            (f"({URL}),", URL, URL),
            (f"{URL}?a=1&b=2!", f"{URL}?a=1&amp;b=2", f"{URL}?a=1&amp;b=2"),
            (f"{URL}_(big)", f"{URL}_(big)", f"{URL}_(big)"),
            ("www.sea.example", "https://www.sea.example", "www.sea.example"),
            ("http://sea.example:8000/", "http://sea.example:8000/", "http://sea.example:8000/"),
        ):
            with self.subTest(text):
                post = self.write(f"{text} ")
                expect(self.text.locator("a")).to_have_count(1)
                self.assertIn(f'<a href="{url}">{shown}</a>', self.saved(post))

    def test_other_words_stay_text(self):
        words = (
            "sea.example README.md ada@sea.example www.sea https:// http://sea xhttps://a.example "
        )
        post = self.write(words)
        self.assertNotIn("<a", self.saved(post))

    def test_code_stays_text(self):
        post = self.write("```")
        self.keyboard.press("Enter")
        self.keyboard.type(f"{URL} on")
        self.assertNotIn("<a", self.saved(post))

        post = self.write("")
        self.keyboard.press("ControlOrMeta+a")
        self.keyboard.type(f"`{URL} on` ")
        expect(self.text.locator("code")).to_have_count(1)
        self.assertNotIn("<a", self.saved(post))

    def test_undo_leaves_the_address_as_text(self):
        post = self.write(f"See {URL} ")
        expect(self.text.locator("a")).to_have_count(1)
        self.keyboard.press("ControlOrMeta+z")
        expect(self.text.locator("a")).to_have_count(0)
        self.keyboard.type("on")
        self.assertEqual(self.saved(post), f"<p>See {URL} on</p>")

    def test_a_removed_link_stays_text(self):
        post = self.write(f"{URL} ")
        self.keyboard.press("Backspace")
        self.keyboard.press("ControlOrMeta+a")
        self.keyboard.press("ControlOrMeta+k")
        self.page.get_by_role("button", name="Remove link").click()
        expect(self.text.locator("a")).to_have_count(0)

        self.keyboard.press("ArrowRight")
        self.keyboard.type(" on ")
        self.assertNotIn("<a", self.saved(post))

    def test_an_old_text_stays_as_it_is(self):
        post = self.start({"type": "paragraph", "children": [{"type": "text", "text": URL}]})
        self.text.locator("p").click()
        # The key for it differs between the systems.
        self.page.evaluate("getSelection().collapse(document.querySelector('#text p span'), 0)")
        self.keyboard.type("See ")
        self.assertEqual(self.saved(post), f"<p>See {URL}</p>")


class PastingTest(AutolinkCase):
    def test_a_pasted_address(self):
        post = self.write("See ")
        self.paste(URL)
        expect(self.text.locator("a")).to_have_text(URL)
        # Writing goes on behind the link.
        self.keyboard.type("! x")
        self.assertEqual(self.saved(post), f"<p>See {LINK}! x</p>")

    def test_a_pasted_text_with_addresses(self):
        post = self.write("")
        self.paste(f"One {URL}, two www.sea.example.\nThree")
        expect(self.text.locator("a")).to_have_count(2)
        html = self.saved(post)
        self.assertIn(
            f'One {LINK}, two <a href="https://www.sea.example">www.sea.example</a>.', html
        )

    def test_only_what_was_pasted_becomes_a_link(self):
        old = f"{URL} and "
        post = self.start({"type": "paragraph", "children": [{"type": "text", "text": old}]})
        self.text.locator("p").click()
        self.paste("www.sea.example")
        expect(self.text.locator("a")).to_have_count(1)
        self.assertIn(f"<p>{URL} and <a", self.saved(post))

    def test_an_address_pasted_over_a_word_links_it(self):
        for text, url in ((URL, URL), ("www.sea.example", "https://www.sea.example")):
            with self.subTest(text):
                post = self.write("Boats")
                self.keyboard.press("ControlOrMeta+a")
                self.paste(text)
                expect(self.text.locator("a")).to_have_text("Boats")
                self.assertEqual(self.saved(post), f'<p><a href="{url}">Boats</a></p>')

    def test_a_word_pasted_over_a_word_replaces_it(self):
        post = self.write("Boats")
        self.keyboard.press("ControlOrMeta+a")
        self.paste("Ships")
        self.assertEqual(self.saved(post), "<p>Ships</p>")

    def test_code_stays_text(self):
        post = self.write("```")
        self.keyboard.press("Enter")
        self.paste(URL)
        self.assertNotIn("<a", self.saved(post))
