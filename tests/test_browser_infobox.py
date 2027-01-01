# SPDX-License-Identifier: AGPL-3.0-or-later
"""The box beside the text, in the editor."""

from urllib.parse import urlsplit

from playwright.sync_api import Locator, expect

from chapisho.models import Domain, Post, Series
from tests.entries import make_entry
from tests.test_browser_editor import EditorCase
from tests.test_content import document, node, paragraph, text


def box(*paragraphs: str) -> str:
    return f'<aside class="infobox">{"".join(f"<p>{line}</p>" for line in paragraphs)}</aside>'


def headed(heading: str, *paragraphs: str) -> str:
    return box(*paragraphs).replace(
        '<aside class="infobox">', f'<aside class="infobox"><h3>{heading}</h3>'
    )


class InfoboxTest(EditorCase):
    def setUp(self):
        super().setUp()
        self.box = self.text.locator("aside")

    def new_box(self, *lines: str) -> Post:
        """A post with a box and the cursor at the end of its text."""

        post = self.new_post()
        self.text.click()
        self.insert("info box")
        self.write_lines(*lines)
        return post

    def back(self, letters: int) -> None:
        """Move the cursor. Safari scrolls the page with Home instead."""

        for _letter in range(letters):
            self.page.keyboard.press("ArrowLeft")

    def bar(self, name: str) -> Locator:
        toolbar = self.page.get_by_role("toolbar", name="Block")
        return toolbar.get_by_role("button", name=name)

    def test_paragraphs_and_a_list(self):
        post = self.new_box("One", "Two", "- three", "four")
        html = "<p>One</p><p>Two</p><ul><li>three</li><li>four</li></ul>"
        self.assertEqual(self.saved(post), f'<aside class="infobox">{html}</aside>')

        self.open(post)
        expect(self.box.locator("p")).to_have_text(["One", "Two"])

    def test_enter_on_an_empty_line_leaves_the_box(self):
        post = self.new_box("One", "", "Below")
        self.assertEqual(self.saved(post), f"{box('One')}<p>Below</p>")

    def test_a_new_line_from_a_phone_leaves_the_box_too(self):
        # Its keyboard may report the line, but no key.
        post = self.new_box("One", "")
        self.page.evaluate("""() => {
            const options = { inputType: "insertParagraph", bubbles: true, cancelable: true };
            document.querySelector("#text").dispatchEvent(new InputEvent("beforeinput", options));
        }""")
        self.page.keyboard.type("Below")
        self.assertEqual(self.saved(post), f"{box('One')}<p>Below</p>")

    def test_enter_leaves_the_list_and_then_the_box(self):
        post = self.new_box("- one", "", "", "Below")
        html = '<aside class="infobox"><ul><li>one</li></ul></aside><p>Below</p>'
        self.assertEqual(self.saved(post), html)

    def test_an_empty_line_between_two_others_stays_in_the_box(self):
        post = self.new_box("One", "Two")
        self.back(3)
        self.page.keyboard.press("Enter")
        self.page.keyboard.press("ArrowUp")
        self.page.keyboard.press("Enter")
        self.page.keyboard.type("Between")
        self.assertEqual(self.saved(post), box("One", "Between", "Two"))

    def test_the_down_arrow_leaves_the_box_at_its_end(self):
        content = document(node("infobox", paragraph("One")))
        post = make_entry(Post, site=self.site, author=self.user, draft__content=content)
        for lines in ([], ["", ""]):
            with self.subTest(lines=lines):
                self.open(post)
                self.box.locator("p").last.click()
                self.page.keyboard.press("End")
                self.page.keyboard.press("ArrowDown")
                self.page.keyboard.type("Below")
                self.assertEqual(self.saved(post), f"{box('One')}<p>Below</p>")

                empty = [node("paragraph") for _line in lines]
                post.draft.content = document(node("infobox", paragraph("One"), *empty))
                post.draft.revision += 1
                post.draft.save()

    def test_backspace_at_the_start_takes_the_box_away(self):
        post = self.new_box("One", "Two")
        self.back(3)
        self.page.keyboard.press("Backspace")
        self.assertEqual(self.saved(post), box("OneTwo"))

        self.back(3)
        self.page.keyboard.press("Backspace")
        self.assertEqual(self.saved(post), "<p>OneTwo</p>")

        self.page.keyboard.press("ControlOrMeta+z")
        self.assertEqual(self.saved(post), box("OneTwo"))

    def test_backspace_in_an_empty_box(self):
        post = self.new_box()
        expect(self.box).to_be_visible()
        self.page.keyboard.press("Backspace")
        expect(self.box).to_have_count(0)
        self.page.keyboard.type("Text")
        self.assertEqual(self.saved(post), "<p>Text</p>")

    def test_the_menu_offers_what_a_box_may_hold(self):
        self.new_box("/")
        options = self.page.get_by_role("option")
        names = ["Heading", "List", "Numbered list"]
        expect(options.locator("span")).to_have_text(names)

        self.page.keyboard.press("ArrowDown")
        self.page.keyboard.press("Enter")
        expect(self.box.locator("ul")).to_be_visible()

    def test_a_heading_from_the_menu(self):
        post = self.new_box()
        self.insert("heading")
        self.write_lines("One", "Two")
        self.assertEqual(self.saved(post), headed("One", "Two"))

        # Outside of a box, the toolbar and the Markdown make headings.
        self.write_lines("", "", "", "/heading")
        expect(self.page.get_by_role("listbox")).to_be_hidden()

    def test_every_heading_of_a_box_has_one_size(self):
        for signs in ("#", "##", "###"):
            with self.subTest(signs):
                post = self.new_box(f"{signs} One", "Two")
                self.assertEqual(self.saved(post), headed("One", "Two"))

    def test_backspace_turns_an_empty_heading_into_a_line(self):
        post = self.new_box()
        self.insert("heading")
        self.page.keyboard.press("Backspace")
        self.page.keyboard.type("One")
        self.assertEqual(self.saved(post), box("One"))

    def test_the_heading_is_a_little_larger_than_the_text(self):
        post = self.new_box("## One", "Two")
        self.saved(post)
        post.publish()
        Domain.objects.create(site=self.site, host="ada.localhost", is_primary=True)
        blog = f"http://ada.localhost:{urlsplit(self.live_server_url).port}/{post.address}/"
        size = "(node) => parseFloat(getComputedStyle(node).fontSize)"
        for theme in ("", "default", "plain"):
            with self.subTest(theme or "editor"):
                if theme:
                    self.site.theme = theme
                    self.site.save()
                    self.page.goto(blog)
                root = self.page.locator(".infobox" if theme else "#text aside")
                heading, line = root.locator("h3"), root.locator("p")
                larger = heading.evaluate(size) / line.evaluate(size)
                self.assertGreater(larger, 1.05)
                self.assertLess(larger, 1.25)
                top, inside = heading.bounding_box(), root.bounding_box()
                assert top and inside
                self.assertLess(top["y"] - inside["y"], 26)

    def test_the_toolbar_offers_what_a_box_may_hold(self):
        post = self.new_box("One")
        self.page.keyboard.press("Shift+Home")
        toolbar = self.page.get_by_role("toolbar", name="Format text")
        expect(toolbar).to_be_visible()
        for name in ("Heading", "Quote", "Turn into a link card"):
            expect(toolbar.get_by_role("button", name=name, exact=True)).to_be_hidden()

        toolbar.get_by_role("button", name="Bold").click()
        self.assertEqual(self.saved(post), box("<strong>One</strong>"))

        subheading = toolbar.get_by_role("button", name="Subheading")
        subheading.click()
        expect(subheading).to_have_attribute("aria-pressed", "true")
        self.assertEqual(self.saved(post), headed("<strong>One</strong>"))

    def test_the_markdown_for_a_quote_makes_a_line(self):
        post = self.new_box("One", "> Two")
        self.assertEqual(self.saved(post), box("One", "Two"))

    def test_code_and_a_divider_move_below_the_box(self):
        for typed, html in (("---", "<hr>"), ("``` x", "<pre><code>x</code></pre>")):
            with self.subTest(typed):
                post = self.new_box("One", typed)
                if typed == "---":
                    self.page.keyboard.type(" ")
                saved = self.saved(post)
                self.assertTrue(saved.startswith(box("One")), saved)
                self.assertIn(html, saved)

    def test_a_pasted_page(self):
        post = self.new_box("One ")
        self.paste(
            "fallback",
            "<p>first</p><h2>Top</h2><blockquote><p>said</p></blockquote><ul><li>item</li></ul><hr>"
            "<pre><code>x = 1</code></pre><p>end</p>",
        )
        inside, _, below = self.saved(post).partition("</aside>")
        for words in ("One first", "<h3>Top</h3>", "said", "<li>item</li>", "end"):
            self.assertIn(words, inside)
        for tag in ("<h2", "<blockquote", "<pre", "<hr"):
            self.assertNotIn(tag, inside)
        self.assertEqual(below, "<hr><pre><code>x = 1</code></pre>")

    def test_a_link_to_a_video_stays_a_link(self):
        post = self.new_box()
        url = "https://youtu.be/abcdefghijk"
        self.paste(url)
        self.assertEqual(self.saved(post), box(f'<a href="{url}">{url}</a>'))

    def test_an_image_goes_below_the_box(self):
        post = self.new_box("One")
        self.drop("#text aside p", "JPEG")
        expect(self.text.locator("[data-block=image] img")).to_be_visible()
        self.assertRegex(self.saved(post), f'^{box("One")}<figure class="image">')

    def test_a_box_pasted_into_a_box_stands_below_it(self):
        if self.browser.browser_type.name != "chromium":
            self.skipTest("Only Chromium lets a test use the clipboard.")
        self.context.grant_permissions(["clipboard-read", "clipboard-write"])
        post = self.new_box("One", "", "Below")
        self.page.keyboard.press("ControlOrMeta+a")
        self.page.keyboard.press("ControlOrMeta+c")
        self.box.locator("p").click()
        self.page.keyboard.press("End")
        self.page.keyboard.press("ControlOrMeta+v")
        saved = self.saved(post)
        self.assertEqual(saved.count("<aside"), saved.count("</aside>"))
        self.assertNotRegex(saved, r"<aside[^>]*>(?:(?!</aside>).)*<aside")

    def test_a_box_is_moved_and_deleted(self):
        post = self.new_post()
        self.text.click()
        self.write_lines("Above", "")
        self.insert("info box")
        self.write_lines("One", "Two")

        # The bar stays away while somebody writes.
        self.page.keyboard.press("ArrowLeft")
        self.page.keyboard.press("ArrowRight")
        self.bar("Move up").click()
        self.page.keyboard.type("!")
        self.assertEqual(self.saved(post), f"{box('One', 'Two!')}<p>Above</p>")
        expect(self.bar("Wide")).to_be_hidden()

        self.page.keyboard.press("ArrowLeft")
        self.bar("Delete block").click()
        self.page.keyboard.type("New")
        self.assertEqual(self.saved(post), "<p>New</p><p>Above</p>")

    def test_everything_selected_and_deleted(self):
        post = self.new_box("One", "Two")
        self.page.keyboard.press("ControlOrMeta+a")
        self.page.keyboard.press("Backspace")
        self.page.keyboard.type("New")
        self.assertIn("<p>New</p>", self.saved(post))
        self.assertNotIn("One", self.saved(post))

    def test_a_stored_box_opens_unchanged(self):
        content = document(node("infobox", node("paragraph", text("One", 1))))
        post = make_entry(Post, site=self.site, author=self.user, draft__content=content)
        self.open(post)
        expect(self.box).to_have_text("One")
        post.refresh_from_db()
        self.assertEqual(post.draft.content, content)


LINES = "The harbour lies behind the old town, and the boats leave it early. " * 6


def boxed(position: str) -> dict:
    """A text with a box, and blocks of each kind below it."""

    items = node("list", node("listitem", text("item"), value=1), tag="ul", listType="bullet")
    box = node("infobox", paragraph(LINES), position=position)
    return document(paragraph("Above"), box, paragraph("Beside"), items, HEADING, paragraph("End"))


HEADING = node("heading", text("Below"), tag="h2")


class PositionCase(EditorCase):
    def rect(self, locator: Locator) -> tuple[float, float, float, float]:
        """The left, right, top and bottom edge."""

        box = locator.bounding_box()
        assert box
        return box["x"], box["x"] + box["width"], box["y"], box["y"] + box["height"]

    def words(self, line: Locator) -> tuple[float, float]:
        """The left and right edge of the words, wherever their paragraph begins."""

        return line.evaluate("""(node) => {
            const range = document.createRange();
            range.selectNodeContents(node);
            const { left, right } = range.getBoundingClientRect();
            return [left, right];
        }""")

    def check(
        self,
        root: Locator,
        position: str,
        column: tuple[int, int],
        edge: int,
        box: str = "aside",
    ) -> None:
        """The box reaches from `edge` into the text column, with the lines beside it."""

        left, right, top, bottom = self.rect(root.locator(box))
        beside, item = (root.get_by_text(name, exact=True) for name in ("Beside", "item"))
        start, _ = self.words(beside)
        self.assertAlmostEqual(self.rect(beside)[2], top, delta=16)
        if position == "left":
            self.assertAlmostEqual(left, edge, delta=1)
            self.assertGreater(start, right + 16)
            # The marker of a list stands in front of its words.
            self.assertGreater(self.words(item)[0], start + 12)
        else:
            self.assertAlmostEqual(right, edge, delta=1)
            self.assertAlmostEqual(start, column[0], delta=1)
            self.assertLess(left, column[1])
        # A box belongs to its section.
        heading = root.get_by_role("heading", name="Below")
        self.assertGreater(self.rect(heading)[3], bottom + 10)
        self.assertAlmostEqual(self.words(heading)[0], column[0], delta=1)


class PositionTest(PositionCase):
    def test_on_the_blog(self):
        Domain.objects.create(site=self.site, host="ada.localhost", is_primary=True)
        port = urlsplit(self.live_server_url).port
        # The column of the text, and how far a box reaches on each side.
        themes = {"default": ((190, 910), (40, 1060)), "plain": ((246, 854), (246, 854))}
        for theme, (column, edges) in themes.items():
            for position, edge in zip(("left", "right"), edges, strict=True):
                with self.subTest(theme=theme, position=position):
                    post = make_entry(
                        Post, site=self.site, draft__title=position, draft__content=boxed(position)
                    )
                    post.publish()
                    self.site.theme = theme
                    self.site.save()
                    self.page.set_viewport_size({"width": 1100, "height": 900})
                    self.page.goto(f"http://ada.localhost:{port}/{post.address}/")
                    root = self.page.locator(".e-content")
                    self.check(root, position, column, edge)

                    self.page.set_viewport_size({"width": 500, "height": 900})
                    left, right, _, bottom = self.rect(root.locator("aside"))
                    self.assertEqual(left, self.words(root.get_by_text("Beside"))[0])
                    self.assertEqual(left, 500 - right)
                    self.assertGreater(self.rect(root.get_by_text("Beside"))[2], bottom)

    def test_in_the_editor(self):
        self.page.set_viewport_size({"width": 1100, "height": 900})
        post = make_entry(Post, site=self.site, author=self.user, draft__content=boxed("regular"))
        self.open(post)
        self.text.locator("aside").click()
        toolbar = self.page.get_by_role("toolbar", name="Block")
        for name, edge in (("Left", 40), ("Right", 1060)):
            with self.subTest(name):
                button = toolbar.get_by_role("button", name=name, exact=True)
                button.click()
                expect(button).to_have_attribute("aria-pressed", "true")
                self.check(self.text, name.lower(), (190, 910), edge)
                expect(toolbar).to_be_in_viewport(ratio=1)
                self.assertIn(f'<aside class="infobox {name.lower()}">', self.saved(post))

        self.open(post)
        self.check(self.text, "right", (190, 910), 1060)
        self.text.locator("aside").click()
        toolbar.get_by_role("button", name="Normal").click()
        self.assertIn('<aside class="infobox">', self.saved(post))
        self.page.keyboard.press("ControlOrMeta+z")
        self.assertIn('<aside class="infobox right">', self.saved(post))

    def test_the_plus_covers_no_text_of_a_box(self):
        self.page.set_viewport_size({"width": 1100, "height": 900})
        for position in ("left", "right"):
            with self.subTest(position):
                empty = node("paragraph")
                box = node("infobox", paragraph(LINES), empty, position=position)
                content = document(paragraph("Above"), box, empty, paragraph("Beside"))
                post = make_entry(Post, site=self.site, author=self.user, draft__content=content)
                self.open(post)
                plus = self.page.get_by_role("button", name="Insert a block")
                for line in (self.text.locator("> p").nth(1), self.text.locator("aside p").last):
                    line.click()
                    expect(plus).to_be_visible()
                    left, right, _, _ = self.rect(plus)
                    start, end, _, _ = self.rect(self.text.locator("aside"))
                    self.assertTrue(right <= start + 1 or left >= end, (left, right, start, end))


class SeriesPositionTest(PositionCase):
    """The box of a series stands beside the text as an info box does."""

    def part(self, position: str) -> Post:
        content = boxed(position)
        content["root"]["children"][1] = {"type": "series", "position": position}
        series, _is_new = Series.objects.get_or_create(
            site=self.site, slug="walks", defaults={"name": "Walks"}
        )
        return make_entry(
            Post,
            site=self.site,
            author=self.user,
            draft__title=f"A walk to the {position}",
            draft__content=content,
            draft__series=series,
        )

    def test_on_the_blog(self):
        Domain.objects.create(site=self.site, host="ada.localhost", is_primary=True)
        port = urlsplit(self.live_server_url).port
        themes = {"default": ((190, 910), (40, 1060)), "plain": ((246, 854), (246, 854))}
        for theme, (column, edges) in themes.items():
            for position, edge in zip(("left", "right"), edges, strict=True):
                with self.subTest(theme=theme, position=position):
                    post = self.part(position)
                    post.publish()
                    self.site.theme = theme
                    self.site.save()
                    self.page.set_viewport_size({"width": 1100, "height": 900})
                    self.page.goto(f"http://ada.localhost:{port}/{post.address}/")
                    root = self.page.locator(".e-content")
                    self.check(root, position, column, edge, ".series")

                    self.page.set_viewport_size({"width": 500, "height": 900})
                    left, right, _, bottom = self.rect(root.locator(".series"))
                    self.assertEqual(left, 500 - right)
                    self.assertGreater(self.rect(root.get_by_text("Beside"))[2], bottom)

    def test_in_the_editor(self):
        self.page.set_viewport_size({"width": 1100, "height": 900})
        post = self.part("regular")
        block = "[data-block=series]"
        self.open(post)
        self.text.locator(block).click()
        toolbar = self.page.get_by_role("toolbar", name="Block")
        for name, edge in (("Left", 40), ("Right", 1060)):
            with self.subTest(name):
                button = toolbar.get_by_role("button", name=name, exact=True)
                button.click()
                expect(button).to_have_attribute("aria-pressed", "true")
                self.check(self.text, name.lower(), (190, 910), edge, block)
                expect(toolbar).to_be_in_viewport(ratio=1)
                self.assertEqual(self.position(post), name.lower())

        self.open(post)
        self.check(self.text, "right", (190, 910), 1060, block)
        self.text.locator(block).click()
        toolbar.get_by_role("button", name="Normal").click()
        self.assertEqual(self.position(post), "regular")
        self.page.keyboard.press("ControlOrMeta+z")
        self.assertEqual(self.position(post), "right")

    def test_the_plus_stands_beside_the_box(self):
        self.page.set_viewport_size({"width": 1100, "height": 900})
        post = self.part("left")
        post.draft.content["root"]["children"].insert(2, node("paragraph"))
        post.draft.save()
        self.open(post)

        self.text.locator("> p").nth(1).click()
        plus = self.page.get_by_role("button", name="Insert a block")
        expect(plus).to_be_visible()
        self.assertGreaterEqual(
            self.rect(plus)[0], self.rect(self.text.locator("[data-block=series]"))[1]
        )

    def position(self, post: Post) -> str:
        self.saved(post)
        post.draft.refresh_from_db()
        return post.draft.content["root"]["children"][1]["position"]
