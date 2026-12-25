# SPDX-License-Identifier: AGPL-3.0-or-later
"""A video of another provider on the blog, in Chromium. The tests answer in its place."""

from urllib.parse import urlsplit

from model_bakery import baker
from playwright.sync_api import Route, expect

from chapisho import images
from chapisho.models import Domain, Post, Site, User
from tests.browser import BrowserTestCase
from tests.test_media import showing
from tests.utils import image_file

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

    def open(self, *urls: str) -> None:
        post = Post(site=self.site, title="Videos")
        post.content = showing(*({"type": "embed", "url": url} for url in urls))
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
                expect(figure.get_by_role("link")).to_have_count(0)

        box = youtube.locator("iframe").bounding_box()
        assert box
        self.assertAlmostEqual(box["width"] / box["height"], 16 / 9, places=1)

    def test_the_preview_image_comes_from_the_blog(self):
        image = images.store(self.site, baker.make(User), image_file((640, 480)))
        for size, least in (("regular", 700), ("wide", 1000), ("full", 1270)):
            with self.subTest(size):
                post = Post(site=self.site, title="Video")
                video = {"type": "embed", "url": YOUTUBE, "title": "Sea", "size": size}
                post.content = showing(video | {"image": image.pk})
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

                poster.click()
                player = figure.locator("iframe")
                expect(player).to_have_attribute("title", "YouTube: Sea")
                box = player.bounding_box()
                assert box
                # The player takes exactly the place of the image.
                self.assertAlmostEqual(box["width"], shown["width"], delta=2)
                self.assertAlmostEqual(box["height"], shown["height"], delta=2)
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
        for address in cases.values():
            # A played video is no link any more.
            self.page.locator(".video a").first.click()
            expect(self.page.locator("iframe").last).to_have_attribute("src", address)

    def test_a_click_for_a_new_tab_opens_the_provider(self):
        self.open(YOUTUBE)
        with self.context.expect_page() as tab:
            self.page.locator(".video").get_by_role("link").click(modifiers=["ControlOrMeta"])
        tab.value.wait_for_url(YOUTUBE)
        expect(self.page.locator("iframe")).to_have_count(0)
