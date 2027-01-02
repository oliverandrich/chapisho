# SPDX-License-Identifier: AGPL-3.0-or-later
"""The block for tables, in the editor."""

from urllib.parse import urlsplit

from tests.test_browser_skip_link import TAB
from playwright.sync_api import Locator, expect

from chapisho import fragments
from chapisho.models import Domain, Post
from tests.entries import make_entry
from tests.test_browser_infobox import PositionCase
from tests.test_content import document, node, paragraph, text
from tests.test_table import COLUMN, ROW, TABLE, cell, table


def rows(html: str) -> str:
    """The rows of a stored table, without the figure around it."""

    return html.partition("<table>")[2].partition("</table>")[0]


class TableCase(PositionCase):
    def setUp(self):
        super().setUp()
        self.table = self.text.locator("table")
        self.toolbar = self.page.get_by_role("toolbar", name="Block")

    def new_table(self, *words: str) -> Post:
        """A post with a table, and the cursor in its last cell with words."""

        post = self.new_post()
        self.text.click()
        self.insert("table")
        self.page.keyboard.press("Enter")
        for number, word in enumerate(words):
            if number:
                self.page.keyboard.press("Tab")
            self.page.keyboard.type(word)
        return post

    def stored(self, *grid: list[dict], **state: str) -> Post:
        content = document(table(*grid, **state), paragraph("Below"))
        post = make_entry(Post, site=self.site, author=self.user, draft__content=content)
        self.open(post)
        return post

    def cell(self, words: str) -> Locator:
        return self.table.locator("th, td").filter(has_text=words)

    def tool(self, name: str) -> Locator:
        return self.toolbar.get_by_role("button", name=name, exact=True)

    def choose(self, name: str) -> None:
        self.tool("Rows and columns").click()
        self.tool(name).click()


class WritingTest(TableCase):
    def test_tab_goes_through_the_cells(self):
        post = self.new_table("A", "B", "C", "1")
        self.page.keyboard.press("Shift+Tab")
        self.page.keyboard.type("c")
        self.assertEqual(
            rows(self.saved(post)),
            '<thead><tr><th scope="col">A</th><th scope="col">B</th>'
            '<th scope="col">Cc</th></tr></thead>'
            "<tbody><tr><td>1</td><td></td><td></td></tr><tr><td></td><td></td><td></td></tr></tbody>",
        )
        self.open(post)
        expect(self.cell("1")).to_be_visible()

    def test_lines_and_words_with_a_look(self):
        post = self.new_table("**bold** `code`")
        self.page.keyboard.press("Enter")
        self.page.keyboard.type("two")
        self.assertIn("<strong>bold</strong> <code>code</code><br>two</th>", self.saved(post))

    def test_a_cell_holds_no_blocks(self):
        post = self.new_table("- a")
        for line in ("## b", "```mermaid", "/image"):
            self.page.keyboard.press("Enter")
            self.page.keyboard.type(line)
        expect(self.page.get_by_role("listbox")).to_be_hidden()
        self.assertIn(">- a<br>## b<br>```mermaid<br>/image</th>", self.saved(post))

    def test_the_format_bar_offers_no_blocks(self):
        self.new_table("word")
        self.page.keyboard.press("Shift+ArrowLeft")
        bar = self.page.get_by_role("toolbar", name="Format text")
        expect(bar.get_by_role("button", name="Bold")).to_be_visible()
        for name in ("Heading", "Subheading", "Quote"):
            expect(bar.get_by_role("button", name=name, exact=True)).to_be_hidden()

    def test_select_all_takes_the_cell_first(self):
        post = self.new_table("A", "B C")
        self.page.keyboard.press("ControlOrMeta+a")
        self.page.keyboard.type("D")
        self.assertIn('<th scope="col">A</th><th scope="col">D</th>', self.saved(post))

    def test_writing_goes_on_below(self):
        post = self.stored([cell("A")])
        self.cell("A").click()
        self.page.keyboard.press("ArrowDown")
        self.page.keyboard.press("Home")
        self.page.keyboard.type("Right ")
        self.assertIn("<p>Right Below</p>", self.saved(post))


class BarTest(TableCase):
    def test_rows_and_columns(self):
        post = self.stored([cell("A", header=ROW), cell("B", header=ROW, align="right")])
        self.cell("A").click()
        self.choose("Insert row below")
        self.choose("Insert column left")
        empty = '<th scope="col"></th>'
        self.assertEqual(
            rows(self.saved(post)),
            f'<thead><tr>{empty}<th scope="col">A</th>'
            '<th scope="col" align="right">B</th></tr></thead>'
            '<tbody><tr><td></td><td></td><td align="right"></td></tr></tbody>',
        )

        self.cell("B").click()
        self.choose("Delete column")
        self.cell("A").click()
        self.choose("Insert row above")
        self.choose("Insert column right")
        self.assertEqual(self.table.locator("tr").count(), 3)
        self.choose("Delete row")
        self.assertEqual(self.table.locator("tr").count(), 2)

    def test_the_last_row_takes_the_table_along(self):
        post = self.stored([cell("A")])
        self.cell("A").click()
        self.choose("Delete row")
        self.assertEqual(self.saved(post), "<p>Below</p>")

    def test_the_headers(self):
        post = self.stored([cell("A"), cell("B")], [cell("C"), cell("D")])
        self.cell("D").click()
        self.choose("Header row")
        self.choose("Header column")
        self.assertEqual(
            rows(self.saved(post)),
            '<thead><tr><th scope="col">A</th><th scope="col">B</th></tr></thead>'
            '<tbody><tr><th scope="row">C</th><td>D</td></tr></tbody>',
        )
        self.tool("Rows and columns").click()
        expect(self.tool("Header row")).to_have_attribute("aria-pressed", "true")
        self.tool("Header row").click()
        self.assertNotIn("<thead>", self.saved(post))

    def test_the_alignment_of_a_column(self):
        post = self.stored([cell("A"), cell("B")], [cell("C"), cell("D")])
        self.cell("B").click()
        self.tool("Align right").click()
        expect(self.tool("Align right")).to_have_attribute("aria-pressed", "true")
        self.assertEqual(self.saved(post).count('<td align="right">'), 2)
        expect(self.cell("D")).to_have_css("text-align", "right")
        expect(self.cell("C")).to_have_css("text-align", "left")
        self.tool("Align left").click()
        self.assertNotIn("align", self.saved(post))

    def test_a_column_is_as_wide_as_its_longest_word(self):
        self.stored([cell("Transport"), cell("The harbour lies behind the old town. " * 9)])
        self.assertLess(
            self.rect(self.cell("Transport").locator("p"))[3]
            - self.rect(self.cell("Transport").locator("p"))[2],
            40,
        )

    def test_an_empty_table_shows_its_cells(self):
        self.new_post()
        self.text.click()
        self.insert("table")
        cells = self.table.locator("th, td")
        expect(cells).to_have_count(9)
        for side in ("top", "right", "bottom", "left"):
            expect(cells.nth(4)).to_have_css(f"border-{side}-width", "1px")
        widths = {round(box["width"]) for each in cells.all() if (box := each.bounding_box())}
        self.assertLessEqual(max(widths) - min(widths), 1)
        # The header row stands out without any words.
        color = "(node) => getComputedStyle(node).backgroundColor"
        self.assertNotEqual(cells.nth(0).evaluate(color), cells.nth(4).evaluate(color))

    def test_its_place(self):
        self.page.set_viewport_size({"width": 1100, "height": 900})
        post = self.stored([cell("A")])
        self.cell("A").click()
        edges = {"Wide": (40, 1060), "Left": (40, 340), "Right": (760, 1060), "Normal": (190, 910)}
        for name, edge in edges.items():
            with self.subTest(name):
                self.tool(name).click()
                expect(self.tool(name)).to_have_attribute("aria-pressed", "true")
                self.assertEqual(self.rect(self.text.locator("div:has(> table)"))[:2], edge)
                expect(self.toolbar).to_be_in_viewport(ratio=1)
                classes = "" if name == "Normal" else f" {name.lower()}"
                self.assertIn(f'<figure class="table{classes}">', self.saved(post))

    def test_the_keyboard_reaches_the_bar(self):
        post = self.stored([cell("A")])
        self.cell("A").click()
        self.page.keyboard.press("Alt+F10")
        expect(self.tool("Normal")).to_be_focused()
        # Safari leaves buttons out of the order of Tab alone by default.
        self.page.keyboard.press(TAB)
        self.page.keyboard.press("Enter")
        self.assertIn('<figure class="table wide">', self.saved(post))

    def test_it_moves_and_goes(self):
        post = self.stored([cell("A")])
        self.cell("A").click()
        self.tool("Move down").click()
        self.assertTrue(self.saved(post).startswith("<p>Below</p><figure"))
        self.tool("Delete block").click()
        self.assertEqual(self.saved(post), "<p>Below</p>")


class MergeTest(TableCase):
    def offers(self, *names: str) -> None:
        """Checks which of both buttons the menu shows."""

        self.tool("Rows and columns").click()
        for name in ("Merge cells", "Split cell"):
            expect(self.tool(name)).to_be_visible(visible=name in names)
        self.tool("Rows and columns").click()

    def select(self, first: str, last: str) -> None:
        self.page.mouse.move(*self.middle(first))
        self.page.mouse.down()
        self.page.mouse.move(*self.middle(last), steps=6)
        self.page.mouse.up()

    def middle(self, words: str) -> tuple[float, float]:
        box = self.cell(words).bounding_box()
        assert box
        return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2

    def test_cells_become_one_and_come_apart(self):
        post = self.stored([cell("A"), cell("B"), cell("C")], [cell("D"), cell("E"), cell("F")])
        self.cell("A").click()
        self.offers()
        self.select("A", "E")
        self.offers("Merge cells")
        self.choose("Merge cells")
        self.assertEqual(
            rows(self.saved(post)),
            '<tbody><tr><td colspan="2" rowspan="2">A<br>B<br>D<br>E</td><td>C</td></tr>'
            "<tr><td>F</td></tr></tbody>",
        )

        # The cursor is in the new cell.
        self.page.keyboard.type("!")
        # The bar is away while somebody writes.
        self.page.mouse.move(5, 300)
        self.offers("Split cell")
        self.choose("Split cell")
        self.assertEqual(
            rows(self.saved(post)),
            "<tbody><tr><td>A<br>B<br>D<br>E!</td><td></td><td>C</td></tr>"
            "<tr><td></td><td></td><td>F</td></tr></tbody>",
        )

    def test_split_cells_keep_the_alignment_of_their_columns(self):
        high = cell("A", align="right") | {"rowSpan": 2}
        wide = cell("T", align="center") | {"colSpan": 2}
        post = self.stored([wide], [high, cell("B")], [cell("C")])
        self.cell("A").click()
        self.choose("Split cell")
        self.cell("T").click()
        self.choose("Split cell")
        self.assertEqual(
            rows(self.saved(post)),
            '<tbody><tr><td align="center">T</td><td align="center"></td></tr>'
            '<tr><td align="right">A</td><td>B</td></tr>'
            '<tr><td align="right"></td><td>C</td></tr></tbody>',
        )

    def test_the_keyboard_selects_cells_too(self):
        post = self.stored([cell("A"), cell("B")])
        self.cell("A").click()
        self.page.keyboard.press("End")
        self.page.keyboard.press("Shift+ArrowRight")
        self.page.keyboard.press("Shift+ArrowRight")
        self.choose("Merge cells")
        self.assertIn('<td colspan="2">A<br>B</td>', self.saved(post))

    def test_a_header_merges_with_headers_only(self):
        post = self.stored([cell("A", header=ROW), cell("B", header=ROW)], [cell("C"), cell("D")])
        self.select("A", "C")
        self.offers()
        self.select("A", "B")
        self.choose("Merge cells")
        self.assertIn('<th scope="col" colspan="2">A<br>B</th>', self.saved(post))

    def test_the_alignment_counts_real_columns(self):
        high = cell("A") | {"rowSpan": 2}
        wide = cell("T") | {"colSpan": 3}
        post = self.stored([wide], [high, cell("B"), cell("C")], [cell("D"), cell("E")])
        self.cell("B").click()
        self.tool("Align right").click()
        html = self.saved(post)
        for words in "BD":
            self.assertIn(f'<td align="right">{words}</td>', html)
        for words in "TACE":
            self.assertNotRegex(html, f'align="right"[^>]*>{words}<')

        # A cell over several columns has an alignment of its own.
        self.cell("T").click()
        self.tool("Center").click()
        html = self.saved(post)
        self.assertEqual(html.count('align="center"'), 1)

        self.cell("D").click()
        self.choose("Insert row below")
        self.assertRegex(
            self.saved(post), r'E</td></tr><tr>.*<td align="right"></td><td></td></tr>'
        )

    def test_the_header_column_passes_over_merged_rows(self):
        high = cell("A") | {"rowSpan": 2}
        post = self.stored([high, cell("B")], [cell("C")], [cell("D"), cell("E")])
        self.cell("B").click()
        self.choose("Header column")
        html = self.saved(post)
        self.assertIn('<th scope="row" rowspan="2">A</th>', html)
        self.assertIn("<td>C</td>", html)
        self.assertIn('<th scope="row">D</th>', html)


class PasteTest(TableCase):
    def pasted(self, html: str) -> str:
        post = self.new_post()
        self.text.click()
        self.paste("text", html)
        return self.saved(post)

    def test_a_table_of_a_page(self):
        html = self.pasted(
            '<table style="width: 9px"><colgroup><col width="90"></colgroup>'
            "<thead><tr><th>A</th><th>B</th></tr></thead><tbody><tr>"
            '<td style="text-align: right; width: 50px; background: red"><b>1</b></td>'
            "<td><ul><li>x</li><li>y</li></ul></td></tr></tbody></table>"
        )
        self.assertEqual(
            rows(html),
            '<thead><tr><th scope="col">A</th><th scope="col">B</th></tr></thead>'
            '<tbody><tr><td align="right"><strong>1</strong></td><td>x<br>y</td></tr></tbody>',
        )
        self.assertEqual(
            self.table.evaluate("(node) => node.querySelectorAll('[style]').length"), 0
        )
        # WebKit reports the styles of the clipboard, though paste.mjs reads them.
        self.assertLessEqual(set(self.csp_violations), {"style-src-attr inline"})
        self.csp_violations.clear()

    def test_what_a_cell_may_not_hold(self):
        html = self.pasted(
            "<table><tr><td><h2>A</h2><pre>b\nc</pre><hr><blockquote>d</blockquote></td>"
            "<td><table><tr><td>inner</td></tr></table></td></tr></table>"
        )
        self.assertIn("A<br><code>b</code><br><code>c</code><br>d</td>", html)
        self.assertIn("<hr>", html.partition("</figure>")[2])

    def test_blocks_of_a_cell_keep_their_order(self):
        html = self.pasted(
            "<table><tr><td>A<table><tr><td>first</td></tr></table>"
            "<table><tr><td>second</td></tr></table></td></tr></table>"
        )
        self.assertLess(html.index("first"), html.index("second"))

    def test_merged_cells_stay(self):
        html = self.pasted(
            '<table><tr><td colspan="2">A</td></tr><tr><td>B</td><td>C</td></tr></table>'
        )
        self.assertEqual(
            rows(html),
            '<tbody><tr><td colspan="2">A</td></tr><tr><td>B</td><td>C</td></tr></tbody>',
        )


class BlogTest(TableCase):
    def test_a_column_stays_in_line_below_a_merged_cell(self):
        high = [cell("A") | {"rowSpan": 2}, cell("B"), cell("C", align="right") | {"rowSpan": 2}]
        grid = (high, [cell("D")], [cell("E"), cell("F"), cell("G", align="right")])
        Domain.objects.create(site=self.site, host="ada.localhost", is_primary=True)
        post = make_entry(
            Post,
            site=self.site,
            author=self.user,
            draft__title="Tides",
            draft__content=document(table(*grid), paragraph("Below")),
        )
        post.publish()
        port = urlsplit(self.live_server_url).port
        # The place of the text and not of its cell.
        script = """(cell) => {
            const range = document.createRange();
            range.selectNodeContents(cell);
            const { left, right } = range.getBoundingClientRect();
            return [left, right].map(Math.round);
        }"""
        for theme in ("default", "microblog", "photos", "plain"):
            with self.subTest(theme):
                self.site.theme = theme
                self.site.save()
                self.page.goto(f"http://ada.localhost:{port}/{post.address}/")
                places = {words: self.cell_of_blog(words).evaluate(script) for words in "BDFCG"}
                self.assertEqual(places["B"][0], places["D"][0])
                self.assertEqual(places["B"][0], places["F"][0])
                self.assertEqual(places["C"][1], places["G"][1])

    def cell_of_blog(self, words: str) -> Locator:
        return self.page.locator(".table :is(th, td)").filter(has_text=words)

    def test_it_opens_unchanged(self):
        # As the import and the dialog for Markdown make it.
        html = '<table><tr><td colspan="2">a</td></tr><tr><td>b</td><td>c</td></tr></table>'
        content = document(TABLE, *fragments.read(html), paragraph("x"))
        post = make_entry(Post, site=self.site, author=self.user, draft__content=content)
        self.open(post)
        self.page.wait_for_timeout(300)
        post.refresh_from_db()
        self.assertEqual(post.draft.content, content)

    def test_a_narrow_window_scrolls_the_table_alone(self):
        Domain.objects.create(site=self.site, host="ada.localhost", is_primary=True)
        port = urlsplit(self.live_server_url).port
        grid = [[cell("Abbreviations", header=ROW | COLUMN) for _column in range(6)]]
        link = node("paragraph", text("x"))
        post = make_entry(
            Post, site=self.site, draft__title="T", draft__content=document(table(*grid), link)
        )
        post.publish()
        for theme in ("default", "microblog", "photos", "plain"):
            with self.subTest(theme):
                self.site.theme = theme
                self.site.save()
                self.page.set_viewport_size({"width": 390, "height": 800})
                self.page.goto(f"http://ada.localhost:{port}/{post.address}/")
                self.assertEqual(self.page.evaluate("document.documentElement.scrollWidth"), 390)
                figure = self.page.locator("figure.table")
                self.assertTrue(figure.evaluate("(node) => node.scrollWidth > node.clientWidth"))
