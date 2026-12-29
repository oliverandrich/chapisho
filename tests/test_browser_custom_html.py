# SPDX-License-Identifier: AGPL-3.0-or-later
"""The block for HTML and CSS: written in the editor, read on the blog."""

from unittest.mock import ANY
from urllib.parse import urlsplit

from django.conf import settings
from django.utils import timezone
from playwright.sync_api import FrameLocator, Page, expect

from chapisho.models import Domain, Membership, Post
from tests.test_browser_editor import EditorCase
from tests.test_media import showing
from tests.utils import image_file, stored_image

HTML = '<div class="cards"><p>Strategy</p></div>'
CSS = ".cards { padding: 20px; color: rgb(1, 2, 3) }\np { color: rgb(4, 5, 6) }"


class CustomHtmlTest(EditorCase):
    def setUp(self):
        super().setUp()
        self.become("editor")

    def become(self, role: str) -> None:
        Membership.objects.filter(user=self.user, site=self.site).update(role=role)

    @property
    def preview(self) -> FrameLocator:
        return self.text.frame_locator("[data-block=html] iframe")

    def block(self, post: Post) -> dict:
        self.saved(post)
        return next(n for n in post.content["root"]["children"] if n["type"] == "html")

    def holding(self, html: str = HTML, css: str = CSS, **fields) -> Post:
        post = self.new_post()
        text = {"type": "paragraph", "children": [{"type": "text", "text": "Below"}]}
        block = {"type": "html", "html": html, "css": css, "images": [], "size": "regular"}
        post.content = showing(block | fields, text)
        return post

    def assert_styled(self, place: FrameLocator | Page) -> None:
        # The first rule is about the class, the second one shows that all of them are read.
        expect(place.locator(".cards")).to_have_css("padding-top", "20px")
        expect(place.get_by_text("Strategy")).to_have_css("color", "rgb(4, 5, 6)")

    def test_a_block_is_written_with_a_preview(self):
        post = self.new_post()
        self.text.click()
        self.insert("html")
        html = self.text.get_by_label("HTML", exact=True)
        expect(html).to_be_focused()
        self.page.keyboard.type(HTML)
        self.text.get_by_role("tab", name="CSS").click()
        expect(self.text.get_by_label("CSS", exact=True)).to_be_focused()
        expect(html).to_be_hidden()
        self.page.keyboard.insert_text(CSS)
        self.assert_styled(self.preview)
        # The frame is as high as what it shows.
        frame = self.text.locator("[data-block=html] iframe")
        expect(frame).to_have_js_property("scrollTop", 0)
        box, inside = frame.bounding_box(), self.preview.locator("#code").bounding_box()
        assert box and inside
        self.assertAlmostEqual(box["height"], inside["height"], delta=1)
        self.assertGreater(box["height"], 40)

        self.text.get_by_role("button", name="Wide").click()
        block = self.block(post)
        self.assertEqual((block["html"], block["css"], block["size"]), (HTML, CSS, "wide"))

        # Outside of the block, the code gives way to the result.
        self.page.get_by_label("Title", exact=True).click()
        expect(self.text.get_by_label("CSS", exact=True)).to_be_hidden()
        self.assert_styled(self.preview)

    def test_an_empty_block_is_its_field_alone(self):
        self.new_post()
        self.text.click()
        self.insert("html")
        source = self.text.locator("[data-block=html] :has(> [role=tablist])")
        block = self.text.locator("[data-block=html] .block-frame")
        inner, outer = source.bounding_box(), block.bounding_box()
        assert inner and outer
        self.assertAlmostEqual(inner["height"], outer["height"], delta=2)
        self.assertGreater(inner["height"], 280)

        heading = self.text.get_by_text("Preview", exact=True)
        expect(heading).to_be_hidden()
        self.page.keyboard.insert_text(HTML)
        expect(self.preview.get_by_text("Strategy")).to_be_visible()
        expect(heading).to_be_visible()

        # Without the code above it, the result needs no heading.
        self.page.get_by_label("Title", exact=True).click()
        expect(heading).to_be_hidden()
        expect(self.preview.get_by_text("Strategy")).to_be_visible()

    def test_pasted_code_is_sorted_into_its_tabs(self):
        post = self.new_post()
        self.text.click()
        self.insert("html")
        # Playwright has no paste of its own that works everywhere.
        self.text.get_by_label("HTML", exact=True).evaluate(
            """(field, text) => {
                field.value = text;
                field.dispatchEvent(new InputEvent("input", { inputType: "insertFromPaste" }));
            }""",
            f"<!-- a -->\n<style>\n{CSS}\n</style>\n\n{HTML}\n<script>\na()\n</script>"
            '<script type="application/ld+json">{}</script>',
        )
        self.assert_styled(self.preview)
        block = self.block(post)
        self.assertEqual((block["html"], block["css"]), (ANY, CSS))
        self.assertIn(HTML, block["html"])
        self.assertIn("ld+json", block["html"])
        self.assertNotIn("a()", block["html"])
        self.assertEqual(block["js"], "a()")

    def test_a_script_runs_in_the_preview_after_a_click(self):
        post = self.new_post()
        self.text.click()
        self.insert("html")
        self.page.keyboard.insert_text("<p>before</p>")
        run = self.text.get_by_role("button", name="Run JavaScript")
        expect(self.preview.get_by_text("before")).to_be_visible()
        expect(run).to_be_hidden()

        self.text.get_by_role("tab", name="JavaScript").click()
        script = 'document.querySelector("p").textContent = "after"'
        self.page.keyboard.insert_text(script)
        self.assertEqual(self.block(post)["js"], script)
        # An endless loop would block the editor of some browsers at each start.
        expect(self.preview.get_by_text("before")).to_be_visible()
        run.click()
        expect(self.preview.get_by_text("after")).to_be_visible()

        # A change stops what ran, and an error is told.
        field = self.text.get_by_label("JavaScript", exact=True)
        field.fill('throw new Error("no fog")')
        expect(self.preview.get_by_text("before")).to_be_visible()
        run.click()
        alert = self.text.locator("[data-block=html] [role=alert]")
        expect(alert).to_contain_text("no fog")
        field.fill("let = = 1")
        expect(alert).to_be_hidden()
        run.click()
        expect(alert).to_contain_text("SyntaxError")
        # They are the point of this test.
        self.page_errors.clear()

    def test_the_editor_names_what_the_blog_leaves_out(self):
        self.new_post()
        self.text.click()
        self.insert("html")
        self.page.keyboard.insert_text('<iframe src="/a"></iframe><p>a</p>')
        expect(self.text.get_by_role("alert")).to_contain_text("iframe")
        self.page.keyboard.press("ControlOrMeta+a")
        self.page.keyboard.insert_text("<p>a</p>")
        expect(self.preview.get_by_text("a", exact=True)).to_be_visible()
        expect(self.text.locator("[data-block=html] [role=alert]")).to_be_hidden()

    def test_an_image_of_the_media_page(self):
        self.become("admin")
        image = stored_image(self.site, self.user, image_file((600, 400)))
        post = self.new_post()
        self.text.click()
        self.insert("html")
        self.page.keyboard.insert_text("<p></p>")
        # Between the two tags.
        html = self.text.get_by_label("HTML", exact=True)
        html.evaluate("(field) => field.setSelectionRange(3, 3)")
        self.text.get_by_role("button", name="Insert image").click()
        self.page.locator("#picker [data-image]").click()
        shown = self.preview.locator("p > img")
        expect(shown).to_have_js_property("naturalWidth", 600)
        block = self.block(post)
        self.assertIn(f'src="{image.file.url}"', block["html"])
        self.assertEqual([each["image"] for each in block["images"]], [image.pk])

        # Cut, and put back.
        code = html.input_value()
        html.fill("<p>a</p>")
        self.assertEqual(self.block(post)["images"], [])
        html.fill(code)
        self.assertEqual([each["image"] for each in self.block(post)["images"]], [image.pk])

        # Nobody needs the image after its element is gone.
        html.fill("<p>a</p>")
        self.assertEqual(self.block(post)["images"], [])

    def test_the_code_reaches_nothing_in_the_studio(self):
        post = self.holding(
            '<p onclick="parent.document.title = 1" hx-get="/" hx-trigger="load">a</p>'
        )
        post.save()
        asked = []
        self.page.on("request", lambda request: asked.append(urlsplit(request.url).path))
        self.open(post)
        expect(self.preview.get_by_text("a", exact=True)).to_be_visible()
        self.assertEqual(self.preview.locator("p").evaluate("() => self.origin"), "null")
        self.assertNotIn("/", asked)

        # Outside of the frame, the code is in its field alone.
        self.assertEqual(self.page.locator("[hx-get='/']").count(), 0)

    def test_an_author_sees_the_block_of_an_editor(self):
        post = self.holding()
        post.author = self.user
        post.save()
        self.become("author")
        self.open(post)
        self.assert_styled(self.preview)
        self.text.locator("[data-block=html]").click()
        expect(self.text.get_by_label("HTML", exact=True)).not_to_be_editable()
        expect(self.text.get_by_role("button", name="Insert image")).to_have_count(0)
        self.text.get_by_text("Below").click()
        self.page.keyboard.press("ControlOrMeta+ArrowRight")
        self.page.keyboard.type(" it")
        self.assertIn("Below it", self.saved(post))

        self.page.keyboard.press("Enter")
        self.page.keyboard.type("/html")
        expect(self.page.get_by_role("option", name="HTML")).to_have_count(0)

    def test_readers_see_the_block_and_its_css_stays_inside(self):
        Domain.objects.create(site=self.site, host="ada.localhost", is_primary=True)
        for theme in ("default", "plain"):
            with (
                self.subTest(theme),
                self.settings(SECURE_CSP=settings.CONTENT_SECURITY_POLICY),
            ):
                self.site.theme = theme
                self.site.save()
                script = 'document.querySelector("i").textContent = "ran"'
                html = f'{HTML}<b style="color: rgb(7, 8, 9)">c</b><i></i>'
                post = self.holding(html, size="wide", js=script)
                post.slug = f"a-{theme}"
                post.publish(timezone.now())
                port = urlsplit(self.live_server_url).port
                self.page.goto(f"http://ada.localhost:{port}/{post.address}/")
                self.assert_styled(self.page)
                expect(self.page.locator("b")).to_have_css("color", "rgb(7, 8, 9)")
                expect(self.page.locator("i")).to_have_text("ran")
                expect(self.page.get_by_text("Below")).not_to_have_css("color", "rgb(4, 5, 6)")
