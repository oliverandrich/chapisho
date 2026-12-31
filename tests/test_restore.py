# SPDX-License-Identifier: AGPL-3.0-or-later
"""The way back to a version, and to the text that readers see."""

from typing import cast

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from chapisho.forms import details_version
from chapisho.models import Entry, Page, Post, Tag
from chapisho.versions import replace_text, versions
from tests.test_history import HistoryCase
from tests.test_writing import Role, written
from tests.utils import image_file, stored_image


class RestoreCase(HistoryCase):
    def fresh(self, entry: Entry) -> Post:
        return cast(Post, type(entry).objects.all().with_drafts().get(pk=entry.pk))

    def restore(self, entry, version):
        return self.client.post(self.version_url(entry, version, "restore_version"), follow=True)


class RestoreTest(RestoreCase):
    def test_the_text_returns_to_the_working_copy(self):
        post, published, _draft = self.two_versions(self.sign_in(Role.AUTHOR))
        before = self.fresh(post)
        response = self.restore(post, published)
        self.assertRedirects(response, self.url("edit", post))
        self.assertEqual(self.data(response)["content"], written("Text"))

        after = self.fresh(post)
        self.assertEqual((after.draft.title, after.draft.content), ("Hello", written("Text")))
        # A tab with the older state gets a conflict.
        self.assertEqual(after.draft.revision, before.draft.revision + 1)

    def test_readers_and_the_circumstances_stay(self):
        post, _published, draft = self.two_versions(self.sign_in(Role.AUTHOR))
        before = self.fresh(post)
        self.restore(post, draft)
        after = self.fresh(post)
        self.assertEqual(after.draft.title, "Second")
        for name in ("status", "slug", "published_at", "title", "content"):
            self.assertEqual(getattr(after, name), getattr(before, name), name)
        self.assertTrue(after.has_changes)

    def test_the_present_text_becomes_a_version_first(self):
        post, published, _draft = self.two_versions(self.sign_in(Role.AUTHOR))
        self.assertNotIn("Third", self.titles(post))
        self.restore(post, published)
        self.assertEqual(self.titles(post)[0], "Third")

        # So the way back has a way back.
        self.restore(post, versions(post)[0])
        self.assertEqual(self.fresh(post).draft.title, "Third")

    def test_the_details_wait_in_the_form(self):
        post = self.draft(self.sign_in(Role.AUTHOR))
        old = {"tags": "Sea, Sun", "share_title": "Look", "reference": "https://bob.example/"}
        self.act(post, "publish", slug="hello", **old)
        self.act(post, "publish", slug="hello", tags="Tea")
        version = versions(post)[1]

        form = self.restore(post, version).context["form"]
        self.assertEqual(form["tags"].value(), "Sea, Sun")
        self.assertEqual(form["share_title"].value(), "Look")
        self.assertEqual(form["reference"].value(), "https://bob.example/")
        self.assertEqual(form["slug"].value(), "hello")

        # Readers would see saved ones at once.
        after = self.fresh(post)
        self.assertEqual([tag.name for tag in after.tags.all()], ["Tea"])
        self.assertEqual(after.share_title, "")

    def test_tags_that_changed_since(self):
        post = self.draft(self.sign_in(Role.AUTHOR))
        self.act(post, "publish", slug="hello", tags="Sea, Sun")
        self.act(post, "publish", slug="hello")
        version = versions(post)[1]

        Tag.objects.filter(name="Sun").update(name="Sunshine")
        form = self.restore(post, version).context["form"]
        self.assertEqual(form["tags"].value(), "Sea, Sunshine")

        # A deleted one keeps the name of the version, and the renamed one its present name.
        Tag.objects.filter(name="Sea").delete()
        form = self.restore(post, version).context["form"]
        self.assertEqual(form["tags"].value(), "Sea, Sunshine")

    def test_the_present_preview_image_stays_if_the_older_is_gone(self):
        author = self.sign_in(Role.AUTHOR)
        post = self.old(author)
        image = stored_image(self.site, author, image_file())
        Post.objects.filter(pk=post.pk).update(card_image=image)
        self.save(post, title="New")
        Post.objects.filter(pk=post.pk).update(card_image=None)
        version = versions(post)[0]
        form = self.restore(post, version).context["form"]
        self.assertEqual(form["card_image"].value(), image.pk)

        present = stored_image(self.site, author, image_file(red=200))
        Post.objects.filter(pk=post.pk).update(card_image=present)
        image.delete()
        response = self.client.get(self.url("edit", post))
        self.assertEqual(response.context["form"]["card_image"].value(), present.pk)
        self.assertContains(response, "Its preview image is not available")

    def test_the_details_wait_until_somebody_saves_them(self):
        post = self.draft(self.sign_in(Role.AUTHOR))
        self.act(post, "publish", slug="hello", tags="Sea")
        self.act(post, "publish", slug="hello", tags="Tea")
        notice = "older version"
        self.assertContains(self.restore(post, versions(post)[1]), notice)

        # Also after the person left the editor, and after the text saved itself.
        self.save(self.fresh(post), title="More")
        response = self.client.get(self.url("edit", post))
        self.assertContains(response, notice)
        self.assertEqual(response.context["form"]["tags"].value(), "Sea")

        # From then on, the saved ones count.
        self.act(self.fresh(post), "publish", slug="hello", tags="Tea, Sea")
        response = self.client.get(self.url("edit", post))
        self.assertNotContains(response, notice)
        self.assertEqual(response.context["form"]["tags"].value(), "Sea, Tea")

    def test_a_tab_from_before_does_not_drop_the_details(self):
        post = self.draft(self.sign_in(Role.AUTHOR))
        self.act(post, "publish", slug="hello", tags="Sea")
        self.act(post, "publish", slug="hello", tags="Tea")
        before = details_version(self.fresh(post))
        self.restore(post, versions(post)[1])
        self.assertNotEqual(details_version(self.fresh(post)), before)

    def test_an_image_of_the_text_is_locked(self):
        author = self.sign_in(Role.AUTHOR)
        post = self.old(author)
        image = stored_image(self.site, author, image_file())
        block = {"type": "image", "image": image.pk}
        content = {"root": {"type": "root", "children": [block]}}
        text = {"title": "", "excerpt": "", "cover": {}, "content": content}
        with CaptureQueriesContext(connection) as queries:
            replace_text(self.fresh(post), text, author.pk)

        # media.delete_images() waits for it.
        locks = [query["sql"] for query in queries if "FOR NO KEY UPDATE" in query["sql"]]
        self.assertTrue(any("chapisho_image" in sql for sql in locks))

    def test_a_page_has_no_tags(self):
        self.sign_in(Role.EDITOR)
        page = self.old(model=Page, share_title="Look")
        self.save(page, title="New")
        form = self.restore(page, versions(page)[0]).context["form"]
        self.assertEqual(form["share_title"].value(), "Look")
        self.assertEqual(self.fresh(page).draft.title, "Hello")

    def test_who_may_restore(self):
        post, published, _draft = self.two_versions(self.sign_in(Role.AUTHOR))
        url = self.version_url(post, published, "restore_version")
        self.assertEqual(self.client.get(url).status_code, 405)
        self.sign_in(Role.CONTRIBUTOR)
        self.assertIn(self.client.post(url).status_code, {403, 404})
        self.assertEqual(self.fresh(post).draft.title, "Third")

    def test_the_present_state_needs_no_restoration(self):
        post = self.draft(self.sign_in(Role.AUTHOR))
        self.act(post, "publish", slug="hello")
        (version,) = versions(post)
        url = self.version_url(post, version, "restore_version")
        self.assertNotContains(self.client.get(self.version_url(post, version)), url)
        self.save(self.fresh(post), title="New")
        self.assertContains(self.client.get(self.version_url(post, version)), url)


class DiscardTest(RestoreCase):
    def discard_url(self, entry: Entry) -> str:
        kind = entry._meta.model_name
        return reverse(f"discard_{kind}", args=[entry.site.slug, entry.pk])

    def test_the_text_of_the_readers_returns(self):
        post, _published, _draft = self.two_versions(self.sign_in(Role.AUTHOR))
        url = self.discard_url(post)
        self.assertContains(self.client.get(self.url("versions", post)), url)
        self.assertRedirects(self.client.post(url), self.url("edit", post))

        after = self.fresh(post)
        self.assertEqual((after.draft.title, after.has_changes), ("Hello", False))
        self.assertEqual(self.titles(post)[0], "Third")
        self.assertNotContains(self.client.get(self.url("versions", post)), url)

    def test_the_details_of_a_version_are_discarded_too(self):
        post = self.draft(self.sign_in(Role.AUTHOR))
        self.act(post, "publish", slug="hello", tags="Sea")
        self.act(post, "publish", slug="hello", tags="Tea")
        self.restore(post, versions(post)[1])
        url = self.discard_url(post)
        self.assertContains(self.client.get(self.url("versions", post)), url)
        self.client.post(url)
        form = self.client.get(self.url("edit", post)).context["form"]
        self.assertEqual(form["tags"].value(), "Tea")

    def test_a_draft_has_no_such_text(self):
        post = self.old(self.sign_in(Role.AUTHOR))
        self.assertNotContains(self.client.get(self.url("versions", post)), self.discard_url(post))
        self.assertEqual(self.client.post(self.discard_url(post)).status_code, 302)
        self.assertEqual(self.fresh(post).draft.title, "Hello")
        self.assertEqual(self.titles(post), [])
