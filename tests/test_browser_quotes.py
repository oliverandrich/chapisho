# SPDX-License-Identifier: AGPL-3.0-or-later
"""A quote with several paragraphs, in the editor."""

from playwright.sync_api import Locator, expect

from chapisho.models import Post
from tests.entries import make_entry
from tests.test_browser_editor import EditorCase
from tests.test_content import document, node, paragraph, text


def quote(*paragraphs: str) -> str:
    return f"<blockquote>{''.join(f'<p>{line}</p>' for line in paragraphs)}</blockquote>"


def sourced(source: str, *paragraphs: str) -> str:
    caption = f"<figcaption>{source}</figcaption>"
    return f'<figure class="quote">{quote(*paragraphs)}{caption}</figure>'


class QuoteTest(EditorCase):
    def setUp(self):
        super().setUp()
        self.quote = self.text.locator("blockquote")

    def new_quote(self, *lines: str) -> Post:
        """A post with a quote and the cursor at the end of its text."""

        post = self.new_post()
        self.text.click()
        self.insert("quote")
        self.write_lines(*lines)
        return post

    def new_sourced(self, *lines: str) -> Post:
        """A post with a quote and the cursor in the empty line for its source."""

        post = self.new_quote(*lines, "")
        self.insert("source")
        return post

    def select(self, *lines: Locator) -> None:
        """Select from the start of the first line to the end of the last one."""

        first, last = (line.element_handle() for line in (lines[0], lines[-1]))
        self.page.evaluate(
            "([a, b]) => getSelection().setBaseAndExtent(a, 0, b, b.childNodes.length)",
            [first, last],
        )

    def button(self, name: str) -> Locator:
        toolbar = self.page.get_by_role("toolbar", name="Format text")
        return toolbar.get_by_role("button", name=name, exact=True)

    def test_enter_starts_a_paragraph_and_leaves_an_empty_one(self):
        for start in ("/quote", "> "):
            with self.subTest(start):
                if start == "> ":
                    post = self.new_post()
                    self.text.click()
                    self.write_lines("> One", "Two", "", "Below")
                else:
                    post = self.new_quote("One", "Two", "", "Below")
                self.assertEqual(self.saved(post), f"{quote('One', 'Two')}<p>Below</p>")

                self.open(post)
                expect(self.quote.locator("p")).to_have_text(["One", "Two"])

    def test_a_list_in_a_quote(self):
        post = self.new_quote("One", "- two", "three", "", "", "Below")
        html = "<blockquote><p>One</p><ul><li>two</li><li>three</li></ul></blockquote><p>Below</p>"
        self.assertEqual(self.saved(post), html)

    def test_the_menu_offers_lists_and_one_source(self):
        self.new_quote("/")
        options = self.page.get_by_role("option").locator("span")
        expect(options).to_have_text(["List", "Numbered list", "Source"])
        self.page.keyboard.press("Backspace")
        self.new_sourced("One")
        self.page.keyboard.press("ArrowUp")
        self.write_lines("", "/")
        expect(options).to_have_text(["List", "Numbered list"])

    def test_the_down_arrow_leaves_the_quote_at_its_end(self):
        content = document(node("quote", text("One")))
        post = make_entry(Post, site=self.site, author=self.user, draft__content=content)
        self.open(post)
        self.quote.click()
        self.page.keyboard.press("ArrowDown")
        self.page.keyboard.press("ArrowDown")
        self.page.keyboard.type("Below")
        self.assertEqual(self.saved(post), f"{quote('One')}<p>Below</p>")

    def test_backspace_at_the_start_takes_the_quote_away(self):
        post = self.new_quote("One", "Two")
        self.page.keyboard.press("ArrowUp")
        for _letter in "One":
            self.page.keyboard.press("ArrowLeft")
        self.page.keyboard.press("Backspace")
        self.assertEqual(self.saved(post), "<p>One</p><p>Two</p>")
        self.page.keyboard.press("ControlOrMeta+z")
        self.assertEqual(self.saved(post), quote("One", "Two"))

    def test_the_toolbar_quotes_several_paragraphs_and_takes_it_back(self):
        content = document(*(paragraph(name) for name in ("Above", "One", "Two", "Below")))
        post = make_entry(Post, site=self.site, author=self.user, draft__content=content)
        self.open(post)
        lines = self.text.locator("p")
        self.select(lines.nth(1), lines.nth(2))
        self.button("Quote").click()
        expect(self.button("Quote")).to_have_attribute("aria-pressed", "true")
        self.assertEqual(self.saved(post), f"<p>Above</p>{quote('One', 'Two')}<p>Below</p>")
        for name in ("Heading", "Subheading", "Turn into a link card"):
            expect(self.button(name)).to_be_hidden()

        self.button("Quote").click()
        expect(self.button("Quote")).to_have_attribute("aria-pressed", "false")
        names = "<p>Above</p><p>One</p><p>Two</p><p>Below</p>"
        self.assertEqual(self.saved(post), names)

    def test_a_heading_becomes_a_quote(self):
        content = document(node("heading", text("One"), tag="h2"))
        post = make_entry(Post, site=self.site, author=self.user, draft__content=content)
        self.open(post)
        self.select(self.text.locator("h2"))
        self.button("Quote").click()
        self.assertEqual(self.saved(post), quote("One"))

    def test_a_pasted_quote(self):
        post = self.new_post()
        self.text.click()
        self.paste(
            "fallback",
            "<p>first</p><blockquote><h3>Top</h3><p>a</p><blockquote><p>b</p></blockquote>"
            "<ul><li>c</li></ul><pre><code>x = 1</code></pre></blockquote><p>end</p>",
        )
        inside = "<p>Top</p><p>a</p><p>b</p><ul><li>c</li></ul>"
        self.assertEqual(
            self.saved(post),
            f"<p>first</p><blockquote>{inside}</blockquote><pre><code>x = 1</code></pre><p>end</p>",
        )

    def test_an_old_quote_opens_without_a_change(self):
        content = document(
            node("quote", text("One"), {"type": "linebreak"}, text("Two", 1)), paragraph("Below")
        )
        post = make_entry(Post, site=self.site, author=self.user, draft__content=content)
        revision = post.draft.revision
        self.open(post)
        self.quote.click()
        # Longer than an autosave takes.
        self.page.wait_for_timeout(1500)
        post.refresh_from_db()
        self.assertEqual((post.draft.revision, post.draft.content), (revision, content))

        self.text.locator("> p").click()
        self.page.keyboard.type("!")
        html = f"{quote('One<br><strong>Two</strong>')}<p>Below!</p>"
        self.assertEqual(self.saved(post), html)

    def test_the_source_of_a_quote(self):
        post = self.new_sourced("One", "Two")
        source = self.quote.locator("[data-placeholder]")
        expect(source).to_have_attribute("data-placeholder", "Name or source")
        # Many people type the dash themselves, which must not start a list.
        self.write_lines("- Ada", "Below")
        self.assertEqual(self.saved(post), f"{sourced('- Ada', 'One', 'Two')}<p>Below</p>")

        self.open(post)
        expect(source).to_have_text("- Ada")
        expect(self.quote.locator("p").last).to_have_text("- Ada")

    def test_the_source_stands_at_the_end_of_the_quote(self):
        post = self.new_quote("One", "Two")
        self.page.keyboard.press("ArrowUp")
        self.page.keyboard.press("Enter")
        self.insert("source")
        self.page.keyboard.type("Ada")
        self.assertEqual(self.saved(post), sourced("Ada", "One", "Two"))

    def test_a_source_before_the_words(self):
        post = self.new_sourced()
        self.page.keyboard.type("Ada")
        self.page.keyboard.press("ArrowUp")
        self.page.keyboard.type("One")
        self.assertEqual(self.saved(post), sourced("Ada", "One"))

    def test_an_empty_line_above_the_source_leads_below_the_quote(self):
        post = self.new_sourced("One")
        self.page.keyboard.type("Ada")
        self.page.keyboard.press("ArrowUp")
        self.write_lines("", "", "Below")
        self.assertEqual(self.saved(post), f"{sourced('Ada', 'One')}<p>Below</p>")

    def test_backspace_turns_the_source_into_a_paragraph(self):
        post = self.new_sourced("One")
        self.page.keyboard.press("Backspace")
        self.page.keyboard.type("Two")
        self.assertEqual(self.saved(post), quote("One", "Two"))

        post = self.new_sourced("One")
        self.page.keyboard.type("A")
        self.page.keyboard.press("ArrowLeft")
        self.page.keyboard.press("Backspace")
        self.assertEqual(self.saved(post), quote("One", "A"))

    def test_the_source_becomes_a_paragraph_without_the_quote(self):
        post = self.new_sourced("One")
        self.page.keyboard.type("Ada")
        self.page.keyboard.press("ControlOrMeta+a")
        self.button("Quote").click()
        self.assertEqual(self.saved(post), "<p>One</p><p>Ada</p>")

    def test_a_link_in_the_source(self):
        post = self.new_sourced("One")
        self.page.keyboard.type("Ada, https://a.example ")
        link = '<a href="https://a.example">https://a.example</a>'
        self.assertEqual(self.saved(post), sourced(f"Ada, {link} ", "One"))
