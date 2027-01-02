# SPDX-License-Identifier: AGPL-3.0-or-later
from django.test import SimpleTestCase

from chapisho import content, fragments


class FragmentTest(SimpleTestCase):
    """The HTML goes through the editor's nodes and comes back the same, apart from its blanks."""

    def check(self, html: str, expected: str):
        state = {"root": {"type": "root", "children": fragments.read(html)}}
        self.assertEqual(content.render(state, {}), expected)

    def test_same(self):
        for html in (
            "<p>One</p><p>Two</p>",
            "<p>a <strong>b</strong> c</p>",
            "<p>One<br>Two</p>",
            "<h2>Title</h2><p>Text</p><hr>",
            "<blockquote><p>One</p><p>Two</p></blockquote>",
            "<ul><li>a</li><li>b<ul><li>c</li></ul></li></ul>",
            '<ol start="3"><li>a</li></ol>',
            '<pre><code class="language-python">a = 1\n\n  b</code></pre>',
        ):
            with self.subTest(html=html):
                self.check(html, html)

    def test_a_link_keeps_its_words(self):
        [line] = fragments.read('<p>See <a href="https://sea.example/"><em>the</em> sea</a>.</p>')
        before, link, after = line["children"]
        self.assertEqual((before["text"], after["text"]), ("See ", "."))
        self.assertEqual(link["url"], "https://sea.example/")
        self.assertEqual(
            [(n["text"], n["format"]) for n in link["children"]], [("the", 2), (" sea", 0)]
        )

    def test_changed(self):
        for html, expected in (
            # Words outside of any element.
            ("One <b>two</b>", "<p>One <strong>two</strong></p>"),
            ("<p>\n  a\n  <i> b</i> \n</p>\n\n<p> </p>", "<p>a <em>b</em></p>"),
            ("<h1>Title</h1>", "<h2>Title</h2>"),
            ("<div><p>a</p>b</div>", "<p>a</p><p>b</p>"),
            ("<ul>\n<li><p>a</p><p>b</p></li>\n</ul>", "<ul><li>a<br>b</li></ul>"),
            ("<script>alert(1)</script><p>a", "<p>a</p>"),
            ("<ul></ul><blockquote> </blockquote>", ""),
            ("<blockquote><p>a</p><hr></blockquote>", "<blockquote><p>a</p></blockquote>"),
            ("<blockquote><hr></blockquote>", ""),
        ):
            with self.subTest(html=html):
                self.check(html, expected)

    def test_a_table(self):
        html = (
            '<table><thead><tr><th scope="col"></th><th scope="col" align="right">B</th></tr>'
            '</thead><tbody><tr><th scope="row">a</th><td align="right"><em>1</em><br>2</td></tr>'
            "</tbody></table>"
        )
        self.check(html, f'<figure class="table">{html}</figure>')
        # Markdown writes the alignment as a style.
        self.check(
            '<table>\n<tr>\n<th>A</th></tr><tr><td style="text-align: right;">1</td></tr>'
            "\n</table>",
            '<figure class="table"><table><thead><tr><th scope="col">A</th></tr></thead>'
            '<tbody><tr><td align="right">1</td></tr></tbody></table></figure>',
        )

    def test_the_first_row_after_the_columns_is_the_header(self):
        self.check(
            '<table><colgroup><col><col width="9"></colgroup><tr><th>A</th><th>B</th></tr></table>',
            '<figure class="table"><table><thead><tr><th scope="col">A</th>'
            '<th scope="col">B</th></tr></thead></table></figure>',
        )

    def test_merged_cells(self):
        html = (
            '<table><thead><tr><th scope="col" colspan="2">A</th></tr></thead>'
            '<tbody><tr><th scope="row" rowspan="2">b</th><td>1</td></tr>'
            '<tr><td>2</td></tr><tr><th scope="row">c</th><td>3</td></tr></tbody></table>'
        )
        self.check(html, f'<figure class="table">{html}</figure>')

        # The first cell of a row may stand in the second column.
        rows = '<tr><th rowspan="2">b</th><th>1</th></tr><tr><th>2</th></tr><tr><th>c</th></tr>'
        [table] = fragments.read(f"<table>{rows}</table>")
        self.assertEqual(table["children"][1]["children"][0]["headerState"], content.HEADER_ROW)

    def test_a_merged_cell_ends_with_its_part_of_the_table(self):
        self.check(
            '<table><thead><tr><th rowspan="2">A</th><th>B</th></tr></thead>'
            "<tbody><tr><th>c</th><td>1</td></tr></tbody></table>",
            '<figure class="table"><table><thead><tr><th scope="col">A</th><th scope="col">B</th>'
            '</tr></thead><tbody><tr><th scope="row">c</th><td>1</td></tr></tbody></table>'
            "</figure>",
        )

    def test_rows_that_merged_cells_cover(self):
        rows = '<tr><td rowspan="2">a</td><td rowspan="2">b</td></tr><tr></tr>'
        last = '<tr><th scope="row">c</th><td>d</td></tr>'
        self.check(
            f"<table>{rows}{last}</table>",
            f'<figure class="table"><table><tbody>{rows}{last}</tbody></table></figure>',
        )
        # Nothing covers this one.
        self.check(
            "<table><tr></tr><tr><td>e</td></tr></table>",
            '<figure class="table"><table><tbody><tr><td>e</td></tr></tbody></table></figure>',
        )

    def test_a_table_that_the_editor_has_no_block_for(self):
        for inside in (
            '<td colspan="x">a</td>',
            '<td colspan="5000">a</td>',
            '<td rowspan="0">a</td>',
            '<td><img src="/a.jpg">a</td>',
            "<td>a<ul><li>b</li></ul></td>",
        ):
            with self.subTest(inside=inside):
                html = f"<table><tr>{inside}</tr></table>"
                self.assertFalse(fragments.is_table(html))
                # Its words stay.
                self.assertIn("a", fragments.read(html)[0]["children"][0]["text"])

    def test_no_table_inside_of_a_quote(self):
        self.check(
            "<blockquote><table><tr><td>a</td><td>b</td></tr></table></blockquote>",
            "<blockquote><p>a</p><p>b</p></blockquote>",
        )

    def test_words(self):
        self.assertEqual(
            fragments.words('Photo by <a href="https://a.example">Ada</a> &amp;<br>Bob'),
            "Photo by Ada & Bob",
        )
