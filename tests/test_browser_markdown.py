# SPDX-License-Identifier: AGPL-3.0-or-later
"""The dialog of the editor that turns Markdown into blocks."""

from contextlib import suppress

from playwright.sync_api import Error, expect

from tests.test_browser_editor import EditorCase

SOURCE = """## Tides

| Tide | Time |
| --- | ---: |
| High | 06:12 |

```mermaid
flowchart LR
  A --> B
```

- one
- two"""


class MarkdownTest(EditorCase):
    def setUp(self):
        super().setUp()
        self.dialog = self.page.get_by_role("dialog", name="Markdown")

    def test_it_becomes_blocks_at_the_cursor(self):
        post = self.new_post()
        self.text.click()
        self.write_lines("Above", "")
        self.insert("markdown")
        self.dialog.get_by_label("Text").fill(SOURCE)
        self.dialog.get_by_role("button", name="Insert").click()
        expect(self.dialog).to_be_hidden()
        expect(self.text.locator("table")).to_be_visible()
        self.page.keyboard.type("Below")

        html = self.saved(post)
        self.assertTrue(html.startswith("<p>Above</p><h2>Tides</h2><figure"))
        self.assertIn('<td align="right">06:12</td>', html)
        self.assertIn('<figure class="diagram">', html)
        self.assertTrue(html.endswith("<ul><li>one</li><li>two</li></ul><p>Below</p>"))

        # All of it goes with one step.
        self.page.keyboard.press("ControlOrMeta+z")
        self.page.keyboard.press("ControlOrMeta+z")
        self.assertEqual(self.saved(post), "<p>Above</p>")

    def test_a_closed_dialog_keeps_the_text(self):
        post = self.new_post()
        self.text.click()
        self.insert("markdown")
        self.dialog.get_by_label("Text").fill("# A")
        self.page.keyboard.press("Escape")
        expect(self.dialog).to_be_hidden()
        self.assertEqual(self.saved(post), "")
        self.text.click()
        self.insert("markdown")
        expect(self.dialog.get_by_label("Text")).to_have_value("# A")

    def test_a_late_answer_for_a_closed_dialog(self):
        post = self.new_post()
        self.text.click()
        self.insert("markdown")
        waiting = []
        self.page.route("**/markdown/", waiting.append)
        self.dialog.get_by_label("Text").fill("Old")
        with self.page.expect_request("**/markdown/"):
            self.dialog.get_by_role("button", name="Insert").click()
        self.page.keyboard.press("Escape")
        self.text.click()
        self.insert("markdown")
        self.dialog.get_by_label("Text").fill("New")
        for route in waiting:
            # The page may have given up the request.
            with suppress(Error):
                route.continue_()
        self.page.unroute("**/markdown/")
        self.page.wait_for_timeout(300)

        expect(self.dialog.get_by_label("Text")).to_have_value("New")
        self.dialog.get_by_role("button", name="Insert").click()
        expect(self.dialog).to_be_hidden()
        self.assertEqual(self.saved(post), "<p>New</p>")

    def test_a_refusal(self):
        self.new_post()
        self.text.click()
        self.insert("markdown")
        self.dialog.get_by_label("Text").fill("a" * 200_001)
        self.dialog.get_by_role("button", name="Insert").click()
        expect(self.dialog.get_by_role("alert")).to_have_text("This text is too long.")
