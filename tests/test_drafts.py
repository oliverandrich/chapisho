# SPDX-License-Identifier: AGPL-3.0-or-later
"""Readers never see a draft, and the studio works with it."""

import re
from pathlib import Path
from typing import Any, cast

from django.conf import settings
from django.core.exceptions import ValidationError
from django.test import SimpleTestCase
from django.urls import reverse
from model_bakery import baker

from chapisho import sharing
from chapisho.models import SEARCH_FIELDS, Domain, Image, Page, PageDraft, Post, PostDraft, Site
from chapisho.rights import Role
from tests.entries import make_entry
from tests.test_media import showing
from tests.test_status_text import paragraph
from tests.test_writing import WritingCase

HOST = "ada.example"
DETAILS = {
    "slug": "unready",
    "share_title": "unready headline",
    "share_description": "unready description",
    "card_is_drawn": True,
}
DETAILS_OF_POSTS = {
    "reference": "https://unready.example/",
    "reference_title": "unready page",
    "mastodon_text": "unready status",
    "is_unlisted": True,
    "password": "unready password",
    "new_tags": ["unready tag"],
    "new_series": "unready series",
}


class DraftCase(WritingCase):
    def setUp(self):
        Domain.objects.create(site=self.site, host=HOST, is_primary=True)
        Site.objects.filter(pk=self.site.pk).update(
            shows_covers=True, shows_authors=True, ai_bots="support"
        )
        self.author = self.people[Role.AUTHOR]
        self.author.name, self.author.slug = "Ada", "ada"
        self.author.save()

    def text(self, word: str) -> dict[str, Any]:
        """A text that names the word wherever a text has a place for one."""

        images = [
            baker.make(Image, site=self.site, file=f"images/{word}{n}.jpg", width=4, height=3)
            for n in range(2)
        ]
        block = {"type": "image", "image": images[0].pk, "caption": f"{word} caption"}
        return {
            "title": f"{word} title",
            "excerpt": f"{word} excerpt",
            "content": showing(paragraph(f"{word} words"), block),
            "cover": {"image": images[1].pk, "caption": f"{word} cover"},
        }

    def changed(self, model: type[Post | Page] = Post, **fields: Any) -> Post | Page:
        """An entry whose readers see "readable", while its draft says "unready"."""

        text = {f"draft__{name}": value for name, value in self.text("readable").items()}
        entry = make_entry(
            model, site=self.site, author=self.author, draft__revision=1, **text, **fields
        )
        entry.publish()
        for name, value in (self.text("unready") | DETAILS).items():
            setattr(entry.draft, name, value)
        if isinstance(entry, Post):
            for name, value in DETAILS_OF_POSTS.items():
                setattr(entry.draft, name, value)
        entry.draft.save()
        return entry


class ReaderTest(DraftCase):
    def test_no_address_of_the_blog_shows_a_draft(self):
        posts: list[Any] = [self.changed(slug=kind, kind=kind) for kind in Post.Kind.values]
        for post in posts:
            post.set_tags(["Sea"])
            post.set_series("Walks")
            post.save()
        page = self.changed(Page, slug="about")
        # Their titles stand in lists that show no text.
        lists = [
            "/",
            "/archive/",
            "/series/walks/",
            "/tag/sea/",
            "/author/ada/",
            "/search/?q=readable",
        ]
        feeds = ["/feed.xml", "/feed.json", "/tag/sea/feed.xml", "/llms.txt"]
        entries = [f"/{entry.address}{end}" for entry in (*posts, page) for end in ("/", ".md")]
        for path in (*lists, *feeds, *entries):
            with self.subTest(path=path):
                response = self.client.get(path, headers={"host": HOST})
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "readable")
                self.assertNotContains(response, "unready")

        for path in ("/photos/", "/sitemap.xml", "/search/?q=unready"):
            with self.subTest(path=path):
                response = self.client.get(path, headers={"host": HOST})
                self.assertEqual(response.status_code, 200)
                self.assertNotContains(response, "unready title")
                self.assertNotContains(response, "images/unready")

    def test_the_card_of_a_link_shows_what_readers_see(self):
        post = self.changed(slug="fog")
        self.assertNotIn("unready", str(sharing.entry_card(self.site, post)))
        self.assertIn("unready", str(sharing.draft_card(self.site, post)))


class StudioTest(DraftCase):
    def test_the_studio_names_an_entry_by_its_draft(self):
        self.sign_in(Role.EDITOR)
        for model in (Post, Page):
            entry = self.changed(model, slug="fog")
            pages = [
                reverse(f"{entry._meta.model_name}s", args=["ada"]),
                self.url("edit", entry),
                self.url("versions", entry),
            ]
            for url in pages:
                with self.subTest(url=url):
                    response = self.client.get(url)
                    self.assertContains(response, "unready title")
                    self.assertNotContains(response, "readable title")

    def test_the_editor_holds_the_whole_draft(self):
        self.sign_in(Role.EDITOR)
        response = self.client.get(self.url("edit", self.changed(slug="fog")))
        for part in ("title", "excerpt", "words", "caption", "cover"):
            self.assertContains(response, f"unready {part}")
        self.assertNotContains(response, "readable")

    def test_the_cursor_starts_in_an_empty_title_alone(self):
        self.sign_in(Role.EDITOR)
        for title, count in (("", 1), ("Fog", 0)):
            with self.subTest(title=title):
                entry = make_entry(Post, site=self.site, draft__title=title)
                shown = self.client.get(self.url("edit", entry)).text
                self.assertEqual(shown.count(" autofocus"), count)

    def test_the_list_finds_the_words_of_the_draft(self):
        self.sign_in(Role.EDITOR)
        self.changed(slug="fog")
        url = reverse("posts", args=["ada"])
        self.assertContains(self.client.get(url, {"q": "unready"}), "unready title")
        self.assertNotContains(self.client.get(url, {"q": "readable"}), "unready title")


class TemplateTest(SimpleTestCase):
    def test_every_name_belongs_to_the_model(self):
        """Django shows nothing for a name that does not exist, so no other test may notice."""

        found = 0
        for path in (Path(settings.BASE_DIR) / "chapisho/templates/studio").glob("*.html"):
            for draft, name in re.findall(r"\bentry\.(draft\.)?(\w+)", path.read_text()):
                found += 1
                with self.subTest(path=path.name, name=draft + name):
                    self.assertTrue(hasattr(PostDraft if draft else Post, name))
        self.assertGreater(found, 30)


class PublishTest(DraftCase):
    def test_publishing_takes_text_and_details_over(self):
        post = self.changed(slug="fog")
        self.assertTrue(post.has_changes)
        post.publish()

        post = Post.objects.get()
        self.assertFalse(post.has_changes)
        for name, value in (DETAILS | DETAILS_OF_POSTS).items():
            if not name.startswith("new_"):
                self.assertEqual(getattr(post, name), value, name)
        self.assertEqual([tag.name for tag in post.tags.all()], ["unready tag"])
        assert post.series
        self.assertEqual(post.series.name, "unready series")
        self.assertEqual((post.draft.new_tags, post.draft.new_series), ([], ""))

    def test_every_detail_is_a_change(self):
        post = cast(Post, self.changed(slug="fog"))
        details = DETAILS | DETAILS_OF_POSTS
        # What the other page calls itself comes from there.
        del details["reference_title"]
        for name, value in details.items():
            with self.subTest(name=name):
                # A password counts only behind a link.
                post.is_unlisted = name == "password"
                post.reset_draft()
                self.assertFalse(post.has_changes)
                setattr(post.draft, name, value)
                self.assertTrue(post.has_changes)

    def test_a_refused_address_leaves_everything_as_it_was(self):
        make_entry(Page, site=self.site, slug="unready").publish()
        page = self.changed(Page, slug="fog")
        with self.assertRaises(ValidationError):
            page.publish()
        page.refresh_from_db()
        self.assertEqual((page.slug, page.title), ("fog", "readable title"))


class ModelTest(WritingCase):
    def test_the_models_agree_about_the_details(self):
        for model, drafts in ((Post, PostDraft), (Page, PageDraft)):
            of_draft = {field.attname for field in drafts._meta.concrete_fields}
            shared = {field.attname for field in model._meta.concrete_fields} & of_draft
            # The date of the draft is its own, and publish() knows about the others.
            own = {"updated_at", *SEARCH_FIELDS, "reference_title", "series_id"}
            self.assertEqual(shared - own, set(model.COPIED))

    def test_every_entry_has_a_draft(self):
        for model, drafts in ((Post, PostDraft), (Page, PageDraft)):
            with self.subTest(model.__name__):
                entry = model.objects.create(site=self.site)
                self.assertEqual(drafts.objects.get().entry, entry)
                self.assertEqual(entry.draft, drafts.objects.get())
                entry.save()
                self.assertEqual(drafts.objects.count(), 1)
                entry.delete()
                self.assertFalse(drafts.objects.exists())
