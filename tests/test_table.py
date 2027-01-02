# SPDX-License-Identifier: AGPL-3.0-or-later
"""The block for tables, on the blog."""

from chapisho.content import ContentError, is_empty, links, render, rendered_blocks, teaser, words
from tests.test_content import RenderCase, document, node, paragraph, text
from tests.test_markdown_pages import MarkdownCase

# Lexical adds the numbers for a cell in both.
ROW, COLUMN = 1, 2


def cell(*lines: str, header: int = 0, **state: str) -> dict:
    own = {"$": state} if state else {}
    return node("tablecell", *map(paragraph, lines), headerState=header, **own)


def table(*rows: list[dict], **state: str) -> dict:
    own = {"$": state} if state else {}
    return node("table", *(node("tablerow", *row) for row in rows), **own)


TABLE = table(
    [cell("", header=3), cell("Price", header=ROW, align="right")],
    [cell("Ferry", header=COLUMN), cell("12", "return", align="right")],
)
HTML = (
    '<table><thead><tr><th scope="col"></th><th scope="col" align="right">Price</th></tr></thead>'
    '<tbody><tr><th scope="row">Ferry</th><td align="right">12<br>return</td></tr></tbody></table>'
)


class RenderTest(RenderCase):
    def test_headers_and_alignment(self):
        self.assert_renders(TABLE, html=f'<figure class="table">{HTML}</figure>')

    def test_without_headers(self):
        html = "<table><tbody><tr><td>a</td><td>b</td></tr></tbody></table>"
        self.assert_renders(
            table([cell("a"), cell("b")]), html=f'<figure class="table">{html}</figure>'
        )

    def test_a_header_row_alone(self):
        html = '<table><thead><tr><th scope="col">a</th></tr></thead></table>'
        self.assert_renders(
            table([cell("a", header=ROW)]), html=f'<figure class="table">{html}</figure>'
        )

    def test_merged_cells(self):
        wide, high = cell("a") | {"colSpan": 2}, cell("b") | {"rowSpan": 2}
        html = (
            '<table><tbody><tr><td colspan="2">a</td></tr>'
            '<tr><td rowspan="2">b</td><td>c</td></tr><tr><td>d</td></tr></tbody></table>'
        )
        self.assert_renders(
            table([wide], [high, cell("c")], [cell("d")]),
            html=f'<figure class="table">{html}</figure>',
        )

    def test_a_merged_cell_ends_with_the_table(self):
        for span in (9, 10**9):
            html = render(document(table([cell("a") | {"rowSpan": span}, cell("b")])), {})
            self.assertIn("<td>a</td>", html)
        for span in (0, -3):
            html = render(document(table([cell("a") | {"colSpan": span}])), {})
            self.assertIn("<td>a</td>", html)
        html = render(document(table([cell("a") | {"colSpan": 10**9}])), {})
        self.assertIn('<td colspan="1000">a</td>', html)

    def test_a_header_that_reaches_below_the_head(self):
        # A browser would cut it off at the end of the head.
        grid = table([cell("a", header=ROW) | {"rowSpan": 2}, cell("b", header=ROW)], [cell("c")])
        html = (
            '<table><tbody><tr><th scope="col" rowspan="2">a</th><th scope="col">b</th></tr>'
            "<tr><td>c</td></tr></tbody></table>"
        )
        self.assert_renders(grid, html=f'<figure class="table">{html}</figure>')

    def test_its_place(self):
        for place, classes in (
            ("wide", " wide"),
            ("left", " left"),
            ("right", " right"),
            ("x", ""),
        ):
            with self.subTest(place):
                html = render(document(table([cell("a")], place=place)), {})
                self.assertIn(f'<figure class="table{classes}">', html)

    def test_an_unknown_alignment_is_none(self):
        self.assertIn("<td>a</td>", render(document(table([cell("a", align='"')])), {}))

    def test_marked_words_and_links(self):
        link = node("link", text("boats", 1), url="https://a.example/")
        content = document(table([node("tablecell", node("paragraph", link))]))
        self.assertIn(
            '<td><a href="https://a.example/"><strong>boats</strong></a></td>', render(content, {})
        )
        self.assertEqual(list(links(content)), ["https://a.example/"])

    def test_a_table_without_words_is_left_out(self):
        empty = table([cell(""), cell("")])
        self.assert_renders(paragraph("a"), empty, html="<p>a</p>")
        self.assertTrue(is_empty(document(empty)))

    def test_other_nodes_are_refused(self):
        for wrong in (
            node("table", paragraph("a")),
            node("table", node("tablerow", paragraph("a"))),
            table([node("tablecell", node("horizontalrule"))]),
            node("infobox", TABLE),
            cell("a"),
        ):
            with self.subTest(wrong["type"]), self.assertRaises(ContentError):
                render(document(wrong), {})

    def test_the_search_finds_its_words(self):
        self.assertEqual(words(document(TABLE)), "Price Ferry 12 return")

    def test_its_words_are_compared(self):
        (block,) = rendered_blocks(document(TABLE), {})
        self.assertTrue(block.is_text)

    def test_a_teaser_leaves_it_out(self):
        html = render(document(TABLE, paragraph("The text")), {})
        self.assertEqual(teaser(html, 100), "The text")
        self.assertEqual(teaser(render(document(TABLE), {}), 100), "Price Ferry 12 return")


class MarkdownTest(MarkdownCase):
    def test_a_table(self):
        post = self.published()
        post.draft.content = document(paragraph("Before"), TABLE, paragraph("After"))
        post.draft.save()
        post.publish()
        response = self.visit(f"/{post.address}.md").content.decode()
        self.assertRegex(
            response, r"\| +\| Price +\|\n\|[ -]+\|[ -:]+\|\n\| Ferry \| 12 ?\S* ?return"
        )
