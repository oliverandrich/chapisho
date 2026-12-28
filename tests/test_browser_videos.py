# SPDX-License-Identifier: AGPL-3.0-or-later
"""A video of another provider on the blog, in Chromium. The tests answer in its place."""

from urllib.parse import urlsplit

from django.conf import settings
from model_bakery import baker
from playwright.sync_api import Route, expect

from chapisho.models import Domain, Post, Site, User
from tests.browser import BrowserTestCase
from tests.test_media import showing
from tests.utils import image_file, stored_image

YOUTUBE = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"


class VideoTest(BrowserTestCase):
    def setUp(self):
        super().setUp()
        self.site = Site.objects.create(name="Ada", slug="ada")
        Domain.objects.create(site=self.site, host="ada.localhost", is_primary=True)
        self.blog = f"http://ada.localhost:{urlsplit(self.live_server_url).port}"

        self.requests: list[tuple[str, str | None]] = []

        def answer(route: Route) -> None:
            request = route.request
            self.requests.append((request.url, request.header_value("referer")))
            route.fulfill(content_type="text/html", body="<p>The player</p>")

        self.context.route(lambda url: ".localhost" not in urlsplit(url).netloc, answer)

    def open(self, *urls: str, platform: str = "") -> None:
        post = Post(site=self.site, title="Videos")
        video = {"type": "embed", "platform": platform}
        post.content = showing(*(video | {"url": url} for url in urls))
        post.publish()
        self.page.goto(f"{self.blog}/{post.address}/")

    def test_nothing_loads_from_the_provider_before_a_click(self):
        self.open(YOUTUBE, "https://vimeo.com/12345/abcdef")
        youtube, vimeo = self.page.locator(".video").all()
        expect(youtube).to_contain_text("A click loads the video from YouTube.")
        expect(vimeo).to_contain_text("A click loads the video from Vimeo.")
        self.page.wait_for_load_state("networkidle")
        self.assertEqual(self.requests, [])

        for figure, address in (
            (youtube, "https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ?autoplay=1"),
            (vimeo, "https://player.vimeo.com/video/12345?autoplay=1&dnt=1&h=abcdef"),
        ):
            with self.subTest(address=address):
                self.requests.clear()
                figure.get_by_role("link").click()
                player = figure.locator("iframe")
                expect(player.content_frame.get_by_text("The player")).to_be_visible()
                expect(player).to_be_focused()
                # YouTube refuses to play without the origin of the page.
                self.assertEqual(self.requests, [(address, f"{self.blog}/")])

        box = youtube.locator("iframe").bounding_box()
        assert box
        self.assertAlmostEqual(box["width"] / box["height"], 16 / 9, places=1)

    def test_a_video_of_peertube(self):
        with self.settings(SECURE_CSP=settings.CONTENT_SECURITY_POLICY):
            self.open("https://tube.example/w/abc?start=1m30s", platform="peertube")
            figure = self.page.locator(".video")
            # Not PeerTube, since a click tells the server of the video about the reader.
            expect(figure).to_contain_text("A click loads the video from tube.example.")
            figure.get_by_role("link").click()
            player = figure.locator("iframe")
            expect(player.content_frame.get_by_text("The player")).to_be_visible()

        # Without p2p=0, other viewers of the video would see the address of the reader.
        address = "https://tube.example/videos/embed/abc?autoplay=1&p2p=0&start=90"
        self.assertEqual(self.requests[0][0], address)
        self.assertNotIn("allow-top-navigation", player.get_attribute("sandbox") or "allow-top-")

    def test_a_frame_of_another_site(self):
        post = Post(site=self.site, title="Frames")
        frame = {"type": "embed", "platform": "frame", "url": "https://music.example/embed/1"}
        # How Instagram, Datawrapper and Embedly name the height.
        reports = {
            "www.instagram.com": 'JSON.stringify({ type: "MEASURE", details: { height: 796 } })',
            "chart.example": '{ sentinel: "amp", type: "embed-size", height: 640 }',
            "resize.example": 'JSON.stringify({ context: "iframe.resize", height: 480 })',
        }
        post.content = showing(
            frame | {"title": "Fog", "height": 352},
            frame,
            frame | {"height": 10**6},
            *(frame | {"url": f"https://{host}/1", "height": 300} for host in reports),
        )
        post.publish()

        def report(route: Route) -> None:
            message = reports[urlsplit(route.request.url).netloc]
            body = f"<script>parent.postMessage({message}, '*')</script>"
            route.fulfill(content_type="text/html", body=body)

        self.context.route(lambda url: urlsplit(url).netloc in reports, report)

        for theme in ("default", "plain"):
            with (
                self.subTest(theme=theme),
                self.settings(SECURE_CSP=settings.CONTENT_SECURITY_POLICY),
            ):
                Site.objects.update(theme=theme)
                self.requests.clear()
                self.page.goto(f"{self.blog}/{post.address}/")
                figures = self.page.locator(".video")
                expect(figures.first).to_contain_text("music.example: Fog")
                expect(figures.first).to_contain_text(
                    "A click loads the content from music.example."
                )
                self.assertEqual(self.requests, [])

                for figure in figures.all():
                    figure.get_by_role("link").click()
                fixed, free, tall, *reported = (
                    figure.locator("iframe") for figure in figures.all()
                )
                expect(fixed.content_frame.get_by_text("The player")).to_be_visible()
                # Spotify's player shrinks for one pixel less.
                expect(fixed).to_have_js_property("clientHeight", 352)
                expect(fixed).to_have_css("border-top-width", "0px")
                caption = figures.first.locator("figcaption")
                expect(caption).to_have_text("Fog · loaded from music.example")
                link = caption.get_by_role("link", name="Fog", exact=True)
                expect(link).to_have_attribute("href", "https://music.example/embed/1")
                for name, value in (("border-top-width", "0px"), ("padding-top", "0px")):
                    expect(link).to_have_css(name, value)
                # Without a title, the name of the site is enough.
                expect(figures.nth(1).locator("figcaption")).to_have_text("music.example")
                # It must neither send the reader away nor lose the session of its own site.
                sandbox = (fixed.get_attribute("sandbox") or "").split()
                self.assertIn("allow-same-origin", sandbox)
                self.assertNotIn("allow-top-navigation", sandbox)

                box = free.bounding_box()
                assert box
                self.assertAlmostEqual(box["width"] / box["height"], 16 / 9, places=1)
                for shown, height in zip(reported, (796, 640, 480), strict=True):
                    expect(shown).to_have_js_property("clientHeight", height)
                # Nobody can bury the rest of the page below it.
                expect(tall).to_have_js_property("clientHeight", 5000)

    def test_a_video_of_tiktok_stands_upright(self):
        with self.settings(SECURE_CSP=settings.CONTENT_SECURITY_POLICY):
            self.open("https://www.tiktok.com/@ada/video/12345")
            figure = self.page.locator(".video")
            figure.get_by_role("link").click()
            player = figure.locator("iframe")
            expect(player.content_frame.get_by_text("The player")).to_be_visible()

        address = "https://www.tiktok.com/player/v1/12345?autoplay=1"
        self.assertEqual(self.requests[0][0], address)
        box = player.bounding_box()
        assert box
        self.assertAlmostEqual(box["width"] / box["height"], 9 / 16, places=1)
        self.assertLess(box["height"], 800)

    def test_the_preview_image_comes_from_the_blog(self):
        image = stored_image(self.site, baker.make(User), image_file((640, 480)))
        for size, least in (("regular", 700), ("wide", 1000), ("full", 1270)):
            with self.subTest(size):
                post = Post(site=self.site, title="Video")
                video = {"type": "embed", "url": YOUTUBE, "title": "Sea", "size": size}
                below = {"type": "paragraph", "children": [{"type": "text", "text": "Below"}]}
                post.content = showing(video | {"image": image.pk}, below)
                post.publish()
                self.page.goto(f"{self.blog}/{post.address}/")

                figure = self.page.locator(".video")
                poster = figure.locator("img")
                expect(poster).not_to_have_js_property("naturalWidth", 0)
                shown = poster.bounding_box()
                assert shown
                self.assertGreater(shown["width"], least)
                self.assertAlmostEqual(shown["width"] / shown["height"], 16 / 9, places=1)
                # A shared link shows the image too.
                size_of_card = self.page.evaluate(
                    """async () => {
                        const image = new Image();
                        image.src = document.querySelector('meta[property="og:image"]').content;
                        await image.decode();
                        return [image.naturalWidth, image.naturalHeight];
                    }"""
                )
                self.assertEqual(size_of_card, [1200, 630])
                self.assertEqual(self.requests, [])

                paragraph = self.page.get_by_text("Below", exact=True)
                # A click scrolls the image into view first.
                poster.scroll_into_view_if_needed()
                place = paragraph.bounding_box()
                assert place
                poster.click()
                player = figure.locator("iframe")
                expect(player).to_have_attribute("title", "YouTube: Sea")
                box = player.bounding_box()
                assert box
                # The player takes exactly the place of the image.
                self.assertAlmostEqual(box["width"], shown["width"], delta=2)
                self.assertAlmostEqual(box["height"], shown["height"], delta=2)
                # Its title stays below it, and nothing moves.
                expect(figure.get_by_role("link", name="YouTube: Sea")).to_be_visible()
                expect(poster).to_have_count(0)
                expect(figure).to_contain_text("The video is loaded from YouTube.")
                after = paragraph.bounding_box()
                assert after
                self.assertAlmostEqual(after["y"], place["y"], delta=1)
                self.requests.clear()

    def test_a_video_starts_where_its_link_says(self):
        youtube, vimeo = (
            "https://www.youtube-nocookie.com/embed/",
            "https://player.vimeo.com/video/",
        )
        cases = {
            f"{YOUTUBE}&t=90": f"{youtube}dQw4w9WgXcQ?autoplay=1&start=90",
            "https://youtu.be/dQw4w9WgXcQ?t=1h2m3s": f"{youtube}dQw4w9WgXcQ?autoplay=1&start=3723",
            f"{YOUTUBE}&t=later": f"{youtube}dQw4w9WgXcQ?autoplay=1",
            "https://vimeo.com/12345#t=1m30s": f"{vimeo}12345?autoplay=1&dnt=1#t=90s",
        }
        self.open(*cases)
        for number, address in enumerate(cases.values()):
            self.page.locator(".video a").nth(number).click()
            expect(self.page.locator("iframe").last).to_have_attribute("src", address)

    def test_the_title_of_a_playing_video_leads_to_the_provider(self):
        self.open(YOUTUBE)
        link = self.page.locator(".video").get_by_role("link")
        link.click()
        expect(self.page.locator("iframe")).to_have_count(1)
        link.click()
        self.page.wait_for_url(YOUTUBE)

    def test_a_click_for_a_new_tab_opens_the_provider(self):
        self.open(YOUTUBE)
        link = self.page.locator(".video").get_by_role("link")
        expect(link).to_have_attribute("href", YOUTUBE)

        # Playwright's WebKit does not intercept the first request of a tab to another host, so the
        # test would load the real page.
        link.evaluate("(link) => { link.href = '/?elsewhere'; }")
        with self.context.expect_page() as tab:
            link.click(modifiers=["ControlOrMeta"])
        tab.value.wait_for_url(f"{self.blog}/?elsewhere")
        expect(self.page.locator("iframe")).to_have_count(0)
