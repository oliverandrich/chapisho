# SPDX-License-Identifier: AGPL-3.0-or-later
"""The excerpt of an entry: written by its author, or else the beginning of the text."""

from xml.etree import ElementTree

from chapisho import content
from chapisho.forms import DetailsForm, details_version
from chapisho.models import Membership, Page, Post
from tests.test_blog import BlogCase
from tests.test_feeds import ATOM
from tests.test_media import showing
from tests.test_writing import WritingCase, written


class ShownTest(BlogCase):
    def test_lists_search_engines_and_feeds_show_it(self):
        words = "Fog & <silence>"
        post = self.published(excerpt=words)
        self.assertContains(self.get("/"), '<p class="p-summary">Fog &amp; &lt;silence&gt;</p>')

        page = self.get(f"/{post.address}/")
        for name in ('name="description"', 'property="og:description"'):
            self.assertContains(page, f'<meta {name} content="Fog &amp; &lt;silence&gt;">')
        # Beside the text it would say much the same twice.
        self.assertNotContains(page, "<p>Fog")

        self.assertEqual(self.get("/feed.json").json()["items"][0]["summary"], words)
        entry = ElementTree.fromstring(self.get("/feed.xml").content).find(f"{ATOM}entry")
        assert entry is not None
        self.assertEqual(entry.findtext(f"{ATOM}summary"), "Fog &amp; &lt;silence&gt;")
        self.assertEqual(entry.findtext(f"{ATOM}content"), "<p>Text</p>")

    def test_a_long_one_is_not_cut(self):
        words = ("word " * 60).strip()
        page = self.published(Page, slug="about", excerpt=words)
        self.assertContains(self.get(f"/{page.address}/"), f'name="description" content="{words}"')

    def test_feeds_leave_out_an_automatic_one(self):
        self.published()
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
        video = {"type": "embed", "url": "https://vimeo.com/1084537", "title": "Big Buck Bunny"}
        html = content.render(showing(written_block("Fog."), video, written_block("Tea.")), {})
        self.assertIn("Big Buck Bunny", html)
        self.assertEqual(content.teaser(html, 100), "Fog. Tea.")

        html = content.render(showing(video), {})
        self.assertEqual(content.teaser(html, 100), "Vimeo: Big Buck Bunny")

    def test_the_markdown_has_it(self):
        self.site.ai_bots = self.site.AIBots.SUPPORT
        self.site.save()
        post = self.published(excerpt="Fog")
        self.assertContains(self.get(f"/{post.address}.md"), 'description: "Fog"')


def written_block(text: str) -> dict:
    return {"type": "paragraph", "children": [{"type": "text", "text": text}]}


class WrittenTest(WritingCase):
    def change(self, entry: Post | Page, action: str, **details: str):
        entry.refresh_from_db()
        data = {"action": action, "revision": entry.revision, "version": details_version(entry)}
        return self.client.post(self.url("change", entry), data | details, follow=True)

    def test_readers_see_a_change_after_an_update(self):
        post = self.entry(author=self.sign_in(Membership.Role.AUTHOR), content=written("Text"))
        self.change(post, "publish", excerpt=" Two \r\n lines ")
        post.refresh_from_db()
        self.assertEqual((post.excerpt, post.public_excerpt), ("Two lines", "Two lines"))
        self.assertFalse(post.has_changes)

        self.change(post, "save", excerpt="Other")
        post.refresh_from_db()
        self.assertEqual((post.excerpt, post.public_excerpt), ("Other", "Two lines"))
        self.assertTrue(post.has_changes)

    def test_a_long_one_is_refused(self):
        post = self.entry(author=self.sign_in(Membership.Role.AUTHOR))
        self.assertContains(self.change(post, "save", excerpt="x" * 301), "at most 300 characters")

    def test_somebody_elses_change_is_not_overwritten(self):
        post = self.entry(author=self.sign_in(Membership.Role.AUTHOR))
        shown = details_version(post)
        post.excerpt = "Other"
        self.assertNotEqual(details_version(post), shown)

    def test_notes_and_photos_have_none(self):
        # The lists show them whole.
        for kind, has_field in (("article", True), ("note", False), ("photo", False)):
            with self.subTest(kind=kind):
                form = DetailsForm(entry=self.entry(kind=kind), may_publish=True)
                self.assertEqual("excerpt" in form.fields, has_field)
        self.assertIn("excerpt", DetailsForm(entry=Page(site=self.site), may_publish=True).fields)

    def test_the_editor_learns_the_automatic_one(self):
        post = self.entry(author=self.sign_in(Membership.Role.AUTHOR))
        answer = self.save(post, content=written("Fog " * 99)).json()
        self.assertLessEqual(len(answer["excerpt"]), 120)
        answer = self.save(post, content=written("Fog"), revision=2).json()
        self.assertEqual(answer["excerpt"], "Fog")
        response = self.client.get(self.url("edit", post))
        self.assertEqual(response.context["data"]["excerpt"], "Fog")
