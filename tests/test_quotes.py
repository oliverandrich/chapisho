# SPDX-License-Identifier: AGPL-3.0-or-later
"""A quote that names its source."""

from django.utils.safestring import mark_safe

from chapisho.content import code_text, is_empty, links, render, rendered_blocks, teaser, words
from chapisho.diff import mark_words
from tests.test_content import RenderCase, document, node, paragraph, text
from tests.test_markdown_pages import MarkdownCase

PAPER = node("link", text("Paper"), url="https://a.example/")
SOURCE = node("quote-source", text("Ada, "), PAPER)
QUOTE = node("quote-container", paragraph("One"), paragraph("Two"), SOURCE)
CAPTION = '<figcaption>Ada, <a href="https://a.example/">Paper</a></figcaption>'


class RenderTest(RenderCase):
    def test_the_source_stands_below_the_quote(self):
        quote = "<blockquote><p>One</p><p>Two</p></blockquote>"
        self.assert_renders(QUOTE, html=f'<figure class="quote">{quote}{CAPTION}</figure>')

    def test_an_empty_source_is_left_out(self):
        quote = node("quote-container", paragraph("One"), node("quote-source"))
        self.assert_renders(quote, html="<blockquote><p>One</p></blockquote>")

    def test_a_source_without_a_quote_is_a_line(self):
        quote = node("quote-container", node("paragraph"), node("quote-source", text("Ada")))
        self.assert_renders(quote, html="<blockquote><p>Ada</p></blockquote>")
        self.assertFalse(is_empty(document(quote)))

    def test_a_source_in_code_is_a_line(self):
        code = node("code", node("quote-container", paragraph("One"), SOURCE))
        self.assertEqual(code_text(code), "One\nAda, Paper")

    def test_the_search_and_the_webmentions_find_it(self):
        content = document(QUOTE)
        self.assertEqual(words(content), "One Two Ada, Paper")
        self.assertEqual(list(links(content)), ["https://a.example/"])

    def test_a_teaser_leaves_it_out(self):
        html = render(document(QUOTE, paragraph("The text")), {})
        self.assertEqual(teaser(html, 100), "One Two The text")

    def test_its_words_are_compared(self):
        (block,) = rendered_blocks(document(QUOTE), {})
        self.assertTrue(block.is_text)

        # The mark of a removed word stands inside of the line.
        old = "<figure><blockquote><p>One</p></blockquote><figcaption>Bob Ada</figcaption></figure>"
        self.assertEqual(
            mark_words(mark_safe(old), mark_safe(old.replace("Bob ", ""))),
            old.replace("Bob", "<del>Bob</del>"),
        )


class MarkdownTest(MarkdownCase):
    def test_the_source_is_a_line_below_the_quote(self):
        post = self.published()
        post.draft.content = document(paragraph("Before"), QUOTE, paragraph("After"))
        post.draft.save()
        post.publish()
        quote = "\n> One\n>\n> Two\n\n*Ada, [Paper](https://a.example/)*"
        self.assert_markdown(self.visit(f"/{post.address}.md"), f"Before\n{quote}\n\nAfter")
