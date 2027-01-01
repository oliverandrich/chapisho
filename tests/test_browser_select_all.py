# SPDX-License-Identifier: AGPL-3.0-or-later
"""Cmd or Ctrl and A in the editor: first the block around the cursor, then the whole text."""

from io import BytesIO

from PIL import Image

from chapisho.models import Post
from tests.test_browser_editor import EditorCase


class SelectAllTest(EditorCase):
    def write(self, block: str, *lines: str) -> Post:
        """A post with a paragraph above the block, and the cursor at the end of the block."""

        post = self.new_post()
        self.text.click()
        self.write_lines("Above", "")
        self.insert(block)
        self.write_lines(*lines)
        return post

    def select_all(self) -> list[str]:
        """The lines that are selected afterwards."""

        self.page.keyboard.press("ControlOrMeta+a")
        # The editor hears of a new selection a moment later.
        self.page.wait_for_timeout(50)
        return self.page.evaluate("getSelection().toString()").split()

    def test_the_block_comes_first_and_then_the_whole_text(self):
        for block in ("code", "info box", "quote"):
            with self.subTest(block):
                self.write(block, "One", "Two", "Three")
                self.page.keyboard.press("ArrowUp")
                self.assertEqual(self.select_all(), ["One", "Two", "Three"])
                self.assertEqual(self.select_all(), ["Above", "One", "Two", "Three"])
                self.assertEqual(self.select_all(), ["Above", "One", "Two", "Three"])

    def test_a_deletion_empties_the_block_alone(self):
        for block, html in {
            "code": "<pre><code>New</code></pre>",
            "info box": '<aside class="infobox"><p>New</p></aside>',
            "quote": "<blockquote><p>New</p></blockquote>",
        }.items():
            with self.subTest(block):
                post = self.write(block, "One", "Two")
                self.select_all()
                self.page.keyboard.press("Backspace")
                self.page.keyboard.type("New")
                self.assertEqual(self.saved(post), f"<p>Above</p>{html}")

    def test_a_part_of_the_block_grows_to_all_of_it(self):
        self.write("info box", "- One", "Two")
        for _letter in range(5):
            self.page.keyboard.press("Shift+ArrowLeft")
        self.assertEqual(self.select_all(), ["One", "Two"])

    def test_an_empty_block_has_nothing_to_select(self):
        for block in ("code", "info box", "quote"):
            with self.subTest(block):
                self.write(block)
                self.assertEqual(self.select_all(), ["Above"])

    def test_the_colour_stays_in_the_column(self):
        # Safari would fill the lines up to the edges of the window.
        self.write("info box", "One", "Two", "Three")
        box = self.text.locator("aside").bounding_box()
        assert box
        for press in ("the block", "the whole text"):
            with self.subTest(press):
                self.select_all()
                picture = Image.open(BytesIO(self.page.screenshot(scale="css"))).convert("RGB")
                middle = int(box["y"] + box["height"] / 2)
                beside = picture.crop((0, middle - 20, int(box["x"]) - 2, middle + 20))
                # The darkest and the lightest value of red, green and blue.
                self.assertEqual(beside.getextrema(), ((255, 255),) * 3)

        # Playwright adds a style for each picture, which the page blocks. The reports arrive late.
        self.page.evaluate("new Promise((resolve) => setTimeout(resolve))")
        self.assertLessEqual(set(self.csp_violations), {"style-src-elem inline"})
        self.csp_violations.clear()

    def test_a_paragraph_selects_the_whole_text(self):
        self.write("info box", "One", "", "Below")
        self.assertEqual(self.select_all(), ["Above", "One", "Below"])
