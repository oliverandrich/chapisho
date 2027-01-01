# SPDX-License-Identifier: AGPL-3.0-or-later
"""A video of another provider on the blog, in Chromium. The tests answer in its place."""

from urllib.parse import urlsplit

from django.conf import settings
from model_bakery import baker
from playwright.sync_api import Locator, Route, expect

from chapisho.models import Domain, Post, Site, User
from tests.entries import make_entry
from tests.browser import BrowserTestCase
from tests.test_media import showing
from tests.utils import SHIPPED_THEMES, image_file, stored_image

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
        post = make_entry(Post, site=self.site, draft__title="Videos")
        video = {"type": "embed", "platform": platform}
        post.draft.content = showing(*(video | {"url": url} for url in urls))
        post.draft.save()
        post.publish()
        self.page.goto(f"{self.blog}/{post.address}/")

    def test_nothing_loads_from_the_provider_before_a_click(self):
        self.open(YOUTUBE)
        youtube = self.page.locator(".video")
        expect(youtube).to_contain_text("A click loads the video from YouTube.")
        self.page.wait_for_load_state("networkidle")
        self.assertEqual(self.requests, [])

        youtube.get_by_role("link").click()
        player = youtube.locator("iframe")
        expect(player.content_frame.get_by_text("The player")).to_be_visible()
        expect(player).to_be_focused()
        # YouTube refuses to play without the origin of the page.
        address = "https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ?autoplay=1"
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

    def show_frames(self, *frames: dict) -> list[Locator]:
        post = make_entry(Post, site=self.site, draft__title="Frames")
        frame = {"type": "embed", "platform": "frame", "url": "https://music.example/embed/1"}
        post.draft.content = showing(*(frame | each for each in frames))
        post.draft.save()
        post.publish()
        self.page.goto(f"{self.blog}/{post.address}/")
        figures = self.page.locator(".video.frame")
        expect(figures).to_have_count(len(frames))
        return figures.all()

    def test_a_frame_waits_below_an_overlay_of_its_size(self):
        heights = {"height": 352, "narrowHeight": 410}
        for theme in SHIPPED_THEMES:
            for width, height in ((1280, 352), (390, 410)):
                with (
                    self.subTest(theme=theme, width=width),
                    self.settings(SECURE_CSP=settings.CONTENT_SECURITY_POLICY),
                ):
                    Site.objects.update(theme=theme)
                    self.page.set_viewport_size({"width": width, "height": 800})
                    self.requests.clear()
                    fog, free = self.show_frames({"title": "Fog"} | heights, {})
                    expect(fog).to_contain_text("This sends the IP address to music.example.")
                    # The caption is there from the start, so nothing moves later.
                    expect(fog.locator("figcaption")).to_have_text("Fog · music.example")
                    link = fog.locator("figcaption").get_by_role("link", name="Fog", exact=True)
                    expect(link).to_have_attribute("href", "https://music.example/embed/1")
                    # Without a title, the name of the site is enough.
                    expect(free.locator("figcaption")).to_have_text("music.example")
                    expect(self.page.locator("iframe")).to_have_count(0)
                    self.assertEqual(self.requests, [])

                    size = """({ offsetTop, offsetHeight, clientWidth, firstElementChild }) =>
                        [offsetTop, offsetHeight, clientWidth, firstElementChild.offsetWidth]"""
                    before = [each.evaluate(size) for each in (fog, free)]
                    for _top, _height, available, shown in before:
                        self.assertEqual(shown, available)
                    # The sign for a video.
                    sign = "(each) => getComputedStyle(each, '::before').content"
                    self.assertEqual(link.evaluate(sign), "none")
                    for figure in (fog, free):
                        figure.get_by_role("button", name="Load content").click()
                    player = fog.locator("iframe")
                    expect(player.content_frame.get_by_text("The player")).to_be_visible()
                    expect(fog.get_by_role("button")).to_have_count(0)
                    # Spotify's player shrinks for one pixel less.
                    expect(player).to_have_js_property("clientHeight", height)
                    self.assertEqual([each.evaluate(size) for each in (fog, free)], before)

                    # It must neither send the reader away nor lose the session of its own site.
                    sandbox = (player.get_attribute("sandbox") or "").split()
                    self.assertIn("allow-same-origin", sandbox)
                    self.assertNotIn("allow-top-navigation", sandbox)
                    # The request of the second frame must not arrive during the next round.
                    second = free.locator("iframe")
                    expect(second.content_frame.get_by_text("The player")).to_be_visible()
                    box = second.bounding_box()
                    assert box
                    self.assertAlmostEqual(box["width"] / box["height"], 16 / 9, places=1)

    def test_a_frame_shows_at_once_if_the_site_says_so(self):
        Site.objects.update(frames_wait=False)
        with self.settings(SECURE_CSP=settings.CONTENT_SECURITY_POLICY):
            near, _tall, far = self.show_frames(
                {"title": "Fog"},
                {"height": 10**6, "url": "https://music.example/tall"},
                {"url": "https://music.example/far"},
            )
            expect(near.locator("iframe").content_frame.get_by_text("The player")).to_be_visible()
            expect(near.get_by_role("button")).to_have_count(0)
            expect(near.locator("figcaption")).to_have_text("Fog · music.example")
            # Nobody asked for it, so it takes no focus, and one far below waits.
            expect(self.page.locator("body")).to_be_focused()
            asked = {url for url, _referrer in self.requests}
            self.assertNotIn("https://music.example/far", asked)

            far.scroll_into_view_if_needed()
            expect(far.locator("iframe").content_frame.get_by_text("The player")).to_be_visible()

        # Videos wait all the same.
        self.requests.clear()
        self.open(YOUTUBE)
        expect(self.page.locator(".video")).to_contain_text("A click loads the video from YouTube.")
        self.assertEqual(self.requests, [])

    def test_a_frame_reports_its_height(self):
        # How Instagram, Datawrapper and Embedly name it.
        reports = {
            "www.instagram.com": 'JSON.stringify({ type: "MEASURE", details: { height: 796 } })',
            "chart.example": '{ sentinel: "amp", type: "embed-size", height: 640 }',
            "resize.example": 'JSON.stringify({ context: "iframe.resize", height: 480 })',
            # Nobody can bury the rest of the page below it.
            "tall.example": '{ type: "embed-size", height: 1e6 }',
        }

        def report(route: Route) -> None:
            message = reports[urlsplit(route.request.url).netloc]
            body = f"<script>parent.postMessage({message}, '*')</script>"
            route.fulfill(content_type="text/html", body=body)

        self.context.route(lambda url: urlsplit(url).netloc in reports, report)
        frames = [{"url": f"https://{host}/1", "height": 300} for host in reports]
        for figure, height in zip(self.show_frames(*frames), (796, 640, 480, 5000), strict=True):
            figure.get_by_role("button", name="Load content").click()
            expect(figure.locator("iframe")).to_have_js_property("clientHeight", height)

    def test_the_preview_image_comes_from_the_blog(self):
        image = stored_image(self.site, baker.make(User), image_file((640, 480)))
        for size, least in (("regular", 700), ("wide", 1000), ("full", 1270)):
            with self.subTest(size):
                post = make_entry(Post, site=self.site, draft__title="Video")
                video = {"type": "embed", "url": YOUTUBE, "title": "Sea", "size": size}
                below = {"type": "paragraph", "children": [{"type": "text", "text": "Below"}]}
                post.draft.content = showing(video | {"image": image.pk}, below)
                post.draft.save()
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
        youtube = "https://www.youtube-nocookie.com/embed/"
        cases = {
            f"{YOUTUBE}&t=90": f"{youtube}dQw4w9WgXcQ?autoplay=1&start=90",
            "https://youtu.be/dQw4w9WgXcQ?t=1h2m3s": f"{youtube}dQw4w9WgXcQ?autoplay=1&start=3723",
            f"{YOUTUBE}&t=later": f"{youtube}dQw4w9WgXcQ?autoplay=1",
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
