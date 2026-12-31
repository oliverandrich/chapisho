# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a link shows in a post. The server asks the other site, once, when somebody embeds it."""

import json
from email.message import Message
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from django.db import connection
from django.test import SimpleTestCase, TestCase, TransactionTestCase
from django.urls import reverse
from model_bakery import baker

from chapisho import content, embeds, outbound
from chapisho.content import ContentError, image_ids, render
from chapisho.models import Image, Membership, Site, User
from chapisho.embeds import Found
from chapisho.outbound import Answer
from tests.utils import image_file

YOUTUBE = "https://youtu.be/dQw4w9WgXcQ?t=90"
YOUTUBE_IMAGES = "https://i.ytimg.com/vi/dQw4w9WgXcQ/"
JPEG = image_file((1280, 720)).read()


def details(**values: object) -> bytes:
    return json.dumps(values).encode()


class Provider:
    """Answers with the body for the first part of an address that it knows, and else with a 404."""

    def __init__(self, answers: dict[str, bytes]):
        self.answers = answers
        self.asked: list[str] = []

    def request(self, url: str, *, seconds: float, limit: int, redirects: int = 0) -> Answer:
        self.asked.append(url)
        for start, body in self.answers.items():
            if url.startswith(start):
                return Answer(url, 200, Message(), body)
        return Answer(url, 404, Message(), b"")


class VideoCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.site = Site.objects.create(name="ada", slug="ada")
        cls.user = baker.make(User)
        baker.make(Membership, user=cls.user, site=cls.site, role="contributor")

    def setUp(self):
        self.client.force_login(self.user)
        self.address = reverse("load_embed", args=["ada"])

    def load(self, url: str, answers: dict[str, bytes]):
        self.provider = Provider(answers)
        with mock.patch.object(outbound, "request", self.provider.request):
            return self.client.post(self.address, {"url": url})


class LoadTest(VideoCase):
    def test_a_video_of_youtube(self):
        answers = {
            "https://www.youtube.com/oembed?": details(title="Sea / Sun"),
            f"{YOUTUBE_IMAGES}maxresdefault.jpg": JPEG,
        }
        response = self.load(YOUTUBE, answers)
        self.assertEqual(response.status_code, 201)
        image = Image.objects.get()
        self.assertEqual(
            response.json(),
            {
                "type": "embed",
                "url": YOUTUBE,
                "platform": "",
                "image": image.pk,
                "title": "Sea / Sun",
                "src": image.file.url,
                "width": 1280,
                "height": 720,
                "alt": "",
            },
        )
        self.assertEqual((image.site, image.uploaded_by), (self.site, self.user))
        self.assertIn("Sun", image.name)
        # The address comes from the number of the video, not from what somebody typed.
        self.assertNotIn("t%3D90", self.provider.asked[0])

    def test_an_old_video_has_only_a_small_image(self):
        response = self.load(YOUTUBE, {f"{YOUTUBE_IMAGES}hqdefault.jpg": JPEG})
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["title"], "")


PEERTUBE = "https://tube.example/w/kkGMgK9ZtnKfYAgnEtQxbv"
TIKTOK = "https://www.tiktok.com/@ada.sea/video/7106594312292453675"
TIKTOK_PLAYER = "https://www.tiktok.com/player/v1/7106594312292453675"
HTML = '<title>Boats</title><meta property="og:image" content="/a.jpg">'


class PageTest(VideoCase):
    """Links whose page says what they are."""

    def ask(self, url: str, html: str, *, end: str = ""):
        """Send `url` to the server, whose request ends at `end` after redirects."""

        self.asked = []

        def answer(address: str, **_options: object) -> Answer:
            self.asked.append(address)
            headers = Message()
            if address.endswith(".jpg"):
                return Answer(address, 200, headers, JPEG)
            headers["Content-Type"] = "text/html; charset=utf-8"
            return Answer(end or address, 200, headers, html.encode())

        with mock.patch.object(outbound, "request", answer):
            return self.client.post(self.address, {"url": url}).json()

    def test_a_video_of_peertube_on_any_server(self):
        html = f'{HTML}<meta property="og:platform" content="PeerTube">'
        for url in (
            PEERTUBE,
            "https://tube.example/videos/watch/9c9de5e8-0a1e-484a-b099-e80766180a6d",
        ):
            with self.subTest(url):
                answer = self.ask(url, html)
                found = (answer["type"], answer["url"], answer["platform"], answer["title"])
                self.assertEqual(found, ("embed", url, "peertube", "Boats"))
                self.assertTrue(answer["image"])

    def test_another_page_becomes_a_card(self):
        platform = '<meta property="og:platform" content="PeerTube">'
        for name, url, html in (
            ("no video", "https://sea.example/", HTML),
            ("the address of one, but another software", PEERTUBE, HTML),
            ("a channel", "https://tube.example/c/ada/videos", HTML + platform),
            ("a playlist", "https://tube.example/w/p/kkGMgK9ZtnKfYAgnEtQxbv", HTML + platform),
        ):
            with self.subTest(name):
                answer = self.ask(url, html)
                self.assertEqual((answer["type"], answer["url"]), ("bookmark", url))
                self.assertEqual(answer["title"], "Boats")
                self.assertEqual(answer["site"], urlsplit(url).hostname)

    def test_a_short_link_leads_to_the_frame(self):
        link = "https://vm.tiktok.com/ZMabc/"
        # What follows the address would tell who shared the link.
        answer = self.ask(link, HTML, end=f"{TIKTOK}?_r=1&u=secret")
        self.assertEqual((answer["type"], answer["platform"]), ("embed", "frame"))
        self.assertEqual(answer["url"], TIKTOK_PLAYER)
        # The image of the page is not needed.
        self.assertEqual(self.asked, [link])

    def test_vimeo_tells_the_title(self):
        oembed = "https://vimeo.com/api/oembed.json?"
        for url, video in (
            ("https://vimeo.com/channels/staffpicks/12345?share=copy", "https://vimeo.com/12345"),
            # It knows an unlisted video only with its key.
            ("https://vimeo.com/12345?h=abcdef", "https://vimeo.com/12345/abcdef"),
        ):
            with self.subTest(url):
                answer = self.load(url, {oembed: details(title="Sea /\n Sun")}).json()
                self.assertEqual((answer["platform"], answer["title"]), ("frame", "Sea / Sun"))
                (asked,) = self.provider.asked
                self.assertEqual(parse_qs(urlsplit(asked).query)["url"], [video])

        for body in (b"<html>", b"[]", details(title=" ")):
            with self.subTest(body):
                answer = self.load("https://vimeo.com/12345", {oembed: body}).json()
                self.assertEqual(answer["title"], "Vimeo")

    def test_a_link_becomes_a_frame(self):
        vimeo = "https://player.vimeo.com/video/12345?dnt=1"
        instagram = "https://www.instagram.com"
        for url, name, address in (
            (TIKTOK, "TikTok", TIKTOK_PLAYER),
            ("https://vimeo.com/12345", "Vimeo", vimeo),
            ("https://vimeo.com/channels/staffpicks/12345", "Vimeo", vimeo),
            # An unlisted video needs its key.
            ("https://vimeo.com/12345/abcdef", "Vimeo", f"{vimeo}&h=abcdef"),
            ("https://vimeo.com/12345?h=abcdef#t=1m30s", "Vimeo", f"{vimeo}&h=abcdef#t=1m30s"),
            (f"{instagram}/p/a-B_1/", "Instagram", f"{instagram}/p/a-B_1/embed/captioned/"),
            (
                f"{instagram}/ada/reel/a-B_1/?igsh=x",
                "Instagram",
                f"{instagram}/reel/a-B_1/embed/captioned/",
            ),
        ):
            with self.subTest(url):
                response = self.load(url, {})
                answer = response.json()
                self.assertEqual(response.status_code, 200)
                found = (answer["url"], answer["platform"], answer["title"], answer["image"])
                self.assertEqual(found, (address, "frame", name, 0))
                # The others tell no title.
                self.assertEqual(len(self.provider.asked), 1 if name == "Vimeo" else 0)
                # A video of TikTok stands upright.
                self.assertEqual(answer["heights"]["height"], 580 if name == "TikTok" else 0)
                # The blog has to admit the address.
                self.assertTrue(content.find_video(address, "frame"))


class FailureTest(VideoCase):
    def test_nothing_is_stored_without_an_image(self):
        for name, url, answers in (
            ("unknown to the provider", YOUTUBE, {}),
            ("no image", YOUTUBE, {YOUTUBE_IMAGES: b"<html>"}),
        ):
            with self.subTest(name):
                response = self.load(url, answers)
                self.assertEqual(response.status_code, 400)
                self.assertIn("could not be loaded", response.json()["message"])
        self.assertFalse(Image.objects.exists())

    def test_an_unusable_title_leaves_the_image(self):
        # Python refuses the last one with a RecursionError.
        for body in (b"<html>", b"[]", b"[" * 200_000):
            with self.subTest(body):
                answers = {"https://www.youtube.com/oembed?": body, YOUTUBE_IMAGES: JPEG}
                response = self.load(YOUTUBE, answers)
                self.assertEqual((response.status_code, response.json()["title"]), (201, ""))

    def test_a_slow_title_leaves_time_for_the_image(self):
        now = [0.0]

        def slow(url: str, *, seconds: float, limit: int, redirects: int = 0) -> Answer:
            if "oembed" in url:
                now[0] += seconds
                raise TimeoutError
            return Answer(url, 200, Message(), JPEG)

        with (
            mock.patch.object(outbound, "request", slow),
            mock.patch.object(embeds.time, "monotonic", side_effect=lambda: now[0]),
        ):
            self.assertEqual(embeds.fetch(YOUTUBE), Found("embed", YOUTUBE, data=JPEG))

    def test_a_page_that_does_not_answer(self):
        for url in ("https://sea.example/", "http://localhost/", "", "file:///etc/passwd"):
            with (
                self.subTest(url),
                mock.patch.object(outbound, "request", side_effect=OSError("Nobody answers.")),
            ):
                response = self.client.post(self.address, {"url": url})
                self.assertEqual(response.status_code, 400)
                self.assertIn("write the title yourself", response.json()["message"])

    def test_any_title_can_name_the_image(self):
        for title in ("..", ".", "/", "a" * 300, "\\"):
            with self.subTest(title):
                answers = {
                    "https://www.youtube.com/oembed?": details(title=title),
                    YOUTUBE_IMAGES: JPEG,
                }
                self.assertEqual(self.load(YOUTUBE, answers).status_code, 201)


class ConnectionTest(TransactionTestCase):
    def test_no_connection_waits_for_the_provider(self):
        site = Site.objects.create(name="ada", slug="ada")
        user = baker.make(User)
        baker.make(Membership, user=user, site=site, role="contributor")
        self.client.force_login(user)

        def fetch(url: str) -> Found:
            self.assertIsNone(connection.connection)
            return Found("embed", url, title="Film", data=JPEG)

        with mock.patch.object(embeds, "fetch", side_effect=fetch):
            response = self.client.post(reverse("load_embed", args=["ada"]), {"url": YOUTUBE})
        self.assertEqual(response.status_code, 201)


class ContentTest(SimpleTestCase):
    def test_the_image_of_a_video_belongs_to_the_content(self):
        nodes = [{"type": "embed", "url": YOUTUBE, "image": 7}, {"type": "embed", "url": YOUTUBE}]
        self.assertEqual(image_ids({"root": {"type": "root", "children": nodes}}), {7})

    def test_invalid_details_of_a_video_are_refused(self):
        for name, value in (
            ("image", "x"),
            ("image", -1),
            ("title", "a\0"),
            ("title", 1),
            ("size", "huge"),
            ("platform", "myspace"),
            ("platform", 1),
        ):
            node = {"type": "embed", "url": YOUTUBE, name: value}
            with self.subTest(name, value=value), self.assertRaises(ContentError):
                render({"root": {"type": "root", "children": [node]}}, {})
