# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sites that support AI bots offer their posts and pages as Markdown."""

from datetime import UTC, datetime, timedelta

from django.utils import timezone
from model_bakery import baker

from chapisho.models import Image, Page, Post, Site, User
from tests.entries import make_entry
from tests.test_blog import DAY, BlogCase
from tests.test_bots import BROWSER, GPTBOT, agent
from tests.test_content import document, node, paragraph, text
from tests.test_writing import written

ACCEPTS = {"accept": "text/markdown, text/html;q=0.8"}


class MarkdownCase(BlogCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.site.ai_bots = "support"
        cls.site.save()

    def visit(self, path: str, **headers: str):
        return self.client.get(path, headers={"host": "ada.example"} | headers)

    def assert_markdown(self, response, *texts: str) -> None:
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "text/markdown; charset=utf-8")
        for expected in texts:
            self.assertIn(expected, response.content.decode())


class EntryTest(MarkdownCase):
    def test_the_text_with_what_belongs_to_it(self):
        post = self.published(draft__title='The "Sea" *', text="Salt & wind")
        post.set_tags(["Travel"])
        response = self.visit(f"/{post.address}.md")
        address = f"http://ada.example/{post.address}/"
        self.assertEqual(response["Link"], f'<{address}>; rel="canonical"')
        self.assertEqual(
            response.content.decode(),
            "---\n"
            'title: "The \\"Sea\\" *"\n'
            f'url: "{address}"\n'
            'site: "ada"\n'
            'language: "en"\n'
            'published: "2026-05-04T12:00:00+00:00"\n'
            f'updated: "{self.updated(post)}"\n'
            'tags: ["Travel"]\n'
            "---\n\n"
            '# The "Sea" \\*\n\n'
            "Salt & wind\n",
        )
        self.assert_markdown(response)

    def test_the_author(self):
        ada = baker.make(User, username="login", name='Ada "Countess"', slug="ada")
        post = self.published(author=ada)
        page = self.published(Page, slug="about", author=ada)

        def lines(entry: Post | Page) -> list[str]:
            text = self.visit(f"/{entry.address}.md").content.decode()
            return [line for line in text.splitlines() if line.startswith("author")]

        self.assertEqual(lines(post), [])

        Site.objects.filter(pk=self.site.pk).update(shows_authors=True)
        self.assertEqual(lines(post), ['author: "Ada \\"Countess\\""'])
        self.assertEqual(lines(page), [])

        # The username is the login.
        User.objects.filter(pk=ada.pk).update(name="")
        self.assertEqual(lines(post), [])

    def updated(self, post: Post) -> str:
        post.refresh_from_db()
        assert post.updated_at
        return post.updated_at.isoformat()

    def test_each_kind_of_block(self):
        image = Image.objects.create(
            site=self.site, file="images/x.jpg", width=4, height=3, alt="A [cat]", credit="Jane"
        )
        nested = node("listitem", node("list", node("listitem", text("b")), tag="ol"))
        blocks = [
            node("heading", text("C# *"), tag="h2"),
            node("paragraph", text("un", 1), text("clear "), text("x_y", 16)),
            node("paragraph", node("link", text("me"), url="/me/"), text(" 1 < 2")),
            node("paragraph", text("1986. A year"), {"type": "linebreak"}, text("- it was")),
            node("list", node("listitem", text("a")), nested, tag="ul"),
            node("quote", text("Two")),
            {"type": "horizontalrule"},
            node("code", text("if a:"), {"type": "linebreak"}, text("  b"), language="python"),
            {"type": "diagram", "code": "graph TD", "caption": "Flow"},
            {"type": "image", "image": image.pk, "caption": "Mia"},
            {"type": "embed", "url": "https://youtu.be/dQw4w9WgXcQ", "title": "A film"},
            {"type": "bookmark", "url": "https://sea.example/", "title": "Boats", "site": "Sea"},
        ]
        post = make_entry(
            Post, site=self.site, draft__title="All", draft__content=document(*blocks)
        )
        post.publish(DAY)
        found = self.visit(f"/{post.address}.md").content.decode()
        for expected in (
            "\n\n## C# \\*\n\n",
            "**un**clear `x_y`\n",
            "[me](http://ada.example/me/) 1 \\< 2\n",
            "\n1986\\. A year  \n\\- it was\n",
            "\n- a\n  1. b\n",
            "\n> Two\n",
            "\n---\n\n```python\nif a:\n  b\n```\n",
            "\n```mermaid\ngraph TD\n```\n",
            f"\n![A \\[cat\\]](http://ada.example{image.file.url})\n\n*Mia · Photo: Jane*\n",
            "[YouTube: A film](https://youtu.be/dQw4w9WgXcQ)\n",
            "[Boats](https://sea.example/)  \nSea\n",
        ):
            with self.subTest(expected):
                self.assertIn(expected, found)

    def test_control_characters(self):
        # The library refuses a text with many of them, such as one from a terminal.
        post = self.published(text="\x1b" * 200 + "Wind")
        self.assert_markdown(self.visit(f"/{post.address}.md"), "\n\nWind\n")

    def test_a_note_and_a_page(self):
        note = self.published(draft__title="", slug="", kind="note", text="A thought")
        text = self.visit(f"/{note.address}.md").content.decode()
        self.assertNotIn("title:", text)
        self.assertTrue(text.endswith("---\n\nA thought\n"))
        self.published(Page, draft__title="About", slug="about")
        self.assert_markdown(self.visit("/about.md"), "# About")

    def test_who_gets_markdown_at_the_address_of_the_page(self):
        path = f"/{self.published(text='Wind').address}/"
        for headers in (
            {"user-agent": GPTBOT},
            {"user-agent": agent("Claude-User/1.0")},
            ACCEPTS | {"user-agent": BROWSER},
        ):
            with self.subTest(headers):
                self.assert_markdown(self.visit(path, **headers), "\n\nWind\n")
        for headers in (
            {},
            {"user-agent": BROWSER, "accept": "text/html,application/xhtml+xml,*/*;q=0.8"},
            {"user-agent": "curl/8.0", "accept": "*/*"},
            {"user-agent": agent("Googlebot/2.1")},
            # It reads the metadata of the HTML page.
            {"user-agent": "facebookexternalhit/1.1"},
        ):
            with self.subTest(headers):
                response = self.visit(path, **headers)
                self.assertContains(response, "<p>Wind</p>")
                for name in ("User-Agent", "Accept"):
                    self.assertIn(name, response["Vary"].split(", "))

    def test_the_page_names_its_markdown(self):
        post = self.published()
        link = f'<link rel="alternate" type="text/markdown" href="/{post.address}.md">'
        self.assertContains(self.visit(f"/{post.address}/"), link)
        self.assertNotContains(self.visit("/"), 'type="text/markdown" href="/.md"')

    def test_a_former_address_redirects(self):
        page = self.published(Page, draft__title="About", slug="about")
        page.take_address("me")
        self.assertRedirects(
            self.visit("/about.md"), "/me.md", status_code=301, fetch_redirect_response=False
        )

    def test_nothing_that_readers_may_not_see(self):
        later = self.published(date=timezone.now() + timedelta(days=1))
        draft = make_entry(Post, site=self.site, draft__title="Draft", slug="draft")
        changed = self.published(text="Public words")
        changed.draft.content = written("Secret words")
        changed.draft.save()
        for address in (later.address, draft.address, "nothing"):
            with self.subTest(address):
                self.assertEqual(self.visit(f"/{address}.md").status_code, 404)
        response = self.visit(f"/{changed.address}.md")
        self.assert_markdown(response, "Public words")
        self.assertNotContains(response, "Secret")


class OverviewTest(MarkdownCase):
    def test_it_lists_pages_and_the_latest_posts(self):
        self.site.description = document(paragraph("Coffee & [cats]"))
        self.site.save()
        self.published(Page, draft__title="About", slug="about")
        old = self.published(draft__title="Old")
        note = self.published(
            draft__title="", slug="", kind="note", text="A thought", date=DAY + timedelta(days=1)
        )
        self.published(draft__title="Later", date=timezone.now() + timedelta(days=1))

        response = self.visit("/llms.txt")
        self.assertEqual(response["Content-Type"], "text/plain; charset=utf-8")
        self.assertEqual(
            response.content.decode(),
            "# ada\n"
            "> Coffee & \\[cats\\]\n\n"
            "## Pages\n\n"
            "- [About](http://ada.example/about.md)\n\n"
            "## Posts\n\n"
            f"- [A thought](http://ada.example/{note.address}.md): 2026-05-05\n"
            f"- [Old](http://ada.example/{old.address}.md): 2026-05-04\n",
        )

    def test_dates_and_language_are_those_of_the_site(self):
        self.site.language, self.site.time_zone = "de", "Europe/Berlin"
        self.site.save()
        post = self.published(date=datetime(2026, 5, 4, 22, 30, tzinfo=UTC))
        response = self.visit("/llms.txt")
        self.assertContains(response, ": 2026-05-05")
        self.assertEqual(response["Content-Language"], "de")
        self.assertEqual(self.visit(f"/{post.address}.md")["Content-Language"], "de")

    def test_the_start_page_has_the_name_of_the_site(self):
        start = self.published(Page, draft__title="Internal", slug="start", text="Ahoy")
        Site.objects.filter(pk=self.site.pk).update(start_page=start)
        for path in ("/start.md", "/llms.txt"):
            with self.subTest(path=path):
                self.assertNotContains(self.visit(path), "Internal")
        self.assertContains(self.visit("/start.md"), 'title: "ada"')
        # As in HTML, no heading stands above the text.
        self.assertNotContains(self.visit("/start.md"), "# ")
        self.assertContains(self.visit("/llms.txt"), "- [ada](http://ada.example/start.md)")

        # While readers cannot open it as the start, it is a page like others.
        Site.objects.filter(pk=self.site.pk).update(start_page=None)
        self.assertContains(self.visit("/start.md"), "# Internal")
        self.assertContains(self.visit("/llms.txt"), "- [Internal]")

    def test_an_empty_blog(self):
        self.assertEqual(self.visit("/llms.txt").content.decode(), "# ada\n")


class OtherChoicesTest(MarkdownCase):
    def test_only_a_site_that_supports_bots_offers_it(self):
        post = self.published(text="Wind")
        for choice in ("ignore", "block"):
            self.site.ai_bots = choice
            self.site.save()
            with self.subTest(choice):
                for path in (f"/{post.address}.md", "/llms.txt"):
                    self.assertEqual(self.visit(path).status_code, 404)
                response = self.visit(f"/{post.address}/", **ACCEPTS)
                self.assertContains(response, "<p>Wind</p>")
                self.assertNotContains(response, "text/markdown")
