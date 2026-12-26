# SPDX-License-Identifier: AGPL-3.0-or-later
"""Cards for pages of other sites. The server reads the page once and stores its image."""

from email.message import Message
from unittest import mock

from django.db import connection
from django.test import SimpleTestCase, TransactionTestCase
from django.urls import reverse
from model_bakery import baker

from chapisho import media, outbound, sharing
from chapisho.announcing import foreign_links
from chapisho.content import ContentError, image_ids, is_empty, links, render, teaser
from chapisho.markdown import markdown
from chapisho.microformats import Preview, preview_of
from chapisho.models import Image, Membership, Post, Site, User
from chapisho.outbound import Answer
from tests.test_blog import DAY, BlogCase
from tests.test_content import PICTURE, document
from tests.test_media import showing
from tests.utils import image_file
from tests.test_videos import VideoCase

URL = "https://sea.example/boats?a=1&b=2"
JPEG = image_file((1200, 630)).read()
CARD = {
    "type": "bookmark",
    "url": URL,
    "title": "Boats & <sails>",
    "description": "All about boats.",
    "site": "The Sea",
    "image": 1,
}


def headers(kind: str = "text/html; charset=utf-8") -> Message:
    message = Message()
    message["Content-Type"] = kind
    return message


def page(*metas: tuple[str, str], title: str = "") -> bytes:
    tags = "".join(f'<meta property="{name}" content="{value}">' for name, value in metas)
    return f"<html><head><title>{title}</title>{tags}</head></html>".encode()


class PreviewTest(SimpleTestCase):
    def read(self, html: bytes) -> Preview:
        return preview_of(html, headers(), URL)

    def test_a_page_with_open_graph(self):
        html = page(
            ("og:title", "Boats &amp; sails"),
            ("og:description", "All  about\nboats."),
            ("og:site_name", "The Sea"),
            ("og:image", "/images/boat.jpg"),
            title="Boats | The Sea",
        )
        image = "https://sea.example/images/boat.jpg"
        expected = Preview("Boats & sails", "All about boats.", "The Sea", image)
        self.assertEqual(self.read(html), expected)

    def test_a_page_without_it(self):
        html = b"""<title>Boats</title><meta name="Description" content="Some words">
            <meta name="twitter:image" content="https://cdn.example/x.png">"""
        expected = Preview("Boats", "Some words", "sea.example", "https://cdn.example/x.png")
        self.assertEqual(self.read(html), expected)

    def test_a_page_that_says_nothing(self):
        url = "https://www.sea.example/"
        self.assertEqual(preview_of(b"", headers(), url), Preview("", "", "sea.example", ""))

    def test_an_image_needs_a_web_address(self):
        for address in ("data:image/png;base64,AA", "javascript:x", "ftp://a/b", "x" * 2000, ""):
            with self.subTest(address=address):
                self.assertEqual(self.read(page(("og:image", address))).image, "")


class Web:
    """Answers with the status, the kind and the body of an address that it knows."""

    def __init__(self, answers: dict[str, tuple[int, str, bytes]]):
        self.answers = answers

    def request(self, url: str, **_options: object) -> Answer:
        if url not in self.answers:
            raise OSError("Nobody answers.")
        status, kind, body = self.answers[url]
        return Answer(url, status, headers(kind), body)


HTML = page(("og:title", "Boats"), ("og:image", "/a.jpg"))


class LoadTest(VideoCase):
    def ask(self, answers: dict[str, tuple[int, str, bytes]], url: str = URL):
        with mock.patch.object(outbound, "request", Web(answers).request):
            return self.client.post(reverse("load_bookmark", args=["ada"]), {"url": url})

    def test_the_page_and_its_image(self):
        image = "https://sea.example/a.jpg"
        response = self.ask({URL: (200, "text/html", HTML), image: (200, "image/jpeg", JPEG)})
        self.assertEqual(response.status_code, 201)
        stored = Image.objects.get()
        self.assertEqual((stored.site, stored.uploaded_by), (self.site, self.user))
        expected: dict[str, object] = {"title": "Boats", "description": "", "site": "sea.example"}
        expected |= {"image": stored.pk, "src": stored.file.url, "width": 1200, "height": 630}
        expected["alt"] = ""
        self.assertEqual(response.json(), expected)

    def test_a_page_without_a_usable_image(self):
        image = "https://sea.example/a.jpg"
        found = {
            "missing": {},
            "not found": {image: (404, "image/jpeg", JPEG)},
            "no image": {image: (200, "image/svg+xml", b"<svg/>")},
        }
        for name, answers in found.items():
            with self.subTest(name):
                response = self.ask({URL: (200, "text/html", HTML)} | answers)
                self.assertEqual(response.status_code, 200)
                self.assertEqual((response.json()["title"], response.json()["image"]), ("Boats", 0))
        self.assertFalse(Image.objects.exists())

    def test_a_page_that_cannot_be_read(self):
        for name, answers in {
            "silent": {},
            "missing": {URL: (404, "text/html", HTML)},
            "no page": {URL: (200, "application/pdf", b"%PDF")},
        }.items():
            with self.subTest(name):
                response = self.ask(answers)
                self.assertEqual(response.status_code, 400)
                self.assertIn("could not be loaded", response.json()["message"])

    def test_an_address_inside_the_network_of_the_server_is_refused(self):
        for url in ("http://127.0.0.1/", "http://localhost/", "file:///etc/passwd", ""):
            with self.subTest(url):
                response = self.client.post(reverse("load_bookmark", args=["ada"]), {"url": url})
                self.assertEqual(response.status_code, 400)


class ConnectionTest(TransactionTestCase):
    def test_a_slow_page_keeps_no_connection(self):
        site = Site.objects.create(name="ada", slug="ada")
        user = baker.make(User)
        baker.make(Membership, user=user, site=site, role="author")
        self.client.force_login(user)

        def request(url: str, **_options: object) -> Answer:
            self.assertIsNone(connection.connection)
            raise OSError

        with mock.patch.object(outbound, "request", request):
            response = self.client.post(reverse("load_bookmark", args=["ada"]), {"url": URL})
        self.assertEqual(response.status_code, 400)


class RenderTest(SimpleTestCase):
    def test_a_card_on_a_page(self):
        html = render(document(CARD), {1: PICTURE}, on_page=True)
        self.assertInHTML("<strong>Boats &amp; &lt;sails&gt;</strong>", html)
        self.assertIn(
            '<figure class="bookmark"><a href="https://sea.example/boats?a=1&amp;b=2">', html
        )
        self.assertIn(f'src="{PICTURE.src}"', html)
        self.assertIn('alt=""', html)
        for text in ("All about boats.", "The Sea"):
            self.assertIn(text, html)

    def test_a_feed_gets_words_alone(self):
        html = render(document(CARD), {1: PICTURE})
        self.assertEqual(
            html,
            '<p><a href="https://sea.example/boats?a=1&amp;b=2">Boats &amp; &lt;sails&gt;</a>'
            "<br>All about boats.<br>The Sea</p>",
        )

    def test_a_card_without_its_details(self):
        bare = {"type": "bookmark", "url": URL}
        for on_page in (True, False):
            with self.subTest(on_page=on_page):
                html = render(document(bare), {}, on_page=on_page)
                self.assertIn(">sea.example<", html)
                self.assertEqual(html.count("sea.example<"), 1)
                self.assertNotIn("<img", html)
        self.assertEqual(
            markdown(document(bare), {}, "https://a.example/"), f"[sea.example]({URL})"
        )

    def test_only_web_pages_have_cards(self):
        for url in ("javascript:x", "mailto:a@b.example", "/about/", "", "https://[", "https://"):
            with self.subTest(url=url):
                content = document(CARD | {"url": url})
                self.assertEqual(render(content, {1: PICTURE}, on_page=True), "")
                self.assertEqual(render(content, {1: PICTURE}), "")
                self.assertEqual(markdown(content, {}, "https://a.example/"), "")
                self.assertEqual(list(links(content)), [])

    def test_a_wrong_node_is_refused(self):
        for change in ({"title": 1}, {"image": -1}, {"site": None}, {"description": "\0"}):
            with self.subTest(change), self.assertRaises(ContentError):
                render(document(CARD | change), {})

    def test_markdown(self):
        self.assertEqual(
            markdown(document(CARD), {1: PICTURE}, "https://a.example/"),
            f"[Boats \\& \\<sails\\>]({URL})\\\nAll about boats.\\\nThe Sea",
        )

    def test_the_words_of_the_card_are_no_sentence_of_the_post(self):
        words = {"type": "paragraph", "children": [{"type": "text", "text": "My words."}]}
        html = render(document(CARD, words), {}, on_page=True)
        self.assertEqual(teaser(html, 200), "My words.")
        # Alone, they say what the post is about.
        alone = render(document(CARD), {}, on_page=True)
        self.assertEqual(teaser(alone, 200), "Boats & <sails> All about boats. The Sea")
        self.assertFalse(is_empty(document(CARD)))

    def test_the_words_of_two_cards_stay_apart(self):
        html = render(document(CARD, CARD | {"title": "Second"}), {}, on_page=True)
        self.assertIn("The Sea Second", teaser(html, 200))


class UseTest(BlogCase):
    def test_the_image_belongs_to_the_other_site(self):
        image = Image.objects.create(site=self.site, file="images/x.jpg", width=1600, height=900)
        content = showing(CARD | {"image": image.pk})
        post = Post(site=self.site, title="Hello", slug="hello", content=content)
        post.publish(DAY)

        self.assertEqual(image_ids(content), {image.pk})
        self.assertEqual(media.uses(self.site, {image.pk})[image.pk], [post])
        self.assertEqual(sharing.entry_card(self.site, post).image, "")
        # A webmention tells the page about it, as about any other link.
        self.assertEqual(foreign_links(post), [URL])
        self.assertContains(self.get(f"/{post.address}/"), "images/x.jpg")
        self.assertNotContains(self.get("/feed.xml"), "images/x.jpg")
