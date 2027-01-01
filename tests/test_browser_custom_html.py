# SPDX-License-Identifier: AGPL-3.0-or-later
"""The block for HTML: written in the editor, read on the blog."""

from collections.abc import Callable
from math import ceil
from urllib.parse import urlsplit

from django.conf import settings
from django.utils import timezone
from playwright.sync_api import FrameLocator, Locator, Page, expect

from chapisho.models import Domain, Membership, Post
from tests.test_browser_editor import EditorCase
from tests.test_media import showing
from tests.utils import SHIPPED_THEMES, image_file, stored_image

HTML = '<div class="cards"><p>Strategy</p></div>'
CSS = ".cards { padding: 20px; color: rgb(1, 2, 3) }\np { color: rgb(4, 5, 6) }"
CODE = f"{HTML}\n<style>\n{CSS}\n</style>"
FAMILIES = {
    "default": "Mulish, system-ui, sans-serif",
    "microblog": "ui-sans-serif, system-ui, sans-serif",
    "photos": "ui-sans-serif, system-ui, sans-serif",
    "plain": "Georgia, serif",
}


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
        return next(n for n in post.draft.content["root"]["children"] if n["type"] == "html")

    def holding(self, html: str = CODE, **fields) -> Post:
        post = self.new_post()
        text = {"type": "paragraph", "children": [{"type": "text", "text": "Below"}]}
        block = {"type": "html", "html": html, "images": [], "size": "regular"}
        post.draft.content = showing(block | fields, text)
        post.draft.save()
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
        self.page.keyboard.insert_text(CODE.removeprefix(HTML))
        self.assert_styled(self.preview)
        # The frame is as high as what it shows.
        frame = self.text.locator("[data-block=html] iframe")
        expect(frame).to_have_js_property("scrollTop", 0)
        box, inside = frame.bounding_box(), self.preview.locator(".custom-html").bounding_box()
        assert box and inside
        self.assertAlmostEqual(box["height"], inside["height"], delta=1)
        self.assertGreater(box["height"], 40)

        self.text.get_by_role("button", name="Wide").click()
        block = self.block(post)
        self.assertEqual((block["html"], block["size"]), (CODE, "wide"))

        # Outside of the block, the code gives way to the result.
        self.page.get_by_label("Title", exact=True).click()
        expect(html).to_be_hidden()
        self.assert_styled(self.preview)

    def test_an_empty_block_is_its_field_alone(self):
        self.new_post()
        self.text.click()
        self.insert("html")
        source = self.text.get_by_label("HTML", exact=True)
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

    def test_a_script_runs_in_the_preview_after_a_click(self):
        post = self.new_post()
        self.text.click()
        self.insert("html")
        self.page.keyboard.insert_text("<p>before</p>")
        run = self.text.get_by_role("button", name="Run JavaScript")
        expect(self.preview.get_by_text("before")).to_be_visible()
        expect(run).to_be_hidden()

        # The second one is a module, and both run in their order.
        code = (
            # The names of the page around it are free.
            "<p>before</p><script type='application/javascript'>"
            "const word = 'aft', show = 1, place = 2, tell = 3</script>"
            "<script type='module'>document.querySelector('p').textContent = word + 'er'</script>"
        )
        field = self.text.get_by_label("HTML", exact=True)
        field.fill(code)
        self.assertEqual(self.block(post)["html"], code)
        # An endless loop would block the editor of some browsers at each start.
        expect(self.preview.get_by_text("before")).to_be_visible()
        run.click()
        expect(self.preview.get_by_text("after")).to_be_visible()

        # A change stops what ran, and an error is told.
        field.fill('<p>before</p><script>throw new Error("no fog")</script>')
        expect(self.preview.get_by_text("before")).to_be_visible()
        run.click()
        alert = self.text.locator("[data-block=html] [role=alert]")
        expect(alert).to_contain_text("no fog")
        field.fill("<p>before</p><script>let = = 1</script>")
        expect(alert).to_be_hidden()
        run.click()
        expect(alert).to_contain_text("SyntaxError")
        # The frames that measure the block run the script too.
        expect(self.page.locator("body > iframe")).to_have_count(0, timeout=10_000)
        # The errors are the point of this test.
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
        for theme in SHIPPED_THEMES:
            with (
                self.subTest(theme),
                self.settings(SECURE_CSP=settings.CONTENT_SECURITY_POLICY),
            ):
                self.site.theme = theme
                self.site.save()
                script = 'document.querySelector("i").textContent = "ran"'
                html = f'{CODE}<b style="color: rgb(7, 8, 9)">c</b><i></i><script>{script}</script>'
                post = self.holding(html, size="wide")
                post.draft.slug = f"a-{theme}"
                post.publish(timezone.now())
                port = urlsplit(self.live_server_url).port
                self.page.goto(f"http://ada.localhost:{port}/{post.address}/")
                frame = self.page.frame_locator(".custom-html iframe")
                self.assert_styled(frame)
                expect(frame.locator("b")).to_have_css("color", "rgb(7, 8, 9)")
                expect(frame.locator("i")).to_have_text("ran")
                below = self.page.get_by_text("Below")
                expect(below).not_to_have_css("color", "rgb(4, 5, 6)")

                # The words look like those of the page, and the frame is no box in it.
                font = below.evaluate("(place) => getComputedStyle(place).font")
                expect(frame.locator("b")).to_have_css("font-family", FAMILIES[theme])
                self.assertIn(FAMILIES[theme].split(",")[0], font)
                expect(frame.locator("body")).to_have_css("background-color", "rgba(0, 0, 0, 0)")
                self.assert_fits(self.page.locator(".custom-html iframe"), frame)

    def test_elements_keep_the_look_that_a_browser_gives_them(self):
        Domain.objects.create(site=self.site, host="ada.localhost", is_primary=True)
        html = "<p>One</p><h2>Two</h2><ul><li>Three</li></ul><button>Four</button>"
        html += '<svg><text font-size="30" opacity="0.3" y="30">Five</text></svg>'
        for theme in FAMILIES:
            with self.subTest(theme):
                self.site.theme = theme
                self.site.save()
                post = self.holding(html)
                post.draft.slug = f"b-{theme}"
                post.publish(timezone.now())
                port = urlsplit(self.live_server_url).port
                self.page.goto(f"http://ada.localhost:{port}/{post.address}/")
                block = self.page.locator(".custom-html")
                expect(block.locator("h2")).not_to_have_css("margin-top", "0px")
                expect(block.locator("ul")).to_have_css("list-style-type", "disc")
                expect(block.locator("ul")).not_to_have_css("margin-top", "0px")
                expect(block.get_by_role("button")).to_have_css("border-top-width", "2px")
                # The attributes of a drawing count too.
                expect(block.locator("text")).to_have_css("font-size", "30px")
                expect(block.locator("text")).to_have_css("opacity", "0.3")

    def assert_fits(self, element: Locator, frame: FrameLocator) -> None:
        """The frame is as high as what it shows."""

        inside = frame.locator("body").evaluate("(body) => body.getBoundingClientRect().height")
        self.assertGreater(inside, 20)
        expect(element).to_have_css("height", f"{ceil(inside)}px")
        # Also with the margins at its edges, so nothing scrolls inside.
        hidden = frame.locator("html").evaluate("(html) => html.scrollHeight - innerHeight")
        self.assertEqual(hidden, 0)

    def read(self, post: Post, host: str = "ada.localhost") -> None:
        post.draft.slug = "a"
        post.publish(timezone.now())
        port = urlsplit(self.live_server_url).port
        self.page.goto(f"http://{host}:{port}/{post.address}/")

    def test_a_script_reaches_nothing_outside_of_its_block(self):
        # The blog shares the host of the studio, where the reader is signed in.
        Domain.objects.create(site=self.site, host="ada.localhost", is_primary=True)
        script = """
            const place = document.querySelector("output");
            const attempts = {
                cookie: () => document.cookie || Promise.reject(),
                parent: () => parent.document.body.innerHTML,
                storage: () => localStorage.length,
                studio: () => fetch("/studio/", { credentials: "include", referrer: "/studio/" }),
                top: () => { top.location = "/studio/"; },
            };
            (async () => {
                for (const [name, attempt] of Object.entries(attempts)) {
                    const done = await Promise.resolve().then(attempt).then(() => 1, () => 0);
                    place.textContent += done ? `${name} worked ` : "";
                }
                place.textContent += "done";
                parent.postMessage(place.textContent, "*");
            })();
        """
        post = self.holding(f"<output></output><script>{script}</script>")
        # In Firefox, Playwright reads a frame as if somebody had clicked there. A click may lead
        # away, so the page tells the result. It is an attribute, since wait_for_function() polls
        # with eval(), which the policy blocks.
        self.page.add_init_script("""
            addEventListener("message", ({ data }) => {
                if (typeof data === "string" && data.endsWith("done"))
                    document.documentElement.dataset.told = data;
            });
        """)
        with self.settings(SITE_URL=self.live_server_url.replace("localhost", "ada.localhost")):
            self.read(post)
            address = self.page.url
            expect(self.page.locator("html")).to_have_attribute("data-told", "done")
        self.assertEqual(self.page.url, address)
        # WebKit counts the refused request to the studio as one.
        self.csp_violations.clear()

    def test_the_frame_follows_its_content_and_its_links_lead_away(self):
        Domain.objects.create(site=self.site, host="ada.localhost", is_primary=True)
        script = """
            document.querySelector("button").onclick = () => document.querySelector("p").remove();
        """
        post = self.holding(
            '<p style="height: 700px">a</p><button type="button">b</button>'
            '<p style="margin: 30px 0"><a href="/archive/">c</a></p>'
            f"<script>{script}</script>",
            height=400,
        )
        self.read(post)
        element = self.page.locator(".custom-html iframe")
        frame = self.page.frame_locator(".custom-html iframe")
        self.assert_fits(element, frame)
        frame.get_by_role("button").click()
        expect(frame.locator("p")).to_have_count(1)
        self.assert_fits(element, frame)
        frame.get_by_role("link").click()
        self.page.wait_for_url("**/archive/")

    def test_a_link_to_a_part_of_the_block_scrolls_there(self):
        Domain.objects.create(site=self.site, host="ada.localhost", is_primary=True)
        code = (
            '<a href="#größe">b</a><p style="height: 3000px">a</p><h3 id="größe">c</h3>'
            '<p style="height: 1500px">d</p><script>1</script>'
        )
        self.read(self.holding(code))
        address = self.page.url
        frame = self.page.frame_locator(".custom-html iframe")
        self.assert_fits(self.page.locator(".custom-html iframe"), frame)
        frame.get_by_role("link").click()
        expect(frame.locator("h3")).to_be_in_viewport()
        self.assertEqual(self.page.url, address)

    def test_a_click_before_the_answer_of_the_server_keeps_the_height(self):
        post = self.holding("<p>before</p><script>1</script>", height=333, narrowHeight=444)
        post.save()
        waiting = []
        self.page.route("**/code/", waiting.append)
        self.open(post)
        self.text.locator("[data-block=html]").click()
        self.text.get_by_role("button", name="Run JavaScript").click()
        # Longer than a measurement and the save after it take.
        self.page.wait_for_timeout(6000)
        post.refresh_from_db()
        self.assertEqual(self.block_of(post)["height"], 333)

        # With the answer, the script runs and is measured.
        for route in waiting:
            route.continue_()
        self.page.unroute("**/code/")
        self.until(post, lambda block: 0 < block["height"] < 100)

    def block_of(self, post: Post) -> dict:
        return next(n for n in post.draft.content["root"]["children"] if n["type"] == "html")

    def test_the_editor_stores_the_height_for_the_page(self):
        post = self.new_post()
        self.text.click()
        self.insert("html")
        code = (
            "<p>a</p><style>p { height: 200px; margin: 0 }</style>"
            "<script>const height = innerWidth > 500 ? 300 : 600;"
            'document.querySelector("p").style.height = `${height}px`</script>'
        )
        field = self.text.get_by_label("HTML", exact=True)
        field.fill(code)
        # Before the click, no script runs.
        self.until(post, lambda block: (block["height"], block["narrowHeight"]) == (200, 200))
        self.text.get_by_role("button", name="Run JavaScript").click()
        self.until(post, lambda block: (block["height"], block["narrowHeight"]) == (300, 600))

        # Without a script, the block stands in the page.
        field.fill("<p>a</p>")
        self.until(post, lambda block: (block["height"], block["narrowHeight"]) == (0, 0))

    def until(self, post: Post, is_reached: Callable[[dict], bool]) -> None:
        for _attempt in range(40):
            post.refresh_from_db()
            nodes = post.draft.content.get("root", {}).get("children", [])
            blocks = [node for node in nodes if node["type"] == "html"]
            if blocks and is_reached(blocks[0]):
                return
            self.page.wait_for_timeout(250)
        self.fail(f"The block stays as it is: {blocks}")

    def test_a_look_at_a_block_changes_nothing(self):
        post = self.holding("<p>before</p><script>a = 1</script>")
        post.save()
        revision = post.draft.revision
        self.open(post)
        expect(self.preview.get_by_text("before")).to_be_visible()
        self.page.wait_for_timeout(4000)
        post.refresh_from_db()
        self.assertEqual(post.draft.revision, revision)
