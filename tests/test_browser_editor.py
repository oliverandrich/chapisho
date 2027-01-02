# SPDX-License-Identifier: AGPL-3.0-or-later
import base64
import json
import re
from dataclasses import replace
from unittest import mock

from django.conf import settings
from django.test import override_settings
from model_bakery import baker
from playwright.sync_api import FilePayload, Locator, Route, expect

from chapisho import content, embeds, images
from chapisho.embeds import Found
from chapisho.models import Image, Membership, Post, Site, User
from tests.entries import make_entry, update_draft
from tests.browser import BrowserTestCase
from tests.test_content import document
from tests.test_image_texts import ALT, CREDIT, STATEMENT, packet
from tests.test_media import showing, single
from tests.utils import image_file, stored_image

DROP = """([selector, files]) => {
    const data = new DataTransfer();
    for (const [kind, content] of files) {
        const bytes = Uint8Array.from(atob(content), (letter) => letter.charCodeAt(0));
        const type = `image/${kind.toLowerCase()}`;
        data.items.add(new File([bytes], `a.${kind.toLowerCase()}`, { type }));
    }
    const options = { dataTransfer: data, bubbles: true, cancelable: true };
    for (const name of ["dragover", "drop"]) {
        document.querySelector(selector).dispatchEvent(new DragEvent(name, options));
    }
}"""

PASTE = """([html, text]) => {
    const data = new DataTransfer();
    if (html) data.setData("text/html", html);
    data.setData("text/plain", text);
    const options = { clipboardData: data, bubbles: true, cancelable: true };
    document.querySelector("#text").dispatchEvent(new ClipboardEvent("paste", options));
}"""


@override_settings(ROOT_URLCONF="chapisho.urls")
class EditorCase(BrowserTestCase):
    def setUp(self):
        super().setUp()
        self.site = Site.objects.create(name="Ada", slug="ada")
        self.user = baker.make(User)
        baker.make(Membership, user=self.user, site=self.site, role="author")
        self.sign_in(self.user)
        self.text = self.page.locator("#text")
        self.photos = 0

        # No test asks a real site, neither from the server nor from the editor.
        def answer(route: Route) -> None:
            route.fulfill(content_type="text/html", body=self.frame(route.request.url))

        # The live server has the host localhost, and each blog one below it.
        self.context.route(re.compile(r"^https?://(?![^/:]*localhost[/:])"), answer)
        embed = mock.patch.object(embeds, "fetch", side_effect=self.embed)
        embed.start()
        self.addCleanup(embed.stop)
        self.has_preview = True

    def save_now(self) -> None:
        """Save the text and the details, without the pause before the next request."""

        self.page.keyboard.press("ControlOrMeta+s")
        expect(self.page.locator("#save-state")).to_have_text("Saved")

    def frame(self, url: str) -> str:
        """The page of a frame whose height the editor measures."""

        return "<p>The player</p>"

    def embed(self, url: str) -> Found:
        """What the server finds at a link. A few hosts stand for the kinds of sites."""

        if not self.has_preview:
            raise OSError("The site does not answer.")

        found = Found("embed", url, title="Sea and sun", data=image_file((640, 480)).read())
        host = content.host_name(url)
        if host == "tube.example":
            return replace(found, platform="peertube")
        if frame := embeds.find_frame(url):
            return frame
        if content.find_video(url):
            return found
        return replace(found, kind="bookmark", description="All about it.", site="The Sea")

    def open(self, post: Post) -> None:
        self.page.goto(self.url(f"/studio/sites/ada/posts/{post.pk}/"))
        # Nothing works before the page holds the entry.
        expect(self.text).to_have_attribute("contenteditable", "true")

    def new_post(self) -> Post:
        post = make_entry(Post, site=self.site, author=self.user)
        self.open(post)
        return post

    def saved(self, post: Post) -> str:
        """The HTML that readers would get, after the page reported the state as saved."""

        # The text holds an image only after its upload.
        expect(self.page.locator("[data-block][aria-busy=true]")).to_have_count(0)
        # The state goes out up to a second after the change.
        self.page.keyboard.press("ControlOrMeta+s")
        expect(self.page.locator("#save-state")).to_have_text("Saved")
        post.refresh_from_db()
        return content.render(post.draft.content, images.pictures(self.site, post.draft.content))

    def photo(self, kind: str = "JPEG") -> bytes:
        """Another image each time, as a site stores the same one only once."""

        self.photos += 1
        return image_file((600, 400), kind, red=self.photos * 20).read()

    def upload(self, *names: str, photo: bytes = b"") -> None:
        files: list[FilePayload] = [
            {"name": name, "mimeType": "image/jpeg", "buffer": photo or self.photo()}
            for name in names
        ]
        with self.page.expect_file_chooser() as chooser:
            self.page.locator("[data-upload]").click()
        chooser.value.set_files(files)

    @property
    def finished_tiles(self) -> Locator:
        """The images of a gallery. A tile has buttons after its upload."""

        tile = self.page.locator("[data-tile]")
        return tile.filter(has=self.page.get_by_role("button", name="Image details"))

    def insert(self, name: str) -> None:
        self.page.keyboard.type(f"/{name}")
        # The panel with the details may have a list of options too.
        expect(self.page.get_by_role("option").locator("visible=true").first).to_be_visible()
        self.page.keyboard.press("Enter")

    def write_lines(self, *lines: str) -> None:
        for number, line in enumerate(lines):
            if number:
                self.page.keyboard.press("Enter")
            self.page.keyboard.type(line)

    def drop(self, selector: str, *kinds: str) -> None:
        files = [[kind, base64.b64encode(self.photo(kind)).decode()] for kind in kinds]
        self.page.evaluate(DROP, [selector, files])

    def paste(self, text: str, html: str = "") -> None:
        if self.browser.browser_type.name == "firefox":
            self.skipTest("Firefox gives a page's own paste event no data.")
        self.page.evaluate(PASTE, [html, text])

    def paste_block(self, block: dict) -> None:
        """What the clipboard holds after somebody copied a block of a post."""

        if self.browser.browser_type.name == "firefox":
            self.skipTest("Firefox gives a page's own paste event no data.")
        script = """(block) => {
            const data = new DataTransfer();
            data.setData("application/x-lexical-editor",
                JSON.stringify({ namespace: "chapisho", nodes: [block] }));
            const options = { clipboardData: data, bubbles: true, cancelable: true };
            document.querySelector("#text").dispatchEvent(new ClipboardEvent("paste", options));
        }"""
        self.page.evaluate(script, block)


class WritingTest(EditorCase):
    def test_the_header_fits_on_a_phone(self):
        self.context.add_cookies([{"name": "django_language", "value": "de", "url": self.url("/")}])
        self.page.set_viewport_size({"width": 360, "height": 800})
        post = self.new_post()
        self.text.click()
        self.page.keyboard.type("Hallo")
        expect(self.page.locator("#save-state")).to_have_text("Gespeichert")

        self.assertIn("Hallo", json.dumps(Post.objects.get(pk=post.pk).draft.content))
        width = self.page.evaluate("document.documentElement.scrollWidth")
        self.assertLessEqual(width, 360)

    def test_a_text_saves_itself_and_returns(self):
        self.page.goto(self.url("/studio/sites/ada/posts/"))
        self.page.get_by_role("button", name="New article").click()
        expect(self.page.get_by_label("Title", exact=True)).to_be_focused()
        expect(self.text).to_have_attribute("contenteditable", "true")

        self.page.keyboard.type("Hello")
        self.page.keyboard.press("Enter")
        self.page.keyboard.type("First line")
        # Nobody pressed anything to save.
        expect(self.page.locator("#save-state")).to_have_text("Saved")

        self.page.get_by_role("link", name="Posts").click()
        self.page.get_by_role("link", name="Hello").click()
        expect(self.page.get_by_label("Title", exact=True)).to_have_value("Hello")
        expect(self.text).to_have_text("First line")

    def test_the_editor_starts_next_to_a_content_blocker(self):
        # Wipr for Safari takes the first argument of these functions for an element.
        self.context.add_init_script("""
            for (const [type, name] of [[Node, "appendChild"], [Element, "append"]]) {
                type.prototype[name] = new Proxy(type.prototype[name], {
                    apply(target, self, args) {
                        if (args[0]) args[0].nodeName.toLowerCase();
                        return Reflect.apply(target, self, args);
                    },
                });
            }
        """)
        post = self.new_post()
        expect(self.text).to_have_attribute("contenteditable", "true")
        self.text.click()
        expect(self.page.get_by_role("button", name="Insert a block")).to_be_visible()
        self.insert("quote")
        self.page.keyboard.type("Hello")
        self.assertIn("<blockquote><p>Hello</p></blockquote>", self.saved(post))

    def test_a_title_typed_before_the_scripts_arrive_is_saved(self):
        post = make_entry(Post, site=self.site, author=self.user)
        held = []
        self.page.route("**/lexical.mjs", held.append)
        self.page.goto(self.url(f"/studio/sites/ada/posts/{post.pk}/"), wait_until="commit")
        expect(self.page.get_by_label("Title", exact=True)).to_be_focused()
        self.page.keyboard.type("Early")
        expect(self.text).not_to_have_attribute("contenteditable", "true")

        while not held:
            self.page.wait_for_timeout(20)
        held[0].continue_()
        expect(self.page.locator("#save-state")).to_have_text("Saved")
        post.refresh_from_db()
        self.assertEqual(post.draft.title, "Early")

    def test_opening_a_post_changes_nothing(self):
        post = self.new_post()
        self.text.click()
        self.page.keyboard.type("Text")
        self.saved(post)

        self.open(post)
        self.text.click()
        self.page.wait_for_timeout(1500)
        revision = post.draft.revision
        post.refresh_from_db()
        self.assertEqual(post.draft.revision, revision)

    def test_formats_and_blocks(self):
        post = self.new_post()
        keyboard = self.page.keyboard
        self.text.click()
        keyboard.type("## Head")
        keyboard.press("Enter")
        keyboard.type("some **bold** text")
        keyboard.press("Enter")
        keyboard.type("- one")
        keyboard.press("Enter")
        keyboard.press("Tab")
        keyboard.type("two")
        keyboard.press("Enter")
        keyboard.press("Shift+Tab")
        keyboard.press("Enter")
        self.insert("quote")
        keyboard.type("wise")
        keyboard.press("Enter")
        keyboard.press("Enter")
        self.insert("divider")
        keyboard.type("end")

        self.assertEqual(
            self.saved(post),
            "<h2>Head</h2><p>some <strong>bold</strong> text</p>"
            "<ul><li>one<ul><li>two</li></ul></li></ul>"
            "<blockquote><p>wise</p></blockquote><hr><p>end</p>",
        )

    def test_the_block_menu_opens_at_its_line_without_moving_the_page(self):
        post = make_entry(Post, site=self.site, author=self.user)
        lines = [{"type": "paragraph", "children": []}]
        lines += [
            {"type": "paragraph", "children": [{"type": "text", "text": "x", "format": 0}]}
            for _number in range(40)
        ]
        post.draft.content = showing(*lines, {"type": "paragraph", "children": []})
        post.draft.save()
        self.open(post)
        menu = self.page.get_by_role("listbox", name="Insert a block")

        # The menu has stood at the last line before it opens at the first one.
        for number in (-1, 0):
            with self.subTest(number):
                line = self.text.locator("> p").nth(number)
                line.click()
                self.page.wait_for_timeout(200)
                before = self.page.evaluate("scrollY")
                self.page.keyboard.type("/")
                expect(menu).to_be_visible()
                box, around = menu.bounding_box(), line.bounding_box()
                assert box and around
                below = box["y"] - around["y"] - around["height"]
                above = around["y"] - box["y"] - box["height"]
                self.assertAlmostEqual(max(below, above), 8, delta=1)
                self.assertEqual(self.page.evaluate("scrollY"), before)

                # The last option scrolls the menu alone.
                self.page.keyboard.press("ArrowUp")
                last = self.page.get_by_role("option", name="Divider")
                expect(last).to_be_in_viewport(ratio=1)
                self.assertEqual(self.page.evaluate("scrollY"), before)
                self.page.keyboard.press("Escape")
                self.page.keyboard.press("Backspace")

    def test_the_block_menu_shows_all_blocks_wherever_its_line_is(self):
        self.page.set_viewport_size({"width": 1280, "height": 800})
        line = {"type": "paragraph", "children": []}
        post = make_entry(
            Post, site=self.site, author=self.user, draft__content=showing(*[line] * 40)
        )
        post.save()
        self.open(post)
        menu = self.page.get_by_role("listbox", name="Insert a block")
        self.text.locator("> p").nth(20).scroll_into_view_if_needed()

        shown = [
            line
            for line in self.text.locator("> p").all()
            if (box := line.bounding_box()) and 60 < box["y"] < 760
        ]
        self.assertGreater(len(shown), 8)
        for number, line in enumerate(shown):
            with self.subTest(number):
                line.click()
                self.page.keyboard.type("/")
                expect(menu).to_be_in_viewport(ratio=1)
                hidden = menu.evaluate("(node) => node.scrollHeight - node.clientHeight")
                self.assertEqual(hidden, 0)
                self.page.keyboard.press("Escape")
                self.page.keyboard.press("Backspace")

    def test_a_pasted_page_keeps_the_formats_of_its_styles(self):
        # As Google Docs and Word write them.
        post = self.new_post()
        self.text.click()
        html = (
            '<p style="text-align: center">a <span style="font-weight: 700">b</span>'
            ' <i style="color: red">c</i></p>'
        )
        self.paste("a b c", html)
        self.assertEqual(self.saved(post), "<p>a <strong>b</strong> <em>c</em></p>")
        # The blog shows neither a colour nor the alignment of a paragraph.
        self.assertEqual(self.text.locator("[style*=color], [style*=align]").count(), 0)
        # WebKit reports the styles of the clipboard, though paste.mjs reads them.
        self.assertLessEqual(set(self.csp_violations), {"style-src-attr inline"})
        self.csp_violations.clear()

    def test_a_page_that_cannot_be_read_is_pasted_as_text(self):
        post = self.new_post()
        self.text.click()
        self.page.evaluate(
            "() => { DOMParser.prototype.parseFromString = () => { throw new Error('Odd') } }"
        )
        self.paste("a b", "<p>a <b>b</b></p>")
        self.assertEqual(self.saved(post), "<p>a b</p>")

    def test_the_block_menu_fits_into_a_low_window(self):
        self.page.set_viewport_size({"width": 900, "height": 560})
        self.new_post()
        self.text.click()
        for _number in range(3):
            self.page.keyboard.press("Enter")
        self.page.keyboard.type("/")
        menu = self.page.get_by_role("listbox", name="Insert a block")
        expect(menu).to_be_in_viewport(ratio=1)
        self.page.keyboard.press("ArrowUp")
        expect(self.page.get_by_role("option", name="Divider")).to_be_in_viewport(ratio=1)

    def test_the_hints_of_an_empty_article_are_lighter_than_written_text(self):
        self.new_post()
        color = "(node, part) => getComputedStyle(node, part).color"
        excerpt = self.page.locator("[data-excerpt]")
        hints = {
            self.page.locator("[data-title]").evaluate(color, "::placeholder"),
            excerpt.evaluate(color, "::placeholder"),
            self.text.evaluate(color, "::before"),
        }
        self.assertEqual(len(hints), 1)
        self.assertNotIn(excerpt.evaluate(color), hints)

    def test_the_toolbar_formats_selected_text(self):
        post = self.new_post()
        self.text.click()
        self.page.keyboard.type("words")
        self.page.keyboard.press("ControlOrMeta+a")
        toolbar = self.page.get_by_role("toolbar", name="Format text")
        for name, tag in (
            ("Bold", "strong"),
            ("Italic", "em"),
            ("Strikethrough", "s"),
            ("Code", "code"),
        ):
            with self.subTest(name):
                button = toolbar.get_by_role("button", name=name)
                button.click()
                expect(button).to_have_attribute("aria-pressed", "true")
                self.assertEqual(self.saved(post), f"<p><{tag}>words</{tag}></p>")
                button.click()
                expect(button).to_have_attribute("aria-pressed", "false")

    def test_the_toolbar_fits_on_a_small_phone(self):
        if self.browser.browser_type.name == "firefox":
            self.skipTest("Firefox keeps the pointer of a mouse.")
        post = make_entry(Post, site=self.site, author=self.user)
        page = self.new_page(
            storage_state=self.context.storage_state(),
            viewport={"width": 320, "height": 600},
            has_touch=True,
        )
        page.goto(self.url(f"/studio/sites/ada/posts/{post.pk}/"))
        # Without a cache, the scripts of the editor take a moment.
        expect(page.locator("#text")).to_have_attribute("contenteditable", "true")
        page.locator("#text").click()
        page.keyboard.type("words")
        for _letter in "words":
            page.keyboard.press("Shift+ArrowLeft")
        toolbar = page.get_by_role("toolbar", name="Format text")
        expect(toolbar).to_be_visible()

        self.assertTrue(page.evaluate("matchMedia('(pointer: coarse)').matches"))
        for number in range(toolbar.get_by_role("button").count()):
            box = toolbar.get_by_role("button").nth(number).bounding_box()
            assert box
            self.assertGreaterEqual(box["x"], 8)
            self.assertLessEqual(box["x"] + box["width"], 312)

    def test_underlined_text_also_shows_its_strikethrough(self):
        post = self.new_post()
        self.text.click()
        self.page.keyboard.type("words")
        self.page.keyboard.press("ControlOrMeta+a")
        self.page.keyboard.press("ControlOrMeta+u")
        self.page.get_by_role("button", name="Strikethrough").click()
        self.assertEqual(self.saved(post), "<p><u><s>words</s></u></p>")
        words = self.text.get_by_text("words").last
        expect(words).to_have_css("text-decoration-line", "underline line-through")

    def test_the_keys_for_strikethrough(self):
        post = self.new_post()
        self.text.click()
        self.page.keyboard.type("words")
        self.page.keyboard.press("ControlOrMeta+a")

        self.page.keyboard.press("ControlOrMeta+Shift+x")
        self.assertEqual(self.saved(post), "<p><s>words</s></p>")

        self.page.keyboard.press("ControlOrMeta+Shift+x")
        self.assertEqual(self.saved(post), "<p>words</p>")

    def test_a_link(self):
        post = self.new_post()
        self.text.click()
        self.page.keyboard.type("words")
        self.page.keyboard.press("ControlOrMeta+a")
        self.page.get_by_role("button", name="Link", exact=True).click()
        self.page.keyboard.type("a.example")
        self.page.keyboard.press("Enter")
        self.assertEqual(self.saved(post), '<p><a href="https://a.example">words</a></p>')

    def test_an_address_that_is_none_stays_in_the_field(self):
        post = self.new_post()
        self.text.click()
        self.page.keyboard.type("words")
        self.page.keyboard.press("ControlOrMeta+a")
        self.page.get_by_role("button", name="Link", exact=True).click()
        address = self.page.get_by_label("Link address")
        hint = "(field) => field.validationMessage"
        for text in ("no address", "tel:+491234"):
            for button in (None, "Apply link"):
                with self.subTest(text, button=button):
                    address.fill(text)
                    self.assertEqual(address.evaluate(hint), "")
                    if button:
                        self.page.get_by_role("button", name=button).click()
                    else:
                        address.press("Enter")
                    expect(address).to_be_focused()
                    expect(address).to_have_value(text)
                    self.assertIn("This is no address.", address.evaluate(hint))

        address.fill("a.example")
        address.press("Enter")
        expect(address).to_be_hidden()
        self.assertEqual(self.saved(post), '<p><a href="https://a.example">words</a></p>')

    def test_the_depth_of_a_list_is_limited(self):
        post = self.new_post()
        self.text.click()
        self.page.keyboard.type("- one")
        for _number in range(12):
            self.page.keyboard.press("Tab")
        self.assertEqual(self.saved(post).count("<ul>"), 9)

    def test_pasted_pages_can_be_saved(self):
        post = self.new_post()
        self.text.click()
        self.paste(
            "fallback",
            "<h1>Top</h1><ul><li><h2>In a list</h2><p>one</p><p>two</p></li></ul>"
            "<blockquote><p>a</p><p>b</p><ul><li>c</li></ul></blockquote>"
            "<table><tr><td>cell</td><td><b>bold</b></td></tr></table>"
            "<pre><code>x = 1\ny = 2</code></pre><img src='https://a.example/x.png'>"
            "<p><a href='javascript:alert(1)'>bad</a><script>alert(1)</script></p>"
            "<iframe src='https://a.example'></iframe><hr><details>more</details>"
            "<ol><li>1<ol><li>1.1<ol><li>1.1.1</li></ol></li></ol></li></ol>",
        )
        html = self.saved(post)
        for text in ("Top", "In a list", "two", "cell", "1.1.1", "more"):
            self.assertIn(text, html)
        self.assertNotIn("javascript", html)

    def test_blank_lines_of_a_pasted_text_leave_no_paragraphs(self):
        post = self.new_post()
        self.text.click()
        self.paste("One\n\nTwo\r\n\r\nThree\n \t\n\n  Four\nFive")
        # The blog leaves out an empty paragraph, so only the editor would show it.
        expect(self.text.locator("p")).to_have_text(["One", "Two", "Three", "Four", "Five"])
        self.assertEqual(self.saved(post).count("<p>"), 5)

    def test_pasted_code_keeps_its_blank_lines(self):
        post = self.new_post()
        self.text.click()
        self.page.keyboard.type("``` ")
        self.paste("x = 1\n\ny = 2")
        self.assertIn("x = 1\n\ny = 2", self.saved(post))

    def test_blocks_pasted_into_a_text_move_out_of_it(self):
        post = self.new_post()
        self.text.click()
        for tag in ("blockquote", "h2", "pre", "ul><li", "a href='https://a.example'"):
            end = "</li></ul>" if tag == "ul><li" else f"</{tag.split()[0]}>"
            self.paste("x", f"<{tag}>before<hr>after{end}<p>end</p>")
            self.page.keyboard.press("Enter")
        html = self.saved(post)
        self.assertEqual(html.count("<hr>"), 5)
        self.assertEqual(html.count("before"), 5)
        self.assertEqual(html.count("after"), 5)


class BlockTest(EditorCase):
    def test_files_dropped_on_a_block_fill_it(self):
        post = self.new_post()
        self.text.click()
        self.insert("image")
        # The block holds one image, so it takes the first one.
        self.drop("[data-block=image] [data-upload]", "PNG", "JPEG")
        expect(self.page.locator("[data-block=image] img")).to_have_js_property("naturalWidth", 600)

        self.page.locator("#text > p").last.click()
        self.insert("gallery")
        self.drop("[data-block=gallery] [data-upload]", "PNG")
        expect(self.finished_tiles).to_have_count(1)
        self.drop("[data-tile] img", "PNG", "JPEG")
        expect(self.finished_tiles).to_have_count(3)
        self.assertEqual(Image.objects.count(), 4)

        self.saved(post)
        kinds = [node["type"] for node in post.draft.content["root"]["children"]]
        self.assertEqual(kinds, ["image", "gallery", "paragraph"])

    def test_a_refused_image_of_a_gallery_is_explained(self):
        self.new_post()
        self.text.click()
        self.insert("gallery")
        with self.page.expect_file_chooser() as chooser:
            self.page.locator("[data-upload]").click()
        good: FilePayload = {
            "name": "a.jpg",
            "mimeType": "image/jpeg",
            "buffer": image_file((600, 400)).read(),
        }
        chooser.value.set_files([good, {**good, "buffer": b"no image"}])
        expect(self.finished_tiles).to_have_count(1)
        expect(self.page.locator("[data-block]").get_by_role("alert")).to_contain_text("JPEG")

    def test_many_images_do_not_all_travel_at_once(self):
        self.new_post()
        self.text.click()
        self.insert("gallery")
        under_way, most = 0, 0

        def count(change: int) -> None:
            nonlocal under_way, most
            under_way += change
            most = max(most, under_way)

        def is_upload(request) -> bool:
            return request.method == "POST" and request.url.endswith("/images/")

        self.page.on("request", lambda request: count(is_upload(request)))
        self.page.on("requestfinished", lambda request: count(-is_upload(request)))
        self.upload(*(f"{number}.jpg" for number in range(8)))
        expect(self.finished_tiles).to_have_count(8)
        self.assertLessEqual(most, 2)

    def test_a_video_link_leaves_the_cursor_where_somebody_clicked(self):
        post = self.new_post()
        self.text.click()
        self.insert("video")
        self.page.keyboard.type("https://youtu.be/dQw4w9WgXcQ")
        # Beside the block's own bar, which covers a part of the title.
        self.page.get_by_label("Title", exact=True).click(position={"x": 5, "y": 10})
        self.page.keyboard.type("My title")
        expect(self.page.get_by_label("Title", exact=True)).to_have_value("My title")
        # Its details lead to another save, which must not outlive the test.
        expect(self.page.locator("[data-block=embed]")).to_contain_text("Sea and sun")
        self.assertIn('data-video="dQw4w9WgXcQ"', self.saved(post))

    def test_an_image(self):
        post = self.new_post()
        self.text.click()
        self.insert("image")
        self.upload("a.jpg")
        self.page.get_by_label("Caption (optional)").fill("A caption")
        self.describe_image(self.text, "A blue area")
        self.page.get_by_role("button", name="Wide").click()

        html = self.saved(post)
        image = Image.objects.get()
        self.assertIn(f'src="{image.file.url}" width="600" height="400" alt="A blue area"', html)
        self.assertIn('class="image wide"', html)
        self.assertIn("<figcaption>A caption</figcaption>", html)
        # The text names the image by its number.
        self.assertNotIn("/media/", json.dumps(post.draft.content))

        self.open(post)
        shown = self.page.locator("[data-block=image] img")
        expect(shown).to_have_js_property("naturalWidth", 600)

    def test_a_gallery(self):
        post = self.new_post()
        self.text.click()
        self.insert("gallery")
        self.upload("a.jpg", "b.jpg", "c.jpg")
        first = self.page.locator("[data-tile]").first
        self.describe_image(first, "the first")
        first.hover()
        first.get_by_role("button", name="Move right").click()
        self.page.locator("[data-tile]").last.hover()
        self.page.locator("[data-tile]").last.get_by_role("button", name="Remove image").click()
        expect(self.page.locator("[data-tile]")).to_have_count(2)

        self.saved(post)
        gallery = post.draft.content["root"]["children"][0]
        described = {"image": Image.objects.get(alt="the first").pk}
        self.assertEqual(gallery["images"][1], described)
        self.assertEqual(Image.objects.filter(alt="").count(), 2)

    def test_enter_presses_a_button_of_a_block(self):
        post = self.new_post()
        self.text.click()
        self.write_lines("Before", "")
        self.insert("image")
        block = self.text.locator("[data-block=image]")
        # Lexical puts an <img> of its own in front of a block at the start.
        blocks = self.text.locator("> :is(p, figure)")
        with self.page.expect_file_chooser() as chooser:
            block.get_by_role("button", name="Upload").press("Enter")
        file: FilePayload = {"name": "a.jpg", "mimeType": "image/jpeg", "buffer": self.photo()}
        chooser.value.set_files(file)
        expect(block).to_have_attribute("aria-busy", "false")
        number = blocks.count()

        block.get_by_role("button", name="Wide").press("Enter")
        expect(block.get_by_role("button", name="Wide")).to_have_attribute("aria-pressed", "true")
        block.get_by_role("button", name="Move up").press("Enter")
        expect(blocks.first).to_have_attribute("data-block", "image")
        expect(blocks).to_have_count(number)

        self.saved(post)
        image = post.draft.content["root"]["children"][0]
        self.assertEqual((image["type"], image["size"]), ("image", "wide"))

    def test_enter_moves_an_image_of_a_gallery(self):
        post = self.new_post()
        self.text.click()
        self.insert("gallery")
        self.upload("a.jpg", "b.jpg")
        expect(self.finished_tiles).to_have_count(2)
        self.saved(post)
        before = post.draft.content["root"]["children"]

        self.finished_tiles.first.get_by_role("button", name="Move right").press("Enter")
        self.saved(post)
        after = post.draft.content["root"]["children"]
        self.assertEqual(after[0]["images"], before[0]["images"][::-1])
        self.assertEqual(len(after), len(before))

    def test_a_moved_image_of_a_gallery_keeps_the_focus(self):
        post = self.new_post()
        self.text.click()
        self.insert("gallery")
        self.upload("a.jpg", "b.jpg", "c.jpg")
        tiles = self.finished_tiles
        expect(tiles).to_have_count(3)
        self.saved(post)
        before = post.draft.content["root"]["children"][0]["images"]

        # At the end the tile has one arrow left.
        tiles.first.get_by_role("button", name="Move right").focus()
        for place, name in (
            (1, "Move right"),
            (2, "Move left"),
            (1, "Move left"),
            (0, "Move right"),
        ):
            self.page.keyboard.press("Enter")
            expect(tiles.nth(place).get_by_role("button", name=name)).to_be_focused()
            self.saved(post)
            images = post.draft.content["root"]["children"][0]["images"]
            self.assertEqual(images[place], before[0])

    def test_the_details_of_an_image_are_edited_beside_the_text(self):
        image = stored_image(self.site, self.user, image_file((600, 400)))
        post = self.new_post()
        gallery = {"type": "gallery", "images": [{"image": image.pk}]}
        post.draft.content = showing(
            {"type": "image", "image": image.pk, "caption": "Here"}, gallery
        )
        post.draft.save()
        self.open(post)
        page = self.page
        block = self.text.locator("[data-block=image]")
        block.locator("img").click()
        details = block.get_by_role("button", name="Image details")
        # The labels are there as long as nobody has described the image.
        labels = self.text.get_by_role("button", name="Alt text missing")
        expect(labels).to_have_count(2)

        # An error stays in the dialog, and so does what somebody wrote.
        details.click()
        dialog = page.get_by_role("dialog", name="Image")
        dialog.get_by_label("Description").fill("Fog at sea")
        dialog.get_by_label("Link of the credit").fill("https://example.org/")
        dialog.get_by_role("button", name="Save changes").click()
        expect(dialog.get_by_text("The link needs a text.")).to_be_visible()
        page.mouse.click(5, 300)
        for _press in range(4):
            page.keyboard.press("Escape")
            page.wait_for_timeout(50)
        expect(dialog.get_by_label("Description")).to_have_value("Fog at sea")

        # So it does while somebody is signed out.
        dialog.get_by_label("Credit", exact=True).fill("Jane")
        cookies = self.context.cookies()
        self.context.clear_cookies(name="sessionid")
        dialog.get_by_role("button", name="Save changes").click()
        expect(dialog.get_by_role("alert").last).to_contain_text("Nothing was saved")
        self.context.add_cookies([dict(cookie) for cookie in cookies])  # ty: ignore[invalid-argument-type]
        dialog.get_by_role("button", name="Save changes").click()
        expect(dialog).to_be_hidden()

        # Every use of the image knows it, and the text goes on where it was.
        expect(labels).to_have_count(0)
        expect(self.text.locator("img[alt='Fog at sea']")).to_have_count(2)
        expect(details).to_be_visible()
        image.refresh_from_db()
        self.assertEqual((image.alt, image.credit), ("Fog at sea", "Jane"))
        self.assertEqual(self.saved(post).count('alt="Fog at sea"'), 2)
        self.assertNotIn("Fog", json.dumps(post.draft.content))

    def test_the_label_for_a_missing_alt_text_opens_the_details(self):
        image = stored_image(self.site, self.user, image_file((600, 400)))
        post = self.new_post()
        post.draft.content = showing(
            {"type": "image", "image": image.pk},
            {"type": "gallery", "images": [{"image": image.pk}]},
        )
        post.draft.save()
        self.open(post)
        for kind in ("image", "gallery"):
            with self.subTest(kind):
                block = self.text.locator(f"[data-block={kind}]")
                # It is there without a click on the block, and lies on the image.
                label = block.get_by_role("button", name="Alt text missing")
                expect(label).to_be_visible()
                box, around = label.bounding_box(), block.locator("img").bounding_box()
                assert box and around
                self.assertGreater(box["x"], around["x"])
                bottom = around["y"] + around["height"]
                self.assertTrue(bottom - 60 < box["y"] < bottom - box["height"])

                label.click()
                dialog = self.page.get_by_role("dialog", name="Image")
                expect(dialog.get_by_label("Description")).to_be_visible()
                self.page.keyboard.press("Escape")
                expect(dialog).to_be_hidden()

        label.click()
        dialog.get_by_label("Description").fill("Fog")
        dialog.get_by_role("button", name="Save changes").click()
        expect(label).to_be_hidden()
        # The label is gone, so the focus is at the button that opens the same dialog.
        if self.browser.browser_type.name != "webkit":
            expect(block.get_by_role("button", name="Image details")).to_be_focused()

    def test_the_form_of_an_image_is_as_high_as_the_image(self):
        self.page.set_viewport_size({"width": 1400, "height": 1000})
        heights = []
        for size in ((1500, 1000), (1500, 300)):
            with self.subTest(size=size):
                image = stored_image(self.site, self.user, image_file(size))
                post = self.new_post()
                post.draft.content = showing({"type": "image", "image": image.pk})
                post.draft.save()
                self.open(post)
                self.text.get_by_role("button", name="Alt text missing").click()
                dialog = self.page.get_by_role("dialog", name="Image")
                field = dialog.get_by_label("Description")
                expect(field).to_be_visible()

                shown = dialog.locator("picture").bounding_box()
                last = dialog.get_by_label("Link of the credit").bounding_box()
                box = field.bounding_box()
                assert shown and last and box
                # The description takes the room, or the area around a flat image does.
                bottom = shown["y"] + shown["height"]
                self.assertAlmostEqual(last["y"] + last["height"], bottom, delta=1)
                heights.append(box["height"])
        self.assertGreater(heights[0], heights[1] + 100)

    def test_a_photo_brings_its_texts_along(self):
        post = self.new_post()
        self.text.click()
        self.insert("image")
        photo = image_file((600, 400), xmp=packet(ALT + CREDIT + STATEMENT)).read()
        with self.page.expect_file_chooser() as chooser:
            self.text.get_by_role("button", name="Upload").click()
        chooser.value.set_files({"name": "a.jpg", "mimeType": "image/jpeg", "buffer": photo})
        self.text.get_by_role("button", name="Image details").click()
        dialog = self.page.get_by_role("dialog", name="Image")
        expect(dialog.get_by_label("Description")).to_have_value("Coast at six")
        expect(dialog.get_by_label("Credit", exact=True)).to_have_value("Agency & Co")
        expect(dialog.get_by_label("Link of the credit")).to_have_value("https://a.example/r")
        expect(self.text.get_by_role("button", name="Alt text missing")).to_have_count(0)
        self.page.keyboard.press("Escape")
        self.assertIn(">Agency &amp; Co</a>", self.saved(post))

    def test_the_same_photo_is_uploaded_once(self):
        photo = image_file((600, 400)).read()
        image = stored_image(self.site, self.user, image_file((600, 400)))
        Image.objects.filter(pk=image.pk).update(alt="Fog at sea")
        post = self.new_post()
        self.text.click()
        self.insert("gallery")
        self.upload("a.jpg", "b.jpg", photo=photo)

        # The page knows its description at once.
        expect(self.finished_tiles).to_have_count(2)
        expect(self.text.locator("img[alt='Fog at sea']")).to_have_count(2)
        self.saved(post)
        gallery = post.draft.content["root"]["children"][0]
        self.assertEqual(gallery["images"], [{"image": image.pk}] * 2)
        self.assertEqual(Image.objects.count(), 1)

    def test_the_details_of_an_image_deleted_meanwhile(self):
        image = stored_image(self.site, self.user, image_file((600, 400)))
        post = self.new_post()
        post.draft.content = showing({"type": "image", "image": image.pk})
        post.draft.save()
        self.open(post)
        self.text.locator("[data-block=image] img").click()
        image.delete()
        self.text.get_by_role("button", name="Image details").click()
        dialog = self.page.get_by_role("dialog", name="Image")
        expect(dialog).to_contain_text("This image no longer exists.")
        # Beside the dialog.
        self.page.mouse.click(5, 300)
        expect(dialog).to_be_hidden()

    def test_a_refused_file_is_explained(self):
        self.new_post()
        self.text.click()
        self.insert("image")
        with self.page.expect_file_chooser() as chooser:
            self.page.locator("[data-upload]").click()
        chooser.value.set_files({"name": "a.jpg", "mimeType": "image/jpeg", "buffer": b"no image"})
        expect(self.page.locator("[data-block]").get_by_role("alert")).to_contain_text("JPEG")

    def test_an_image_copied_from_another_post(self):
        source = image_file((600, 400))
        image = stored_image(self.site, self.user, source)
        self.new_post()
        self.text.click()
        block = {"type": "image", "version": 1, "image": image.pk, "caption": "", "size": "wide"}
        self.paste_block(block)
        shown = self.page.locator("[data-block=image] img")
        expect(shown).to_have_js_property("naturalWidth", 600)

    def test_the_bar_works_from_a_field_that_the_keyboard_reached(self):
        self.new_post()
        self.text.click()
        self.insert("image")
        self.upload("a.jpg")
        block = self.page.locator("[data-block=image]")
        expect(block).to_have_attribute("aria-busy", "false")
        self.text.locator("p").last.click()
        expect(block).not_to_have_class(re.compile("selected"))

        # Safari takes the focus from the field without giving it to the button.
        self.page.get_by_label("Caption (optional)").focus()
        block.get_by_role("button", name="Wide").click()
        expect(block).to_have_attribute("data-size", "wide")

    def test_a_video(self):
        post = self.new_post()
        self.text.click()
        self.insert("video")
        self.page.keyboard.type("mailto:ada@a.example")
        self.page.keyboard.press("Enter")
        expect(self.page.locator("[data-block]").get_by_role("alert")).to_have_text(
            "This link is not supported."
        )
        field = self.page.get_by_label("Link to embed")
        field.fill("https://www.youtube.com/live/dQw4w9WgXcQ")
        field.press("Enter")
        self.assertIn('data-video="dQw4w9WgXcQ"', self.saved(post))

    def test_a_video_of_peertube(self):
        post = self.new_post()
        self.text.click()
        self.insert("embed")
        # Without https://, as somebody types it.
        self.page.keyboard.type("tube.example/w/abc")
        self.page.keyboard.press("Enter")
        block = self.page.locator("[data-block=embed]")
        expect(block).to_contain_text("Sea and sun")
        expect(block.locator("> img")).to_have_js_property("naturalWidth", 640)
        self.assertIn('data-video="abc" data-host="tube.example"', self.saved(post))

    def test_the_link_of_a_frame_becomes_the_frame(self):
        post = self.new_post()
        self.text.click()
        self.paste("https://www.tiktok.com/@ada/video/12345")
        block = self.page.locator("[data-block=embed]")
        expect(block.get_by_label("Title of the content")).to_have_value("TikTok")
        self.assertIn('href="https://www.tiktok.com/player/v1/12345"', self.saved(post))

    def test_another_page_becomes_a_link_card(self):
        post = self.new_post()
        self.text.click()
        self.insert("embed")
        self.page.keyboard.type("https://sea.example/boats")
        self.page.keyboard.press("Enter")
        self.page.keyboard.type("Below")
        card = self.page.locator("[data-block=bookmark]")
        expect(card.get_by_label("Title of the page")).to_have_value("Sea and sun")
        expect(card.locator("img")).to_be_visible()
        expect(self.page.locator("[data-block=embed]")).to_have_count(0)
        html = self.saved(post)
        self.assertIn("All about it.", html)
        self.assertLess(html.index("All about it."), html.index("<p>Below</p>"))

        # One step back leads to the empty block, as for a video.
        self.page.keyboard.press("ControlOrMeta+z")
        self.page.keyboard.press("ControlOrMeta+z")
        expect(card).to_have_count(0)

    def test_a_page_that_does_not_answer_becomes_a_card_without_words(self):
        post = self.new_post()
        self.text.click()
        self.has_preview = False
        self.insert("embed")
        self.page.keyboard.type("https://sea.example/boats")
        self.page.keyboard.press("Enter")
        card = self.page.locator("[data-block=bookmark]")
        expect(card.get_by_role("alert").last).to_contain_text("write the title yourself")
        card.get_by_label("Title of the page").fill("Boats")
        self.assertIn('<a href="https://sea.example/boats">Boats</a>', self.saved(post))

    def test_writing_goes_on_below_a_video(self):
        post = self.new_post()
        self.text.click()
        self.insert("video")
        self.page.keyboard.type("https://youtu.be/dQw4w9WgXcQ")
        self.page.keyboard.press("Enter")
        self.page.keyboard.type("Below")

        html = self.saved(post)
        self.assertLess(html.index("data-video"), html.index("Below"))

    def click_below(self) -> None:
        box = self.text.locator("> *").last.bounding_box()
        assert box
        self.page.mouse.click(box["x"] + 200, box["y"] + box["height"] + 80)

    def test_a_click_below_the_last_block_goes_on_with_a_paragraph(self):
        for start, html in (
            ("``` ", "<pre><code>In</code></pre><p>Below</p>"),
            ("> ", "<blockquote><p>In</p></blockquote><p>Below</p>"),
            ("- ", "<ul><li>In</li></ul><p>Below</p>"),
            ("## ", "<h2>In</h2><p>Below</p>"),
            # A paragraph is there already.
            ("", "<p>InBelow</p>"),
        ):
            with self.subTest(start):
                post = self.new_post()
                self.text.click()
                self.page.keyboard.type(start)
                self.page.keyboard.type("In")
                self.click_below()
                self.page.keyboard.type("Below")
                self.assertEqual(self.saved(post), html)

    def test_a_selection_may_end_below_the_last_block(self):
        post = self.new_post()
        self.text.click()
        self.page.keyboard.type("``` ")
        self.page.keyboard.type("selected")
        box = self.text.locator("code").bounding_box()
        assert box
        self.page.mouse.move(box["x"] + 19, box["y"] + 28)
        self.page.mouse.down()
        self.page.mouse.move(box["x"] + 300, box["y"] + box["height"] + 80, steps=5)
        self.page.mouse.up()
        self.assertEqual(self.page.evaluate("getSelection().toString().trim()"), "selected")
        self.assertEqual(self.saved(post), "<pre><code>selected</code></pre>")

        # A plain click ends the selection and goes on below.
        self.click_below()
        self.page.keyboard.type("Below")
        self.assertEqual(self.saved(post), "<pre><code>selected</code></pre><p>Below</p>")

    def test_a_selection_may_begin_below_the_last_block(self):
        post = self.new_post()
        self.text.click()
        self.page.keyboard.type("``` ")
        self.page.keyboard.type("selected")
        box = self.text.locator("code").bounding_box()
        assert box
        start, below = (box["x"] + 19, box["y"] + 28), (box["x"] + 300, box["y"] + 160)
        selected = "getSelection().toString().trim()"
        self.page.mouse.move(*below)
        self.page.mouse.down()
        self.page.mouse.move(*start, steps=5)
        self.page.mouse.up()
        self.assertEqual(self.page.evaluate(selected), "selected")

        self.page.mouse.click(*start)
        self.assertEqual(self.page.evaluate(selected), "")
        self.page.keyboard.down("Shift")
        self.page.mouse.click(*below)
        self.page.keyboard.up("Shift")
        self.assertEqual(self.page.evaluate(selected), "selected")
        self.assertEqual(self.saved(post), "<pre><code>selected</code></pre>")

    def test_a_click_below_a_block_without_text_goes_on_with_a_paragraph(self):
        for kind in ("rule", "image"):
            with self.subTest(kind):
                post = self.new_post()
                post.draft.content = document({"type": "horizontalrule", "version": 1})
                if kind == "image":
                    post.draft.content = single(
                        stored_image(self.site, self.user, image_file((600, 90)))
                    )
                post.draft.save()
                self.open(post)
                self.click_below()
                self.page.keyboard.type("Below")
                self.assertTrue(self.saved(post).endswith("<p>Below</p>"))
                self.assertEqual(len(post.draft.content["root"]["children"]), 2)

    def test_the_down_arrow_leaves_the_code_at_its_end(self):
        post = self.new_post()
        self.text.click()
        self.page.keyboard.type("``` ")
        self.page.keyboard.type("one")
        self.page.keyboard.press("Enter")
        self.page.keyboard.type("two")
        # Inside of the code, the key moves the cursor.
        self.page.keyboard.press("ArrowUp")
        self.page.keyboard.press("ArrowDown")
        self.page.keyboard.type("!")
        self.assertEqual(self.saved(post), "<pre><code>one\ntwo!</code></pre>")

        self.page.keyboard.press("ArrowDown")
        self.page.keyboard.type("Below")
        self.assertEqual(self.saved(post), "<pre><code>one\ntwo!</code></pre><p>Below</p>")

        # The next time, the paragraph is there.
        self.text.locator("code").click(position={"x": 60, "y": 50})
        self.page.keyboard.press("ArrowDown")
        self.page.keyboard.press("ArrowDown")
        self.assertEqual(self.saved(post).count("<p>"), 1)

    def test_the_down_arrow_leaves_code_that_ends_with_an_empty_line(self):
        for lines in (0, 1):
            with self.subTest(lines=lines):
                post = self.new_post()
                self.text.click()
                self.page.keyboard.type("``` ")
                for _ in range(lines):
                    self.page.keyboard.press("Enter")
                self.page.keyboard.press("ArrowDown")
                self.page.keyboard.type("Below")
                self.assertTrue(self.saved(post).endswith("<p>Below</p>"))

    def test_a_video_gets_its_preview_image_and_a_size(self):
        post = self.new_post()
        self.text.click()
        self.has_preview = False
        self.paste("https://youtu.be/dQw4w9WgXcQ")
        block = self.page.locator("[data-block=embed]")
        expect(block.get_by_role("alert").last).to_have_text(
            "The preview image could not be loaded."
        )

        self.has_preview = True
        block.locator("[data-card] span").first.click()
        reload = block.get_by_role("button", name="Load again")
        reload.click()
        expect(block).to_contain_text("Sea and sun")
        poster = block.locator("> img")
        expect(poster).to_have_js_property("naturalWidth", 640)

        # A failure keeps what is there.
        self.has_preview = False
        reload.click()
        expect(block.get_by_role("alert").last).to_have_text(
            "The preview image could not be loaded."
        )
        expect(block).to_contain_text("Sea and sun")
        expect(poster).to_be_visible()
        self.has_preview = True
        block.get_by_role("button", name="Wide").click()
        self.saved(post)
        image = Image.objects.get()
        (node,) = [n for n in post.draft.content["root"]["children"] if n["type"] == "embed"]
        self.assertEqual(
            (node["image"], node["title"], node["size"]), (image.pk, "Sea and sun", "wide")
        )

        # The page knows the image after a reload too.
        self.open(post)
        expect(poster).to_have_js_property("naturalWidth", 640)
        block.locator("[data-card] strong").click()
        block.get_by_role("button", name="Remove image").click()
        expect(poster).to_be_hidden()
        expect(block.get_by_role("button", name="Load again")).to_be_visible()

    def test_a_page_that_lost_its_video_keeps_the_block(self):
        url = "https://sea.example/w/1"
        node = {"type": "embed", "version": 1, "url": url, "platform": "peertube", "title": "Fog"}
        post = make_entry(Post, site=self.site, author=self.user, draft__content=document(node))
        self.open(post)
        block = self.page.locator("[data-block=embed]")
        block.locator("[data-card] strong").click()
        block.get_by_role("button", name="Load again").click()
        expect(block.get_by_role("alert").last).to_have_text(
            "The preview image could not be loaded."
        )
        expect(block).to_contain_text("Fog")

    def test_loading_again_never_empties_a_video(self):
        source = image_file((600, 400))
        image = stored_image(self.site, self.user, source)
        node = {"type": "embed", "version": 1, "url": "https://youtu.be/dQw4w9WgXcQ"}
        node |= {"title": "Fog", "image": image.pk}
        post = make_entry(Post, site=self.site, author=self.user, draft__content=document(node))
        self.open(post)
        block = self.page.locator("[data-block=embed]")
        poster = block.locator("> img")
        block.locator("[data-card] strong").click()
        reload = block.get_by_role("button", name="Load again")

        # A server that sends no image, and then one whose title is late.
        found = Found("embed", "https://youtu.be/dQw4w9WgXcQ")
        with mock.patch.object(embeds, "fetch", return_value=found):
            reload.click()
            expect(block.get_by_role("alert").last).to_have_text(
                "The preview image could not be loaded."
            )
        expect(poster).to_have_js_property("naturalWidth", 600)

        found = replace(found, data=image_file((640, 480)).read())
        with mock.patch.object(embeds, "fetch", return_value=found):
            reload.click()
            expect(poster).to_have_js_property("naturalWidth", 640)
        expect(block).to_contain_text("Fog")

    def test_a_late_answer_for_another_link_changes_nothing(self):
        post = self.new_post()
        self.text.click()
        held = []
        self.page.route("**/embeds/", held.append)
        self.insert("video")
        field = self.page.get_by_label("Link to embed")
        field.fill("https://youtu.be/dQw4w9WgXcQ")
        field.press("Enter")
        while not held:
            self.page.wait_for_timeout(20)

        self.page.keyboard.press("ControlOrMeta+z")
        expect(field).to_be_visible()
        with self.page.expect_response("**/embeds/"):
            held[0].continue_()
        self.saved(post)
        embed = [n for n in post.draft.content["root"]["children"] if n["type"] == "embed"]
        self.assertEqual([(n["url"], n["image"], n["title"]) for n in embed], [("", 0, "")])

    def test_a_missing_preview_image_can_be_removed_and_loaded(self):
        node = {"type": "embed", "version": 1, "url": "https://youtu.be/dQw4w9WgXcQ", "image": 999}
        post = make_entry(Post, site=self.site, author=self.user, draft__content=document(node))
        self.open(post)
        block = self.page.locator("[data-block=embed]")
        expect(block.get_by_role("alert").last).to_have_text("This image no longer exists.")
        block.locator("[data-card] span").first.click()
        expect(block.get_by_role("button", name="Load again")).to_be_visible()
        block.get_by_role("button", name="Remove image").click()
        expect(block.locator("[data-card] [role=alert]")).to_be_empty()
        self.saved(post)
        self.assertEqual(post.draft.content["root"]["children"][0]["image"], 0)

    def test_a_video_from_before_the_preview_images(self):
        node = {"type": "embed", "version": 1, "url": "https://youtu.be/dQw4w9WgXcQ"}
        post = make_entry(Post, site=self.site, author=self.user, draft__content=document(node))
        self.open(post)
        block = self.page.locator("[data-block=embed]")
        block.locator("[data-card] span").first.click()
        block.get_by_role("button", name="Load again").click()
        expect(block).to_contain_text("Sea and sun")
        self.assertIn('data-video="dQw4w9WgXcQ"', self.saved(post))


class SavingTest(EditorCase):
    def write(self, text: str) -> None:
        self.text.click()
        self.page.keyboard.press("ControlOrMeta+End")
        self.page.keyboard.type(text)

    def test_the_older_of_two_tabs_overwrites_nothing(self):
        post = self.new_post()
        self.write("newer")
        self.saved(post)
        # A tab without the lock, such as one whose computer slept while the other one wrote.
        other = self.context.new_page()
        other.route("**/lock/", lambda route: route.abort())
        other.goto(self.page.url)
        update_draft(post, window="", revision=post.draft.revision + 1)

        other.locator("#text").click()
        other.keyboard.type("older")
        expect(other.get_by_role("alert").first).to_contain_text("changed this text")
        link = other.get_by_role("link", name="Open the newer version")
        expect(link).to_be_visible()
        # Both stand over the text, so the link needs the surface of the message.
        surface = "(node) => getComputedStyle(node.parentElement).backgroundColor"
        self.assertNotEqual(link.evaluate(surface), "rgba(0, 0, 0, 0)")

        post.refresh_from_db()
        self.assertIn("newer", json.dumps(post.draft.content))
        # The text of the older tab stays there to be copied.
        expect(other.locator("#text")).to_contain_text("older")

    def test_a_lost_connection_loses_no_text(self):
        post = self.new_post()
        self.page.clock.install()
        lost = []

        def lose_answer(route):
            # The server saves the state, but its answer never arrives.
            route.fetch()
            lost.append(route)
            route.abort()

        self.page.route("**/save/", lose_answer, times=1)
        self.write("one")
        self.page.clock.run_for(1100)
        expect(self.page.get_by_role("alert").first).to_contain_text("Not saved yet")
        self.assertEqual(len(lost), 1)

        self.write(" two")
        self.page.clock.run_for(6000)
        expect(self.page.locator("#save-problem")).to_be_empty()
        self.page.clock.run_for(2000)
        self.assertEqual(self.saved(post), "<p>one two</p>")

    def test_an_expired_session(self):
        post = self.new_post()
        name = settings.SESSION_COOKIE_NAME
        [session] = [each for each in self.context.cookies() if each.get("name") == name]
        self.context.clear_cookies(name=name)
        self.page.clock.install()
        self.write("text")
        self.page.clock.run_for(1100)
        expect(self.page.get_by_role("alert").first).to_contain_text("You are signed out")

        # Signed in again in another tab.
        value = session.get("value", "")
        self.context.add_cookies([{"name": name, "value": value, "url": self.live_server_url}])
        self.page.clock.run_for(6000)
        self.assertEqual(self.saved(post), "<p>text</p>")

    def test_a_refused_state_does_not_block_the_next_one(self):
        post = self.new_post()
        self.page.clock.install()
        # Such as a body beyond DATA_UPLOAD_MAX_MEMORY_SIZE, which Django answers with HTML.
        self.page.route("**/save/", lambda route: route.fulfill(status=400, body="<p>"), times=1)
        self.write("too long")
        self.page.clock.run_for(1100)
        expect(self.page.locator("#save-problem")).to_contain_text("Not saved yet")

        self.page.keyboard.press("ControlOrMeta+a")
        self.page.keyboard.type("short")
        with self.page.expect_request("**/save/") as sent:
            self.page.clock.run_for(6000)
        self.assertIn("short", sent.value.post_data or "")
        self.assertEqual(self.saved(post), "<p>short</p>")

    def test_a_text_repaired_during_the_request_is_saved(self):
        post = self.new_post()
        held = []
        self.page.route("**/save/", held.append, times=1)
        self.write("wrong")
        while not held:
            self.page.wait_for_timeout(20)

        self.write(" right")
        held[0].fulfill(status=400, json={"message": "Refused."})
        expect(self.page.locator("#save-problem")).to_have_text("Refused.")
        expect(self.page.locator("#save-state")).to_have_text("Saved")
        expect(self.page.locator("#save-problem")).to_be_empty()
        post.refresh_from_db()
        self.assertIn("wrong right", json.dumps(post.draft.content))

    def test_the_shortcut_saves_from_a_field_of_a_block(self):
        self.new_post()
        self.text.click()
        self.insert("video")
        self.page.clock.install()
        self.page.keyboard.type("x")
        # The clock stands still, so only the shortcut can send.
        self.page.keyboard.press("ControlOrMeta+s")
        expect(self.page.locator("#save-state")).to_have_text("Saved")

    def test_leaving_during_an_upload_asks_first(self):
        self.new_post()
        self.text.click()
        self.insert("image")
        held = []
        self.page.route("**/images/", held.append)
        self.upload("a.jpg")
        expect(self.page.locator("[data-block][aria-busy=true]")).to_be_visible()
        expect(self.page.locator("#save-state")).to_have_text("Saved")

        prevented = """() => {
            const event = new Event("beforeunload", { cancelable: true });
            return !dispatchEvent(event);
        }"""
        self.assertTrue(self.page.evaluate(prevented))
        while not held:
            self.page.wait_for_timeout(20)
        held[0].continue_()
        expect(self.page.locator("[data-block][aria-busy=true]")).to_have_count(0)
        self.page.keyboard.press("ControlOrMeta+s")
        expect(self.page.locator("#save-state")).to_have_text("Saved")
        self.assertFalse(self.page.evaluate(prevented))

    def test_leaving_at_once_saves_too(self):
        post = self.new_post()
        self.write("quick")
        with self.page.expect_response("**/save/"):
            self.page.keyboard.press("ControlOrMeta+s")
        self.page.goto(self.url("/studio/sites/ada/posts/"))
        post.refresh_from_db()
        self.assertIn("quick", json.dumps(post.draft.content))


class KindTest(EditorCase):
    def start(self, button: str) -> None:
        self.page.goto(self.url("/studio/sites/ada/posts/"))
        self.page.get_by_role("button", name="More kinds of posts").click()
        self.page.get_by_role("button", name=button, exact=True).click()
        expect(self.text).to_have_attribute("contenteditable", "true")

    def test_the_menu_of_kinds_opens_below_its_button(self):
        self.page.set_viewport_size({"width": 360, "height": 640})
        self.page.goto(self.url("/studio/sites/ada/posts/"))
        opener = self.page.get_by_role("button", name="More kinds of posts")
        note = self.page.get_by_role("button", name="New note")
        expect(note).to_be_hidden()

        # Safari gives a clicked button no focus, so the keyboard opens the menu here.
        opener.focus()
        self.page.keyboard.press("Enter")
        expect(note).to_be_visible()
        button, menu = opener.bounding_box(), self.page.locator("#kinds").bounding_box()
        assert button and menu
        self.assertGreaterEqual(menu["y"], button["y"] + button["height"])
        self.assertLess(menu["y"], button["y"] + button["height"] + 20)
        self.assertGreaterEqual(menu["x"], 0)
        self.assertLessEqual(menu["x"] + menu["width"], 360)

        self.page.keyboard.press("Escape")
        expect(note).to_be_hidden()
        expect(opener).to_be_focused()

    def test_a_note_starts_with_its_text(self):
        self.start("New note")
        expect(self.page.locator("[data-title]")).to_be_hidden()
        self.page.keyboard.type("Just a thought")

        self.assertIn("<p>Just a thought</p>", self.saved(Post.objects.get()))
        self.page.goto(self.url("/studio/sites/ada/posts/"))
        expect(self.page.get_by_role("link", name="Just a thought")).to_be_visible()

    def test_a_photo_post_starts_with_a_gallery(self):
        self.start("New photo post")
        # Nothing is written yet, so nothing is saved.
        self.page.wait_for_timeout(1300)
        post = Post.objects.get()
        self.assertEqual(post.draft.revision, 0)

        self.upload("a.jpg", "b.jpg")
        expect(self.finished_tiles).to_have_count(2)
        self.assertEqual(self.saved(post).count("<img"), 2)

        self.page.goto(self.url("/studio/sites/ada/media/"))
        expect(self.page.get_by_text("In use: 1")).to_have_count(2)
        expect(self.page.get_by_role("img", name="a.jpg")).to_be_visible()

    def test_a_block_is_selected_only_while_somebody_is_in_the_text(self):
        self.new_post()
        self.text.click()
        self.insert("divider")
        self.text.locator("hr").click()
        expect(self.text.locator("hr")).to_have_css("outline-style", "solid")
        self.page.get_by_label("Title", exact=True).click()
        expect(self.text.locator("hr")).to_have_css("outline-style", "none")

    def test_an_image_leaves_its_block(self):
        post = self.new_post()
        self.text.click()
        self.insert("image")
        block = self.page.locator("[data-block=image]")
        remove = block.get_by_role("button", name="Remove image")
        expect(remove).to_be_hidden()

        self.upload("a.jpg")
        expect(block).to_have_attribute("aria-busy", "false")
        block.get_by_role("button", name="Wide").click()
        block.get_by_label("Caption").fill("At six")
        block.locator("img").click()
        self.describe_image(block, "Fog")
        self.page.set_viewport_size({"width": 390, "height": 800})
        bar = self.page.get_by_role("toolbar", name="Block").bounding_box()
        assert bar
        self.assertGreaterEqual(bar["x"], 0)
        self.assertLessEqual(bar["x"] + bar["width"], 390)
        self.assertLess(bar["height"], 60)
        fits = "(node) => node.scrollHeight <= node.clientHeight"
        for button in block.get_by_role("toolbar").get_by_role("button").all():
            self.assertTrue(button.evaluate(fits))
        remove.click()

        expect(block.locator("img")).to_be_hidden()
        upload = block.get_by_role("button", name="Upload")
        expect(upload).to_be_focused()
        self.saved(post)
        node = post.draft.content["root"]["children"][0]
        self.assertEqual((node["image"], node["caption"]), (0, ""))
        # The description belongs to the image, which is still among the media.
        self.assertEqual(Image.objects.get().alt, "Fog")
        self.assertEqual(node["size"], "wide")

        # One step back brings everything back.
        self.page.keyboard.press("ControlOrMeta+z")
        expect(block.locator("img")).to_be_visible()
        expect(block.get_by_label("Caption")).to_have_value("At six")
        expect(block.locator("img")).to_have_attribute("alt", "Fog")
        self.assertIn("At six", self.saved(post))

    def test_lines_separate_the_groups_with_buttons_in_a_bar(self):
        self.new_post()
        self.text.click()
        self.insert("image")
        block = self.page.locator("[data-block=image]")
        lines = """(bar) => [...bar.children]
            .filter((group) => group.checkVisibility())
            .map((group) => parseFloat(getComputedStyle(group).borderRightWidth) > 0)"""
        bar = block.get_by_role("toolbar")
        # Without an image, the group of its buttons is away, and so is its line.
        self.assertEqual(bar.evaluate(lines), [True, True, False])

        self.upload("a.jpg")
        expect(block).to_have_attribute("aria-busy", "false")
        block.locator("img").click()
        self.assertEqual(bar.evaluate(lines), [True, True, True, False])
        for button in bar.get_by_role("button").all():
            expect(button.locator("svg")).to_have_count(1)
            expect(button).to_have_text("")

    def test_the_bar_of_an_image_fits_into_one_row_on_a_phone(self):
        if self.browser.browser_type.name == "firefox":
            self.skipTest("Firefox keeps the pointer of a mouse.")
        image = stored_image(self.site, self.user, image_file((900, 600)))
        state = showing({"type": "image", "image": image.pk})
        post = make_entry(Post, site=self.site, author=self.user, draft__content=state)
        page = self.new_page(
            storage_state=self.context.storage_state(),
            viewport={"width": 360, "height": 700},
            has_touch=True,
        )
        page.goto(self.url(f"/studio/sites/ada/posts/{post.pk}/"))
        page.locator("[data-block=image] img").click()

        buttons = page.get_by_role("toolbar", name="Block").get_by_role("button")
        expect(buttons).to_have_count(8)
        tops = {button.evaluate("(node) => node.offsetTop") for button in buttons.all()}
        self.assertEqual(len(tops), 1)

    def test_undo_of_a_deleted_image_says_that_it_is_gone(self):
        post = self.new_post()
        self.text.click()
        self.insert("image")
        self.upload("a.jpg")
        expect(self.page.locator("[data-block][aria-busy=true]")).to_have_count(0)
        self.assertIn("<img", self.saved(post))
        self.page.get_by_role("toolbar", name="Block").get_by_role(
            "button", name="Delete block"
        ).click()
        self.assertNotIn("<img", self.saved(post))

        Image.objects.all().delete()
        self.text.focus()
        self.page.keyboard.press("ControlOrMeta+z")
        expect(self.page.locator("[data-block=image]")).to_have_count(1)
        self.saved(post)
        expect(self.page.locator("[data-block=image]")).to_contain_text(
            "This image no longer exists."
        )


class BlockPositionTest(EditorCase):
    def test_a_click_on_an_image_moves_nothing(self):
        post = self.new_post()
        first, second = (
            stored_image(self.site, self.user, image_file((900, 600), red=red)) for red in (0, 90)
        )
        post.draft.content = showing(
            {"type": "image", "image": first.pk}, {"type": "image", "image": second.pk}
        )
        post.draft.save()
        self.page.goto(self.url(f"/studio/sites/ada/posts/{post.pk}/"))
        shown = self.text.locator("[data-block=image] img")
        expect(shown).to_have_count(2)

        def top(number: int) -> float:
            box = shown.nth(number).bounding_box()
            assert box
            return box["y"]

        # The keyboard reaches the places next to an image, where Lexical adds its own caret.
        self.text.focus()
        self.page.keyboard.press("ControlOrMeta+Home")
        before = top(0), top(1)
        shown.first.click()
        expect(self.text.get_by_role("toolbar").first).to_be_visible()
        self.assertAlmostEqual(top(0), before[0], delta=0.5)
        self.assertAlmostEqual(top(1), before[1], delta=0.5)

    def test_the_caret_before_an_image_shows_where_text_goes(self):
        post = self.new_post()
        image = stored_image(self.site, self.user, image_file((900, 600)))
        post.draft.content = showing({"type": "image", "image": image.pk})
        post.draft.save()
        self.open(post)
        caret = self.text.locator(".block-caret")
        expect(self.text.locator("[data-block=image] img")).to_be_visible()
        expect(caret).to_have_count(0)

        self.text.focus()
        self.page.keyboard.press("ControlOrMeta+Home")
        expect(caret).to_have_css("display", "block")
        self.page.get_by_label("Title", exact=True).focus()
        expect(caret).to_have_css("display", "none")

        self.text.focus()
        self.page.keyboard.type("Above")
        expect(caret).to_have_count(0)
        html = self.saved(post)
        self.assertLess(html.index("Above"), html.index("<img"))

    def test_forced_colors_frame_only_the_selected_image(self):
        post = self.new_post()
        image = stored_image(self.site, self.user, image_file((900, 600)))
        post.draft.content = showing({"type": "image", "image": image.pk})
        post.draft.save()
        self.page.emulate_media(forced_colors="active")
        self.open(post)
        shown = self.text.locator("[data-block=image] .block-frame:has(img)")
        expect(shown).to_have_css("outline-style", "none")

        shown.click()
        expect(shown).to_have_css("outline-style", "solid")


class CodeLanguageTest(EditorCase):
    def setUp(self):
        super().setUp()
        self.button = self.page.get_by_role("button", name="Language")
        self.search = self.page.get_by_role("combobox", name="Language")
        self.options = self.page.get_by_role("listbox", name="Language").get_by_role("option")

    def language(self, post: Post) -> str | None:
        self.saved(post)
        return post.draft.content["root"]["children"][0].get("language")

    def new_code(self, start: str = "``` ") -> Post:
        post = self.new_post()
        self.text.click()
        self.page.keyboard.type(start)
        self.page.keyboard.type("return 1")
        return post

    def test_a_language_is_chosen_by_name(self):
        post = self.new_post()
        self.text.click()
        expect(self.button).to_be_hidden()
        self.page.keyboard.type("``` ")
        self.page.keyboard.type("return 1")
        expect(self.button).to_have_text("Language")

        self.button.click()
        self.search.fill("pyth")
        self.search.press("Enter")
        expect(self.button).to_have_text("Python")
        expect(self.search).to_be_hidden()
        self.assertEqual(self.language(post), "python")
        # The cursor is back in the code.
        self.page.keyboard.type("2")
        self.assertIn("return 12", self.saved(post))

        # Without the cursor in the code, its corner still names the language.
        self.page.get_by_label("Title", exact=True).click()
        expect(self.button).to_be_hidden()
        code = self.text.locator("code")
        expect(code).to_have_attribute("data-label", "Python")

    def colored(self, kind: str) -> list[str]:
        """The words in the color of this kind, as the browser paints them."""

        return self.page.evaluate(
            """(kind) => [...(CSS.highlights.get(`code-${kind}`) ?? [])].map((range) =>
                range.startContainer.data.slice(range.startOffset, range.endOffset))""",
            kind,
        )

    def wait_for_colors(self, kind: str, words: list[str]) -> None:
        for _attempt in range(50):
            if self.colored(kind) == words:
                return
            self.page.wait_for_timeout(100)
        self.assertEqual(self.colored(kind), words)

    def test_code_has_the_colors_of_the_blog(self):
        post = self.new_code("```py ")
        self.wait_for_colors("keyword", ["return"])
        self.wait_for_colors("number", ["1"])

        self.page.keyboard.press("Enter")
        self.page.keyboard.type("if x")
        self.wait_for_colors("keyword", ["return", "if"])
        # The browser paints the words alone. The text holds nothing new.
        self.assertIn(">return 1\nif x</code>", self.saved(post))
        self.assertEqual(self.text.locator("code [class*=code-]").count(), 0)

    def test_colors_follow_the_language(self):
        self.new_code()
        self.page.wait_for_timeout(500)
        self.assertEqual(self.colored("keyword"), [])

        for language, words in (("Python", ["return"]), ("No language", []), ("Go", ["return"])):
            with self.subTest(language):
                self.button.click()
                self.page.get_by_role("option", name=language, exact=True).click()
                self.wait_for_colors("keyword", words)

    def test_colors_move_with_the_text_until_the_server_answers(self):
        self.new_code("```py ")
        self.wait_for_colors("keyword", ["return"])
        self.wait_for_colors("number", ["1"])

        self.page.route("**/highlights/", lambda route: route.abort())
        for _letter in "return 1":
            self.page.keyboard.press("ArrowLeft")
        self.page.keyboard.type("x ")
        self.assertEqual(self.colored("keyword"), ["return"])
        self.assertEqual(self.colored("number"), ["1"])

    def test_deleted_code_leaves_no_colors(self):
        self.new_code("```py ")
        self.wait_for_colors("keyword", ["return"])
        self.page.keyboard.press("ControlOrMeta+a")
        self.page.keyboard.press("ControlOrMeta+a")
        self.page.keyboard.press("Backspace")
        self.wait_for_colors("keyword", [])

    def test_a_chosen_language_is_changed_and_removed(self):
        post = self.new_code("```py ")
        self.button.click()
        # The menu offers every language, although one is chosen, and starts at that one.
        self.assertGreater(self.options.count(), 50)
        expect(self.page.get_by_role("option", selected=True)).to_have_text("Python")
        expect(self.page.get_by_role("option", selected=True)).to_be_in_viewport()

        self.page.get_by_role("option", name="Rust", exact=True).click()
        expect(self.button).to_have_text("Rust")
        self.assertEqual(self.language(post), "rust")

        self.button.click()
        self.page.get_by_role("option", name="No language").click()
        self.assertIsNone(self.language(post))
        # The code makes room for the button.
        code = self.text.locator("code")
        expect(code).to_have_attribute("data-label", "Language")
        self.page.get_by_label("Title", exact=True).click()
        expect(code).to_have_attribute("data-label", "")

    def test_the_menu_for_the_language_works_with_the_keyboard(self):
        post = self.new_code()
        self.button.click()
        selected = self.page.get_by_role("option", selected=True)
        expect(selected).to_have_text("No language")
        self.search.press("ArrowDown")
        expect(selected).to_have_text("Bash")
        self.search.press("ArrowUp")
        self.search.press("ArrowUp")
        expect(selected).to_have_text("Zig")
        self.search.press("Escape")
        expect(self.search).to_be_hidden()
        self.page.keyboard.type("2")
        self.assertIn("return 12", self.saved(post))
        self.assertIsNone(self.language(post))

    def test_a_click_elsewhere_closes_the_menu_without_a_change(self):
        post = self.new_code("```py ")
        self.button.click()
        self.search.fill("rust")
        self.page.get_by_label("Title", exact=True).click()
        expect(self.search).to_be_hidden()
        self.assertEqual(self.language(post), "py")

    def test_the_menu_opens_without_moving_the_page(self):
        self.new_code("```py ")
        self.page.keyboard.press("Enter")
        code = self.text.locator("code")
        # Neither above nor below the button is room for the whole menu.
        self.page.set_viewport_size({"width": 900, "height": 560})
        code.evaluate("(element) => scrollBy(0, element.getBoundingClientRect().top - 250)")
        before = code.bounding_box()
        self.button.click()
        selected = self.page.get_by_role("option", selected=True)
        expect(selected).to_be_in_viewport(ratio=1)
        self.assertEqual(code.bounding_box(), before)
        box = self.page.get_by_role("listbox", name="Language").bounding_box()
        assert box
        self.assertLessEqual(box["y"] + box["height"], 560)

        for key, name in (
            ("End", "Zig"),
            ("ArrowDown", "No language"),
            ("PageDown", "CSS"),
            ("PageUp", "No language"),
            ("PageUp", "No language"),
        ):
            with self.subTest(key):
                self.search.press(key)
                expect(selected).to_have_text(name)
                expect(selected).to_be_in_viewport(ratio=1)
        # A page scrolls smoothly, so a movement would take a moment.
        self.page.wait_for_timeout(200)
        self.assertEqual(code.bounding_box(), before)

    def test_the_menu_fits_into_the_window(self):
        self.new_code()
        self.page.set_viewport_size({"width": 390, "height": 600})
        for _ in range(12):
            self.page.keyboard.press("Enter")
            self.page.keyboard.type("x")
        self.button.scroll_into_view_if_needed()
        self.button.click()
        box = self.page.get_by_role("listbox", name="Language").bounding_box()
        assert box
        self.assertGreaterEqual(box["x"], 0)
        self.assertLessEqual(box["x"] + box["width"], 390)
        self.assertLessEqual(box["y"] + box["height"], 600)

    def test_the_markdown_for_code_sets_the_language(self):
        post = self.new_code("```js ")
        expect(self.button).to_have_text("JavaScript")
        self.assertIn('class="language-js"', self.saved(post))

    def test_the_search_knows_short_names(self):
        post = self.new_code()
        self.button.click()
        self.search.fill("js")
        expect(self.options.first).to_have_text("JavaScript")
        self.search.press("Enter")
        self.assertEqual(self.language(post), "javascript")

    def test_an_unknown_language_is_kept(self):
        post = self.new_code()
        # The second one is a property of every object in JavaScript.
        for typed, stored in (("Klingon", "klingon"), ("constructor", "constructor")):
            with self.subTest(typed):
                self.button.click()
                self.search.fill(typed)
                self.search.press("Enter")
                self.assertEqual(self.language(post), stored)
                expect(self.button).to_have_text(stored)

        self.button.click()
        expect(self.page.get_by_role("option", selected=True)).to_have_text("constructor")
        self.search.fill("two words")
        expect(self.options).to_have_count(0)
        self.search.press("Enter")
        self.search.press("Escape")
        self.assertEqual(self.language(post), "constructor")

    def bar(self, name: str) -> Locator:
        """A button of the bar above the code, which a movement of the mouse brings back."""

        self.page.mouse.move(5, 300)
        self.page.mouse.move(8, 300)
        toolbar = self.text.locator("xpath=..").locator(
            "> [role=toolbar]", has=self.page.get_by_role("button", name="Wide")
        )
        return toolbar.get_by_role("button", name=name)

    def test_code_becomes_wide_and_normal_again(self):
        post = self.new_code("```py ")
        code, wide = self.text.locator("code"), self.bar("Wide")
        normal = code.bounding_box()
        assert normal
        expect(self.bar("Normal")).to_have_attribute("aria-pressed", "true")

        wide.click()
        expect(wide).to_have_attribute("aria-pressed", "true")
        box = code.bounding_box()
        assert box
        self.assertGreater(box["width"], normal["width"] + 100)
        # The button for the language stays in the corner.
        corner = self.button.bounding_box()
        assert corner
        gap = box["x"] + box["width"] - corner["x"] - corner["width"]
        self.assertAlmostEqual(gap, 10, delta=2)
        # The cursor is still in the code.
        self.page.keyboard.type("2")
        html = '<pre class="wide"><code class="language-py">return 12</code></pre>'
        self.assertEqual(self.saved(post), html)

        self.open(post)
        code.click()
        expect(wide).to_have_attribute("aria-pressed", "true")
        self.assertEqual(code.bounding_box(), box)
        self.bar("Normal").click()
        self.assertNotIn("wide", self.saved(post))
        self.page.keyboard.press("ControlOrMeta+z")
        self.assertIn('<pre class="wide">', self.saved(post))

    def test_the_bar_above_the_code_stays_away_from_writing(self):
        self.new_code()
        delete = self.bar("Delete block")
        expect(delete).to_be_visible()
        self.page.keyboard.type("2")
        expect(delete).to_be_hidden()
        self.page.keyboard.press("ArrowLeft")
        expect(delete).to_be_visible()

        self.page.get_by_label("Title", exact=True).click()
        expect(delete).to_be_hidden()

    def test_the_bar_above_the_code_works_with_the_keyboard(self):
        if self.browser.browser_type.name == "webkit":
            self.skipTest("Safari leaves buttons out of the tab order by default.")
        post = self.new_code()
        for _ in range(4):
            self.page.keyboard.press("Tab")
            if self.page.evaluate("document.activeElement.title") == "Wide":
                break
        self.page.keyboard.press("Enter")
        self.assertIn('<pre class="wide">', self.saved(post))

    def test_code_is_moved_and_deleted(self):
        post = self.new_post()
        self.text.click()
        self.page.keyboard.type("Above")
        self.page.keyboard.press("Enter")
        self.page.keyboard.type("``` ")
        self.page.keyboard.type("x")

        self.bar("Move up").click()
        # The cursor moves along.
        self.page.keyboard.type("y")
        self.assertEqual(self.saved(post), "<pre><code>xy</code></pre><p>Above</p>")
        self.bar("Move down").click()
        self.assertEqual(self.saved(post), "<p>Above</p><pre><code>xy</code></pre>")

        self.bar("Delete block").click()
        self.page.keyboard.type("Below")
        self.assertEqual(self.saved(post), "<p>Above</p><p>Below</p>")

    def test_the_button_belongs_to_the_code_with_the_cursor(self):
        post = self.new_post()
        first, second = (
            {"type": "code", "language": language, "children": [], "version": 1}
            | {"direction": None, "format": "", "indent": 0}
            for language in ("css", "go")
        )
        post.draft.content = document(first, second)
        post.draft.save()
        self.open(post)
        for number, name in ((0, "CSS"), (1, "Go")):
            with self.subTest(name):
                code = self.text.locator("code").nth(number)
                code.click()
                expect(self.button).to_have_text(name)
                box, around = self.button.bounding_box(), code.bounding_box()
                assert box and around
                self.assertGreater(box["y"], around["y"])
                self.assertLess(box["y"] + box["height"], around["y"] + around["height"])


class DiagramTest(EditorCase):
    def setUp(self):
        super().setUp()
        self.block = self.page.locator("[data-block=diagram]")
        self.code = self.page.get_by_label("Diagram as Mermaid text")
        self.drawing = self.block.locator("[data-drawing] svg")

    def drawn(self, post: Post) -> str:
        """The HTML of the saved diagram on the page of the blog."""

        self.saved(post)
        return content.render(post.draft.content, {}, on_page=True)

    def test_a_diagram_follows_its_text(self):
        post = self.new_post()
        self.text.click()
        self.insert("diagram")
        expect(self.code).to_be_focused()
        self.page.keyboard.type("flowchart TD\nA[Idea] --> B[Text]")
        expect(self.drawing).to_contain_text("Idea")

        # The last good drawing stays while a line is incomplete.
        self.page.keyboard.type("\nB -->")
        expect(self.block.get_by_role("alert")).not_to_be_empty()
        expect(self.drawing).to_contain_text("Idea")
        self.page.keyboard.type(" C[Post]")
        expect(self.drawing).to_contain_text("Post")
        expect(self.block.get_by_role("alert")).to_have_count(0)

        self.page.get_by_label("Caption (optional)").fill("How it works")
        self.page.get_by_label("Describe the diagram").fill("From idea to post")
        self.block.get_by_role("button", name="Wide").click()
        html = self.drawn(post)
        self.assertIn('<figure class="diagram wide"><div role="img" aria-label="From idea', html)
        self.assertIn(">Post</text>", html)
        self.assertIn("<figcaption>How it works</figcaption>", html)

    def test_the_text_shows_only_while_the_diagram_is_selected(self):
        post = make_entry(Post, site=self.site, author=self.user)
        post.draft.content = showing(
            {"type": "paragraph", "children": [{"type": "text", "text": "Above", "format": 0}]},
            {"type": "diagram", "code": "flowchart TD\nA[Idea]"},
        )
        post.draft.save()
        self.open(post)
        expect(self.drawing).to_contain_text("Idea")
        expect(self.code).to_be_hidden()

        self.drawing.click()
        expect(self.code).to_have_value("flowchart TD\nA[Idea]")
        # Beside the bar of the block, which covers a part of the line.
        self.text.locator("p").first.click(position={"x": 5, "y": 10})
        expect(self.code).to_be_hidden()

    def test_the_markdown_for_a_diagram(self):
        for key in ("Space", "Enter"):
            with self.subTest(key):
                post = self.new_post()
                self.text.click()
                self.page.keyboard.type("```mermaid")
                self.page.keyboard.press(key)
                expect(self.code).to_be_focused()
                self.page.keyboard.type('pie\n"Cats" : 40')
                expect(self.drawing).to_contain_text("Cats")
                # The arrow leaves the text at its end.
                self.page.keyboard.press("ArrowDown")
                self.page.keyboard.type("Below")
                self.assertTrue(self.drawn(post).endswith("</figure><p>Below</p>"))

    def test_a_late_answer_does_not_replace_the_newer_drawing(self):
        waiting = []

        def hold_first(route):
            if waiting:
                route.continue_()
            else:
                waiting.append(route)

        self.page.route("**/diagrams/", hold_first)
        self.new_post()
        self.text.click()
        self.insert("diagram")
        self.code.fill("flowchart TD\nA[Old]")
        self.page.wait_for_timeout(600)
        self.code.fill("flowchart TD\nA[New]")
        expect(self.drawing).to_contain_text("New")
        with self.page.expect_response("**/diagrams/"):
            waiting[0].continue_()
        self.page.wait_for_timeout(100)
        expect(self.drawing).to_contain_text("New")

    def test_a_lost_connection_is_explained(self):
        self.page.route("**/diagrams/", lambda route: route.abort())
        self.new_post()
        self.text.click()
        self.insert("diagram")
        self.code.fill("flowchart TD\nA[Idea]")
        expect(self.block.get_by_role("alert")).to_contain_text("The server does not answer.")

        # The next attempt needs no change of the text.
        self.page.unroute("**/diagrams/")
        expect(self.drawing).to_contain_text("Idea", timeout=15_000)

    def test_a_mistake_stays_visible_beside_the_older_drawing(self):
        self.new_post()
        self.text.click()
        self.insert("diagram")
        self.code.fill("flowchart TD\nA[Idea]")
        expect(self.drawing).to_contain_text("Idea")
        self.code.fill("flowchart TD\nA[Idea")
        self.text.locator("p").last.click()
        self.page.keyboard.type("Below")
        expect(self.block.get_by_role("alert")).to_have_text("Line 2 is incomplete or wrong.")
        expect(self.drawing).to_contain_text("Idea")

        self.code.fill("flowchart TD\nA[Idea]")
        self.text.locator("p").last.click()
        expect(self.code).to_be_hidden()

    def test_the_markdown_keeps_the_rest_of_the_line(self):
        post = make_entry(Post, site=self.site, author=self.user)
        words = [
            {"type": "text", "text": text, "format": bold} for text, bold in (("a", 0), ("Bold", 1))
        ]
        post.draft.content = showing({"type": "paragraph", "children": words})
        post.draft.save()
        self.open(post)
        self.text.locator("p").click(position={"x": 1, "y": 10})
        self.page.keyboard.type("```mermaid ")
        expect(self.code).to_be_focused()
        self.page.keyboard.type("pie")
        self.assertTrue(self.drawn(post).endswith("</figure><p>a<strong>Bold</strong></p>"))

    def test_the_drawing_obeys_the_security_policy(self):
        self.page.add_init_script(
            "window.refused = [];"
            "addEventListener('securitypolicyviolation', (event) =>"
            " refused.push(event.violatedDirective));"
        )
        self.new_post()
        self.text.click()
        self.insert("diagram")
        self.code.fill("flowchart TD\nA[Idea]\nstyle A fill:#abcdef")
        expect(self.drawing.locator("rect")).to_have_css("fill", "rgb(171, 205, 239)")
        self.assertEqual(self.page.evaluate("refused"), [])
