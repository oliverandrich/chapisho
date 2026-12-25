# SPDX-License-Identifier: AGPL-3.0-or-later
"""The title of a foreign page, which the server loads when a post about it is published."""

from email.message import Message
from unittest import mock

from chapisho import outbound
from chapisho.models import Post
from chapisho.outbound import Answer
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
