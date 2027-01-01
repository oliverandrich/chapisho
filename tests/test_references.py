# SPDX-License-Identifier: AGPL-3.0-or-later
"""The title of a foreign page, which the server loads when a post about it is published."""

from datetime import timedelta
from email.message import Message
from typing import Any
from unittest import mock

import mf2py
from model_bakery import baker

from chapisho import outbound
from chapisho.models import Image, Post, Tag, PostDraft
from chapisho.outbound import Answer
from tests.test_blog import DAY, BlogCase
from tests.test_publishing import PublishingCase
from tests.test_writing import Role
from tests.utils import SHIPPED_THEMES

URL = "https://eve.example/walk/"


class TitleTest(PublishingCase):
    def setUp(self):
        self.post = self.draft(self.sign_in(Role.AUTHOR))
        self.answers: dict[str, Answer | Exception] = {}
        self.visits: list[str] = []
        self.page("<title>A walk</title>")

        patch = mock.patch.object(outbound, "request", self.request)
        patch.start()
        self.addCleanup(patch.stop)

    def page(
        self, body: str, url: str = URL, *, status: int = 200, kind: str = "text/html"
    ) -> None:
        headers = Message()
        headers["Content-Type"] = kind
        self.answers[url] = Answer(url, status, headers, body.encode())

    def request(self, url: str, **options: object) -> Answer:
        self.visits.append(url)
        answer = self.answers[url]
        if isinstance(answer, Exception):
            raise answer
        return answer

    def title(self, action: str = "publish", url: str = URL) -> str:
        """The stored title after `action`."""

        with self.captureOnCommitCallbacks(execute=True):
            self.act(self.post, action, reference=url)
        return Post.objects.get(pk=self.post.pk).reference_title

    def test_publishing_loads_the_title_once(self):
        self.assertEqual((self.title("save"), self.visits), ("", []))
        self.assertEqual(self.title(), "A walk")
        self.assertEqual(self.title(), "A walk")
        self.assertEqual(self.visits, [URL])

    def test_another_address_has_another_title(self):
        self.title()
        other = "https://bob.example/"
        self.page("no title", other)
        self.assertEqual(self.title(url=other), "")
        self.assertEqual(self.title(url=""), "")
        self.assertEqual(self.visits, [URL, other])

    def test_where_a_page_names_its_title(self):
        for body, title in (
            ("<title> A &amp;\n B </title>", "A & B"),
            ('<title>A – Eve</title><meta property="og:title" content="A">', "A"),
            ('<meta property="og:title" content=" "><title>B</title>', "B"),
            ("<svg><title>Icon</title></svg>", ""),
            ("<title><b>x</b></title>", "<b>x</b>"),
            # The search compares composed characters.
            ("<title>Cafe\u0301</title>", "Caf\u00e9"),
            ('<meta property="og:title" content="Cafe\u0301">', "Caf\u00e9"),
            (f"<title>{'long ' * 100}</title>", ("long " * 40)[:199] + "…"),
        ):
            with self.subTest(body[:50]):
                Post.objects.update(reference_title="")
                PostDraft.objects.update(reference_title="")
                self.page(body)
                self.assertEqual(self.title(), title)

    def test_a_page_that_tells_nothing(self):
        self.answers[URL] = TimeoutError()
        self.assertEqual(self.title(), "")
        self.page("<title>Not found</title>", status=404)
        self.assertEqual(self.title(), "")
        self.page("<title>x</title>", kind="image/svg+xml")
        self.assertEqual(self.title(), "")
        self.page("<title>Back</title>")
        self.assertEqual(self.title(), "Back")


class ShownTest(BlogCase):
    def referring(self, kind: str, **fields: Any) -> Post:
        values: dict[str, Any] = {
            "draft__title": "",
            "slug": "",
            "reference": URL,
            "reference_title": "A <walk>",
        }
        return self.published(Post, **(values | {"reference_kind": kind} | fields))

    def theme(self, name: str) -> None:
        self.site.theme = name
        self.site.save()

    def test_other_sites_read_the_kind(self):
        for theme in SHIPPED_THEMES:
            self.theme(theme)
            for kind, name in (
                ("reply", "in-reply-to"),
                ("like", "like-of"),
                ("repost", "repost-of"),
            ):
                with self.subTest(theme, kind=kind):
                    html = self.get(f"/{self.referring(kind).address}/").content.decode()
                    (item,) = mf2py.parse(doc=html, url="http://ada.example/")["items"]
                    self.assertEqual(item["properties"][name], [URL])
                    self.assertNotIn("walk", item["properties"]["content"][0]["value"])
                    self.assertIn(">A &lt;walk&gt;</a>", html)

    def test_the_page_of_a_photo_names_the_reference(self):
        post = self.referring("reply")
        post.kind = Post.Kind.PHOTO
        post.save()

        for theme in SHIPPED_THEMES:
            self.theme(theme)
            with self.subTest(theme):
                self.assertContains(self.get(f"/{post.address}/"), 'class="u-in-reply-to"', count=1)

    def test_the_host_stands_for_a_missing_title(self):
        post = self.referring("reply", reference_title="")
        self.assertContains(self.get(f"/{post.address}/"), ">eve.example</a>")

    def test_a_post_without_a_reference_shows_none(self):
        post = self.referring("reply", reference="")
        for theme in SHIPPED_THEMES:
            self.theme(theme)
            for path in ("/", f"/{post.address}/"):
                with self.subTest(theme, path=path):
                    self.assertNotContains(self.get(path), "u-in-reply-to")

    def test_every_kind_is_in_the_lists(self):
        self.site.ai_bots = "support"
        self.site.save()
        tag = Tag.objects.create(site=self.site, name="Sea", slug="sea")
        for number, kind in enumerate(Post.Reference):
            post = self.referring(kind, text=f"By {kind}", date=DAY + timedelta(days=number))
            post.tags.add(tag)
            self.assertContains(self.get(f"/{post.address}/"), "/tag/sea/")
            self.assertContains(self.get("/sitemap.xml"), post.address)

        for path in ("/", "/archive/", "/tag/sea/", "/feed.xml", "/feed.json", "/llms.txt"):
            for kind in Post.Reference:
                with self.subTest(path=path, kind=kind):
                    self.assertContains(self.get(path), f"By {kind}")

    def test_the_text_comes_first_in_a_list_and_last_on_its_own_page(self):
        post = self.referring("reply", text="My words")
        for theme in SHIPPED_THEMES:
            self.theme(theme)
            # A tile of the theme Photos has no room for the reference.
            places = (("/", True), (f"/{post.address}/", False))[theme == "photos" :]
            for path, text_is_first in places:
                with self.subTest(theme, path=path):
                    html = self.get(path).content.decode()
                    text, reference = html.index("<p>My words"), html.index("u-in-reply-to")
                    self.assertEqual(text < reference, text_is_first)

    def test_the_timeline_and_the_feeds_name_the_reference(self):
        # A post may consist of an image alone, which gives it no words.
        image = baker.make(Image, site=self.site, file="images/x.jpg", width=4, height=3)
        post = self.referring("repost")
        block = {"type": "image", "image": image.pk}
        post.draft.content = {"root": {"type": "root", "children": [block]}}
        post.draft.save()
        post.publish(post.published_at)
        link = f'<a class="u-repost-of" href="{URL}">A &lt;walk&gt;</a>'
        self.assertContains(self.get("/"), link)
        self.assertContains(self.get("/archive/"), "A &lt;walk&gt;")
        self.assertContains(self.get(f"/{post.address}/"), 'og:title" content="A &lt;walk&gt;"')

        (item,) = self.get("/feed.json").json()["items"]
        line = f'<p>Shared: <a href="{URL}">A &lt;walk&gt;</a></p>'
        self.assertTrue(item["content_html"].startswith(f"{line}<figure"), item["content_html"])
        self.assertContains(self.get("/feed.xml"), "<title>Shared: A &lt;walk&gt;</title>")

    def test_the_feeds_name_the_kind(self):
        for kind, words in (("reply", "In reply to"), ("like", "Liked:"), ("repost", "Shared:")):
            with self.subTest(kind):
                post = self.referring(kind, text="My words")
                (item,) = self.get("/feed.json").json()["items"]
                line = f'<p>{words} <a href="{URL}">A &lt;walk&gt;</a></p>'
                self.assertTrue(item["content_html"].startswith(line), item["content_html"])
                post.delete()

    def test_an_answer_is_called_by_its_own_words(self):
        self.referring("reply", text="My words")
        self.assertContains(self.get("/feed.xml"), "<title>My words</title>")

    def test_the_markdown_names_the_address(self):
        self.site.ai_bots = "support"
        self.site.save()
        post = self.referring("reply")
        self.assertContains(self.get(f"/{post.address}.md"), f'in-reply-to: "{URL}"')
