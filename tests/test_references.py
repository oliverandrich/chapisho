# SPDX-License-Identifier: AGPL-3.0-or-later
"""The title of a foreign page, which the server loads when a post about it is published."""

from datetime import timedelta
from email.message import Message
from typing import Any
from unittest import mock

import mf2py

from chapisho import outbound
from chapisho.models import Post, Tag
from chapisho.outbound import Answer
from tests.test_blog import DAY, BlogCase
from tests.test_publishing import PublishingCase
from tests.test_writing import Role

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
            "title": "",
            "slug": "",
            "reference": URL,
            "reference_title": "A <walk>",
        }
        return self.published(Post, **(values | {"reference_kind": kind} | fields))

    def theme(self, name: str) -> None:
        self.site.theme = name
        self.site.save()

    def test_other_sites_read_the_kind(self):
        for theme in ("default", "plain"):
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

    def test_the_host_stands_for_a_missing_title(self):
        post = self.referring("reply", reference_title="")
        self.assertContains(self.get(f"/{post.address}/"), ">eve.example</a>")

    def test_a_post_without_a_reference_shows_none(self):
        post = self.referring("like", reference="")
        for path in ("/", f"/{post.address}/"):
            self.assertNotContains(self.get(path), 'class="reference"')

    def test_likes_have_their_own_address_alone(self):
        self.site.ai_bots = "support"
        self.site.save()
        tag = Tag.objects.create(site=self.site, name="Sea", slug="sea")
        for number, kind in enumerate(("reply", "like", "repost")):
            post = self.referring(kind, text=f"By {kind}", date=DAY + timedelta(days=number))
            post.tags.add(tag)

        lists = ("/", "/archive/", "/tag/sea/", "/feed.xml", "/feed.json", "/llms.txt")
        for path in lists:
            with self.subTest(path=path):
                response = self.get(path)
                self.assertContains(response, "By reply")
                self.assertContains(response, "By repost")
                self.assertNotContains(response, "By like")

        like = Post.objects.get(reference_kind="like")
        self.assertNotContains(self.get("/sitemap.xml"), like.address)
        response = self.get(f"/{like.address}/")
        self.assertContains(response, "By like")
        # The page of a tag may have no other post.
        self.assertNotContains(response, "/tag/sea/")

        # The kind counts only next to an address.
        Post.objects.update(reference="")
        self.assertContains(self.get("/"), "By like")

    def test_the_timeline_and_the_feeds_name_the_reference(self):
        post = self.referring("repost")
        post.content = {}
        post.publish(post.published_at)
        link = f'<a class="u-repost-of" href="{URL}">A &lt;walk&gt;</a>'
        self.assertContains(self.get("/"), link)
        self.assertContains(self.get("/archive/"), "A &lt;walk&gt;")
        self.assertContains(self.get(f"/{post.address}/"), 'og:title" content="A &lt;walk&gt;"')

        (item,) = self.get("/feed.json").json()["items"]
        self.assertEqual(item["content_html"], f'<p>Shared: <a href="{URL}">A &lt;walk&gt;</a></p>')
        self.assertContains(self.get("/feed.xml"), "<title>Shared: A &lt;walk&gt;</title>")

    def test_an_answer_is_called_by_its_own_words(self):
        self.referring("reply", text="My words")
        self.assertContains(self.get("/feed.xml"), "<title>My words</title>")

    def test_the_markdown_names_the_address(self):
        self.site.ai_bots = "support"
        self.site.save()
        post = self.referring("reply")
        self.assertContains(self.get(f"/{post.address}.md"), f'in-reply-to: "{URL}"')
