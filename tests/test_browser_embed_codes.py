# SPDX-License-Identifier: AGPL-3.0-or-later
"""The code that a site offers for embedding, pasted into the block for links, in Chromium."""

from playwright.sync_api import expect

from chapisho.embeds import Found
from tests.test_browser_editor import EditorCase

SPOTIFY = (
    '<iframe data-testid="embed-iframe" style="border-radius:12px" '
    'src="https://open.spotify.com/embed/track/1?utm_source=generator" width="100%" height="352" '
    'frameBorder="0" allowfullscreen="" allow="autoplay" loading="lazy" title="Fog"></iframe>'
)
SCRIPT = '<script async src="//sea.example/embed.js"></script>'


def frame(url: str, height: int = 0, title: str = "") -> dict:
    return {"url": url, "platform": "frame", "height": height, "title": title}


class EmbedCodeTest(EditorCase):
    def setUp(self):
        super().setUp()
        self.asked: list[str] = []
        self.extra = 0

    def frame(self, url: str) -> str:
        if "spotify" in url:
            return super().frame(url)
        # Firefox gives a frame its width only shortly before it draws.
        return """<body style="margin: 0">
        <button style="width: 9rem; height: 5rem" onclick="textContent = 'Playing'">Play</button>
        <script>
            requestAnimationFrame(() => {
                const height = 1000 + innerWidth + EXTRA;
                parent.postMessage({ sentinel: "amp", type: "embed-size", height }, "*");
            });
        </script>""".replace("EXTRA", str(self.extra))

    def embed(self, url: str) -> Found:
        self.asked.append(url)
        return super().embed(url)

    def wait_for_heights(self) -> None:
        # One frame in the width of the block, and one in that of a phone.
        measured = self.page.locator("body > iframe")
        expect(measured).to_have_count(2)
        expect(measured).to_have_count(0)

    def test_what_a_code_leads_to(self):
        self.new_post()
        player = "https://a.example/player"
        video = "https://www.youtube.com/embed/dQw4w9WgXcQ"
        cases = {
            SPOTIFY: frame(
                "https://open.spotify.com/embed/track/1?utm_source=generator", 352, "Fog"
            ),
            # Heights that are no pixels, and one in the style.
            f'<iframe src="{player}" height="100%"></iframe>': frame(player),
            f'<iframe src="{player}" style="height: 410px"></iframe>': frame(player, 410),
            '<div><p>Sea</p><iframe src="//a.example/player"></iframe></div>': frame(player),
            "<iframe src='https://www.youtube.com/embed/videoseries?list=PL1'></iframe>": frame(
                "https://www.youtube.com/embed/videoseries?list=PL1"
            ),
            # Known sites get the same block as their link.
            f'<iframe width="560" height="315" src="{video}?si=x"></iframe>': {
                "url": f"{video}?si=x"
            },
            '<iframe src="https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ"></iframe>': {
                "url": video
            },
            '<iframe src="https://player.vimeo.com/video/123?h=abc"></iframe>': {
                "url": "https://vimeo.com/123?h=abc"
            },
            '<iframe src="https://tube.example/videos/embed/kkG"></iframe>': {
                "url": "https://tube.example/videos/watch/kkG"
            },
            '<iframe src="https://sea.example/@ada/12/embed"></iframe>': {
                "url": "https://sea.example/@ada/12"
            },
            f'<blockquote class="mastodon-embed" data-embed-url="https://sea.example/@ada/12/embed">'
            f'<a href="https://sea.example/">Post</a></blockquote>{SCRIPT}': {
                "url": "https://sea.example/@ada/12"
            },
            '<blockquote class="twitter-tweet"><p><a href="https://t.co/1">Sea</a></p>&mdash; '
            f'<a href="https://twitter.com/ada/status/12?ref_src=x">May</a></blockquote>{SCRIPT}': {
                "url": "https://twitter.com/ada/status/12?ref_src=x"
            },
            '<blockquote class="tiktok-embed" cite="https://www.tiktok.com/@ada/video/12">'
            f'<a href="https://www.tiktok.com/music/x">x</a></blockquote>{SCRIPT}': {
                "url": "https://www.tiktok.com/@ada/video/12"
            },
            '<blockquote class="instagram-media" data-instgrm-permalink='
            '"https://www.instagram.com/p/a-B_1/?utm_source=ig_embed"><a href="https://x.example">x'
            f"</a></blockquote>{SCRIPT}": {
                "url": "https://www.instagram.com/p/a-B_1/?utm_source=ig_embed"
            },
            # The post stands first there, before its author and the group.
            '<blockquote class="reddit-embed-bq"><a href="https://www.reddit.com/r/sea/comments/1/x/">'
            'Fog</a> by <a href="https://www.reddit.com/user/ada/">ada</a></blockquote>': {
                "url": "https://www.reddit.com/r/sea/comments/1/x/"
            },
            # The blog admits no other form of these.
            '<iframe src="https://b\u00fccher.example/x?t=My map"></iframe>': frame(
                "https://xn--bcher-kva.example/x?t=My%20map"
            ),
            "sea.example/boats": {"url": "https://sea.example/boats"},
            # Nothing that a page could show.
            SCRIPT: None,
            '<iframe src="http://a.example/player"></iframe>': None,
            '<iframe src="javascript:alert(1)"></iframe>': None,
            '<iframe srcdoc="<p>Sea</p>"></iframe>': None,
            "<p>Sea</p>": None,
        }
        read = """async (text) =>
            (await import("/static/js/editor/embed_code.mjs")).readEmbed(text)"""
        for text, expected in cases.items():
            with self.subTest(text):
                self.assertEqual(self.page.evaluate(read, text), expected)

    def test_a_code_becomes_a_frame_with_a_title(self):
        post = self.new_post()
        self.text.click()
        self.insert("spotify")
        field = self.page.get_by_label("Link to embed")
        field.fill(SCRIPT)
        field.press("Enter")
        block = self.page.locator("[data-block=embed]")
        expect(block.get_by_role("alert")).to_contain_text("This code holds no address")

        field.fill(SPOTIFY.replace(" allow=", "\n allow="))
        field.press("Enter")
        self.page.keyboard.type("Below")
        title = block.get_by_label("Title of the content")
        expect(title).to_have_value("Fog")
        expect(block).to_contain_text("open.spotify.com")
        title.fill("Fog at sea")
        html = self.saved(post)
        self.assertIn('data-host="open.spotify.com" data-height="352"', html)
        self.assertIn("open.spotify.com: Fog at sea", html)
        self.assertIn("<p>Below</p>", html)
        self.assertNotIn("iframe", str(post.draft.content))

    def test_the_server_asks_nobody_about_a_code(self):
        post = self.new_post()
        self.text.click()
        self.insert("embed")
        field = self.page.get_by_label("Link to embed")
        field.fill(SPOTIFY)
        field.press("Enter")
        # The answer to a request would replace the block later.
        self.page.wait_for_load_state("networkidle")
        self.assertEqual(self.asked, [])
        self.assertEqual(self.saved(post).count('data-provider="frame"'), 1)

    def test_the_editor_measures_a_frame(self):
        post = self.new_post()
        self.text.click()
        for text in (
            # Its height depends on the width, and the code names only one.
            '<iframe src="https://chart.example/1" height="300"></iframe>',
            "https://www.instagram.com/p/a-B_1/",
            # It reports nothing, so the height of the code stays.
            SPOTIFY,
        ):
            self.insert("embed")
            field = self.page.get_by_label("Link to embed").last
            field.fill(text)
            field.press("Enter")
            self.wait_for_heights()

        html = self.saved(post)
        self.assertEqual(html.count('data-height="1720" data-narrow-height="1342"'), 2)
        self.assertIn('data-height="352" data-title="Fog"', html)

    def test_the_block_shows_the_frame(self):
        post = self.new_post()
        self.text.click()
        self.insert("embed")
        field = self.page.get_by_label("Link to embed")
        field.fill('<iframe src="https://chart.example/button" height="300"></iframe>')
        field.press("Enter")
        self.page.keyboard.type("Below")
        block = self.page.locator("[data-block=embed]")
        shown = block.locator("iframe")
        # The frame reports its height in the width of the block.
        expect(shown).to_have_js_property("clientHeight", 1720)
        block.get_by_label("Title of the content").fill("Boats")
        expect(shown).to_have_attribute("title", "Boats")
        self.text.get_by_text("Below").click()

        # The first click selects the block, and only the next one reaches the frame.
        inside = shown.content_frame.get_by_role("button")
        block.click(position={"x": 20, "y": 20})
        expect(block).to_contain_class("selected")
        expect(inside).to_have_text("Play")
        block.click(position={"x": 20, "y": 20})
        expect(inside).to_have_text("Playing")

        # Other changes of the block leave the frame as it is.
        block.get_by_label("Title of the content").fill("Boats at sea")
        html = self.saved(post)
        self.assertIn('data-title="Boats at sea"', html)
        expect(inside).to_have_text("Playing")

        # The frame comes back with the saved post.
        self.page.reload()
        expect(shown).to_have_js_property("clientHeight", 1720)

    def test_a_frame_is_measured_in_the_chosen_width(self):
        post = self.new_post()
        self.text.click()
        self.insert("embed")
        field = self.page.get_by_label("Link to embed")
        field.fill('<iframe src="https://chart.example/1" height="300"></iframe>')
        field.press("Enter")
        block = self.page.locator("[data-block=embed]")
        block.locator("[data-card] span").first.click()
        # The measurement in the first width is still running.
        block.get_by_role("button", name="Wide").click()
        self.wait_for_heights()
        html = self.saved(post)
        self.assertIn('data-height="2020" data-narrow-height="1342"', html)

        # One undo takes back the width and the height.
        self.page.keyboard.press("ControlOrMeta+z")
        expect(block).to_have_attribute("data-size", "regular")
        self.assertNotIn("2020", self.saved(post))

        # An undo while the editor measures leaves the height as well.
        block.get_by_role("button", name="Wide").click()
        expect(block).to_have_attribute("data-size", "wide")
        self.page.keyboard.press("ControlOrMeta+z")
        self.wait_for_heights()
        expect(block).to_have_attribute("data-size", "regular")
        self.assertNotIn("2020", self.saved(post))

    def test_a_frame_loads_again(self):
        post = self.new_post()
        self.text.click()
        self.insert("embed")
        field = self.page.get_by_label("Link to embed")
        field.fill('<iframe src="https://chart.example/1" height="300"></iframe>')
        field.press("Enter")
        self.wait_for_heights()
        self.assertIn('data-height="1720"', self.saved(post))

        # The site changed its content since.
        self.extra = 50
        block = self.page.locator("[data-block=embed]")
        block.locator("[data-card] span").first.click()
        block.get_by_role("button", name="Load again").click()
        expect(block.locator("iframe")).to_have_js_property("clientHeight", 1770)
        self.wait_for_heights()
        self.assertIn('data-height="1770" data-narrow-height="1392"', self.saved(post))
        # The server knows nothing about a frame.
        self.assertEqual(self.asked, [])

    def test_a_pasted_block_runs_no_script(self):
        self.new_post()
        self.text.click()
        script = "javascript:parent.document.title='Run'"
        self.paste_block(
            {"type": "embed", "version": 1, "platform": "frame", "title": "Fog", "url": script}
        )
        block = self.page.locator("[data-block=embed]")
        expect(block.get_by_label("Title of the content")).to_have_value("Fog")
        expect(block.locator("iframe")).to_have_count(0)

        # Measuring would load the address too.
        block.locator("[data-card] input").click()
        for name in ("Load again", "Wide"):
            block.get_by_role("button", name=name).click()
            self.page.wait_for_timeout(300)
            expect(self.page.locator("iframe")).to_have_count(0)

    def test_the_code_of_a_video_becomes_the_video(self):
        post = self.new_post()
        self.text.click()
        self.insert("embed")
        field = self.page.get_by_label("Link to embed")
        field.fill('<iframe src="https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ"></iframe>')
        field.press("Enter")
        block = self.page.locator("[data-block=embed]")
        expect(block.locator("> img")).to_have_js_property("naturalWidth", 640)
        # Its title comes from the provider.
        expect(block.get_by_label("Title of the content")).to_be_hidden()
        self.assertIn('data-video="dQw4w9WgXcQ"', self.saved(post))
