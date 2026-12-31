# SPDX-License-Identifier: AGPL-3.0-or-later
"""The box beside the text of an article."""

from chapisho.content import ContentError, is_empty, links, render, rendered_blocks, teaser, words
from tests.test_content import RenderCase, document, node, paragraph, text
from tests.test_markdown_pages import MarkdownCase

LINK = node("link", text("boats"), url="https://a.example/")
ITEMS = node("list", node("listitem", text("one")), tag="ul")
BOX = node("infobox", node("paragraph", text("Good to know", 1)), node("paragraph", LINK), ITEMS)


class RenderTest(RenderCase):
    def test_a_box_holds_paragraphs_and_lists(self):
        html = (
            '<aside class="infobox"><p><strong>Good to know</strong></p>'
            '<p><a href="https://a.example/">boats</a></p><ul><li>one</li></ul></aside>'
        )
        self.assert_renders(BOX, html=html)

    def test_a_box_at_the_side(self):
        for position, classes in (("left", " left"), ("right", " right"), ("regular", "")):
            with self.subTest(position):
                box = node("infobox", paragraph("x"), position=position)
                self.assert_renders(box, html=f'<aside class="infobox{classes}"><p>x</p></aside>')

        with self.assertRaises(ContentError):
            render(document(node("infobox", paragraph("x"), position='"')), {})

    def test_a_box_without_words_is_left_out(self):
        empty = node("infobox", node("paragraph"))
        self.assert_renders(paragraph("a"), empty, html="<p>a</p>")
        self.assertTrue(is_empty(document(empty)))

    def test_the_search_and_the_webmentions_find_its_words(self):
        content = document(BOX)
        self.assertEqual(words(content), "Good to know boats one")
        self.assertEqual(list(links(content)), ["https://a.example/"])

    def test_the_words_of_a_box_are_compared(self):
        (block,) = rendered_blocks(document(BOX), {})
        self.assertTrue(block.is_text)

    def test_a_teaser_leaves_it_out(self):
        html = render(document({**BOX, "position": "left"}, paragraph("The text")), {})
        self.assertEqual(teaser(html, 100), "The text")

        html = render(document(BOX), {})
        self.assertEqual(teaser(html, 100), "Good to know boats one")


class MarkdownTest(MarkdownCase):
    def test_a_box_is_a_quote(self):
        # Markdown has no box, and its text alone would seem to be a part of the article.
        post = self.published()
        box = {**BOX, "position": "left"}
        post.draft.content = document(paragraph("Before"), box, paragraph("After"))
        post.draft.save()
        post.publish()
        quote = "> **Good to know**\n>\n> [boats](https://a.example/)\n>\n> - one\n"
        self.assert_markdown(self.visit(f"/{post.address}.md"), f"Before\n{quote}\nAfter")
