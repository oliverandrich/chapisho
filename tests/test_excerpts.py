# SPDX-License-Identifier: AGPL-3.0-or-later
"""The excerpt of an entry: written by its author, or else the beginning of the text."""

from xml.etree import ElementTree

from chapisho import content
from chapisho.models import Membership, Page, Post
from tests.test_blog import BlogCase
from tests.test_feeds import ATOM
from tests.test_media import showing
from tests.test_writing import WritingCase


class ShownTest(BlogCase):
    def test_lists_search_engines_and_feeds_show_it(self):
        words = "Fog & <silence>"
        post = self.published(draft__excerpt=words)
        self.assertContains(self.get("/"), '<p class="p-summary">Fog &amp; &lt;silence&gt;</p>')

        page = self.get(f"/{post.address}/")
        for name in ('name="description"', 'property="og:description"'):
            self.assertContains(page, f'<meta {name} content="Fog &amp; &lt;silence&gt;">')
        self.assertContains(page, ' p-summary">Fog &amp; &lt;silence&gt;</p>')

        self.assertEqual(self.get("/feed.json").json()["items"][0]["summary"], words)
        entry = ElementTree.fromstring(self.get("/feed.xml").content).find(f"{ATOM}entry")
        assert entry is not None
        self.assertEqual(entry.findtext(f"{ATOM}summary"), "Fog &amp; &lt;silence&gt;")
        self.assertEqual(entry.findtext(f"{ATOM}content"), "<p>Text</p>")

    def test_a_long_one_is_not_cut(self):
        words = ("word " * 60).strip()
        page = self.published(Page, slug="about", draft__excerpt=words)
        self.assertContains(self.get(f"/{page.address}/"), f'name="description" content="{words}"')

    def test_the_page_and_the_feeds_leave_out_an_automatic_one(self):
        post = self.published()
        # The text begins with the same words.
        self.assertNotContains(self.get(f"/{post.address}/"), "p-summary")
        self.assertNotIn("summary", self.get("/feed.json").json()["items"][0])
        self.assertNotContains(self.get("/feed.xml"), "<summary")

    def test_an_automatic_one_has_no_headings(self):
        def block(kind: str, text: str, **fields) -> dict:
            return {"type": kind, "children": [{"type": "text", "text": text}], **fields}

        heading = block("heading", "What I take", tag="h2")
        html = content.render(
            showing(block("paragraph", "Fog."), heading, written_block("Tea.")), {}
        )
        self.assertEqual(content.teaser(html, 100), "Fog. Tea.")

        # A text of headings alone still has some words.
        self.assertEqual(content.teaser(content.render(showing(heading), {}), 100), "What I take")

    def test_an_automatic_one_has_no_titles_of_videos(self):
        video = {"type": "embed", "url": "https://youtu.be/dQw4w9WgXcQ", "title": "Big Buck Bunny"}
        html = content.render(showing(written_block("Fog."), video, written_block("Tea.")), {})
        self.assertIn("Big Buck Bunny", html)
        self.assertEqual(content.teaser(html, 100), "Fog. Tea.")

        html = content.render(showing(video), {})
        self.assertEqual(content.teaser(html, 100), "YouTube: Big Buck Bunny")

    def test_the_markdown_has_it(self):
        self.site.ai_bots = self.site.AIBots.SUPPORT
        self.site.save()
        post = self.published(draft__excerpt="Fog")
        self.assertContains(self.get(f"/{post.address}.md"), 'description: "Fog"')


def written_block(text: str) -> dict:
    return {"type": "paragraph", "children": [{"type": "text", "text": text}]}


class WrittenTest(WritingCase):
    def stored(self, entry: Post | Page) -> tuple[str, str]:
        entry.refresh_from_db()
        return entry.draft.excerpt, entry.excerpt

    def test_the_editor_saves_it_with_the_text(self):
        post = self.entry(author=self.sign_in(Membership.Role.AUTHOR))
        self.assertEqual(self.save(post, excerpt=" Two \n lines ").status_code, 200)
        self.assertEqual(self.stored(post), ("Two lines", ""))
        data = self.client.get(self.url("edit", post)).context["data"]
        self.assertEqual(data["excerpt"], "Two lines")

        # The same state again, because the answer got lost.
        repeated = self.save(post, excerpt="Two lines", revision=1)
        self.assertEqual(repeated.status_code, 200)
        self.assertEqual(self.save(post, excerpt="Other", revision=1).status_code, 409)

    def test_readers_see_a_change_after_an_update(self):
        post = self.entry(author=self.sign_in(Membership.Role.AUTHOR), draft__excerpt="Fog")
        post.publish()
        self.assertEqual(self.stored(post), ("Fog", "Fog"))
        self.assertFalse(post.has_changes)

        self.save(post, title=post.draft.title, content=post.draft.content, excerpt="Rain")
        self.assertEqual(self.stored(post), ("Rain", "Fog"))
        self.assertTrue(post.has_changes)

    def test_one_that_does_not_fit_is_refused(self):
        post = self.entry(author=self.sign_in(Membership.Role.AUTHOR))
        for excerpt in ("x" * 301, 5, "\0"):
            with self.subTest(excerpt=excerpt):
                self.assertEqual(self.save(post, excerpt=excerpt).status_code, 400)

    def test_an_editor_from_before_a_deploy_keeps_it(self):
        post = self.entry(author=self.sign_in(Membership.Role.AUTHOR), draft__excerpt="Fog")
        self.assertEqual(self.save(post).status_code, 200)
        self.assertEqual(self.stored(post)[0], "Fog")

    def test_notes_and_photos_have_none(self):
        # The lists show them whole.
        author = self.sign_in(Membership.Role.AUTHOR)
        for kind, expected in (("article", "Fog"), ("note", ""), ("photo", "")):
            with self.subTest(kind=kind):
                post = self.entry(author=author, kind=kind)
                self.assertEqual(self.save(post, excerpt="Fog").status_code, 200)
                self.assertEqual(self.stored(post)[0], expected)
