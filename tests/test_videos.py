# SPDX-License-Identifier: AGPL-3.0-or-later
"""The preview image and the title of a video come from its provider, once, through the server."""

import io
import json
import urllib.error
from typing import Any, cast
from unittest import mock

from django.db import connection
from django.test import SimpleTestCase, TestCase, TransactionTestCase
from django.urls import reverse
from model_bakery import baker

from chapisho import videos
from chapisho.content import ContentError, image_ids, render
from chapisho.models import Image, Membership, Site, User
from tests.utils import image_file

YOUTUBE = "https://youtu.be/dQw4w9WgXcQ?t=90"
YOUTUBE_IMAGES = "https://i.ytimg.com/vi/dQw4w9WgXcQ/"
VIMEO_IMAGE = "https://i.vimeocdn.com/video/1-d_1280?region=us"
JPEG = image_file((1280, 720)).read()


def details(**values: object) -> bytes:
    return json.dumps(values).encode()


class Provider:
    """Answers with the body for the first part of an address that it knows, and else with a 404."""

    def __init__(self, answers: dict[str, bytes]):
        self.answers = answers
        self.asked: list[str] = []

    def open(self, url: str, timeout: float) -> io.BytesIO:
        self.asked.append(url)
        for start, body in self.answers.items():
            if url.startswith(start):
                return io.BytesIO(body)
        raise urllib.error.HTTPError(url, 404, "Not Found", mock.Mock(), None)


class VideoCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.site = Site.objects.create(name="ada", slug="ada")
        cls.user = baker.make(User)
        baker.make(Membership, user=cls.user, site=cls.site, role="contributor")

    def setUp(self):
        self.client.force_login(self.user)

    def load(self, url: str, answers: dict[str, bytes]):
        self.provider = Provider(answers)
        with mock.patch.object(videos, "opener", self.provider):
            return self.client.post(reverse("load_video", args=["ada"]), {"url": url})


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
                "image": image.pk,
                "title": "Sea / Sun",
                "src": image.file.url,
                "width": 1280,
                "height": 720,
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

    def test_an_unlisted_video_of_vimeo(self):
        answers = {
            "https://vimeo.com/api/oembed.json?": details(title="Film", thumbnail_url=VIMEO_IMAGE),
            VIMEO_IMAGE: JPEG,
        }
        response = self.load("https://vimeo.com/12345/abc123", answers)
        self.assertEqual((response.status_code, response.json()["title"]), (201, "Film"))
        self.assertIn("vimeo.com%2F12345%2Fabc123", self.provider.asked[0])


class FailureTest(VideoCase):
    def test_nothing_is_stored_without_an_image(self):
        for name, url, answers in (
            ("unknown to the provider", YOUTUBE, {}),
            ("no image", YOUTUBE, {YOUTUBE_IMAGES: b"<html>"}),
            ("no JSON", "https://vimeo.com/1", {"https://vimeo.com/api": b"<html>"}),
            ("no object", "https://vimeo.com/1", {"https://vimeo.com/api": b"[]"}),
            ("too large", YOUTUBE, {YOUTUBE_IMAGES: JPEG + b"x" * videos.MAX_BYTES}),
        ):
            with self.subTest(name):
                response = self.load(url, answers)
                self.assertEqual(response.status_code, 400)
                self.assertIn("could not be loaded", response.json()["message"])
        self.assertFalse(Image.objects.exists())

    def test_the_server_visits_only_the_two_providers(self):
        for url in ("http://localhost/", "https://a.example/v.jpg", "", "file:///etc/passwd"):
            with self.subTest(url):
                self.assertEqual(self.load(url, {}).status_code, 400)
                self.assertEqual(self.provider.asked, [])
        # Vimeo's answer names the address of the image.
        for url in (
            "http://i.vimeocdn.com/x",
            "https://localhost/x",
            "https://i.vimeocdn.com@localhost/x",
            "https://i.vimeocdn.com:8000/x",
            7,
        ):
            with self.subTest(url):
                answers = {"https://vimeo.com/api": details(thumbnail_url=url)}
                self.assertEqual(self.load("https://vimeo.com/1", answers).status_code, 400)
                self.assertEqual(len(self.provider.asked), 1)

    def test_a_slow_provider_does_not_hold_the_server(self):
        class Slow(io.BytesIO):
            # A real response returns whatever has arrived. Its read() waits for the full size.
            def read1(self, size: int | None = -1, /) -> bytes:
                return b"x"

        with (
            mock.patch.object(videos, "opener", mock.Mock(open=lambda url, timeout: Slow())),
            mock.patch.object(videos.time, "monotonic", side_effect=range(0, 1000, 3)),
            self.assertRaises(OSError),
        ):
            videos.download("https://i.ytimg.com/x", videos.time.monotonic() + videos.SECONDS)

    def test_a_slow_title_leaves_time_for_the_image(self):
        now = [0.0]

        def slow(url: str, timeout: float) -> io.BytesIO:
            if "oembed" in url:
                now[0] += timeout
                raise TimeoutError
            return io.BytesIO(JPEG)

        with (
            mock.patch.object(videos, "opener", mock.Mock(open=slow)),
            mock.patch.object(videos.time, "monotonic", side_effect=lambda: now[0]),
        ):
            self.assertEqual(videos.fetch(YOUTUBE), ("", JPEG))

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

        def fetch(url: str) -> tuple[str, bytes]:
            self.assertIsNone(connection.connection)
            return "Film", JPEG

        with mock.patch.object(videos, "fetch", side_effect=fetch):
            response = self.client.post(reverse("load_video", args=["ada"]), {"url": YOUTUBE})
        self.assertEqual(response.status_code, 201)


class RedirectTest(SimpleTestCase):
    def test_the_opener_follows_no_redirect(self):
        handlers = [type(each).__name__ for each in cast(Any, videos.opener).handlers]
        self.assertIn("NoRedirects", handlers)
        self.assertNotIn("HTTPRedirectHandler", handlers)
        self.assertNotIn("FileHandler", handlers)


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
        ):
            node = {"type": "embed", "url": YOUTUBE, name: value}
            with self.subTest(name, value=value), self.assertRaises(ContentError):
                render({"root": {"type": "root", "children": [node]}}, {})
