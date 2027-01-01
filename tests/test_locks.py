# SPDX-License-Identifier: AGPL-3.0-or-later
"""Only one window edits an entry at a time."""

from datetime import timedelta
from typing import Any

from django.urls import reverse
from django.utils import timezone

from chapisho.models import Entry, Page, Post, User
from chapisho.versions import versions
from tests.entries import update_draft
from tests.test_publishing import PublishingCase
from tests.test_writing import Role


class LockCase(PublishingCase):
    def setUp(self):
        self.author = self.sign_in(Role.AUTHOR)
        self.post = self.draft(self.author)

    def lock(self, entry: Entry | None = None, window: str = "one", **fields: Any):
        entry = entry or self.post
        data = {"window": window, "revision": entry.draft.revision} | fields
        return self.client.post(self.url("lock", entry), data)

    def held(self, by: User | None, window: str = "other", minutes: float = 0) -> None:
        then = timezone.now() - timedelta(minutes=minutes)
        update_draft(self.post, held_by=by, window=window, held_since=then, seen_at=then)
        self.post.refresh_from_db()

    def holder(self) -> str:
        self.post.draft.refresh_from_db()
        return self.post.draft.window


class LockTest(LockCase):
    def test_one_window_holds_an_entry(self):
        self.assertEqual(self.lock().status_code, 200)
        self.assertEqual(self.lock().status_code, 200)
        refused = self.lock(window="two")
        self.assertEqual(refused.status_code, 423)
        self.assertIn("another window", refused.json()["message"])
        self.assertEqual(self.holder(), "one")

    def test_a_window_that_closes_frees_its_entry_alone(self):
        self.lock()
        self.lock(window="two", leaves="1")
        self.assertEqual(self.holder(), "one")
        self.lock(leaves="1")
        self.assertEqual(self.holder(), "")
        self.assertEqual(self.lock(window="two").status_code, 200)

    def test_a_reload_goes_on_with_the_lock(self):
        self.lock()
        since = type(self.post.draft).objects.get(pk=self.post.pk).held_since
        self.assertEqual(self.lock(window="two", former="one").status_code, 200)
        # The request of the page that closed may arrive later.
        self.lock(window="one", leaves="1")
        self.assertEqual(self.holder(), "two")
        self.assertEqual(self.post.draft.held_since, since)

    def test_an_entry_is_free_after_two_minutes_without_a_sign(self):
        self.held(self.people[Role.EDITOR], minutes=1.9)
        self.assertEqual(self.lock().status_code, 423)
        self.held(self.people[Role.EDITOR], minutes=2.1)
        self.assertEqual(self.lock().status_code, 200)

    def test_a_window_with_an_older_text_gets_no_lock(self):
        # Such as on a computer that slept while somebody else wrote.
        answer = self.lock(revision=self.post.draft.revision - 1)
        self.assertEqual(answer.status_code, 409)
        self.assertEqual(self.holder(), "")

    def test_a_save_of_the_holder_may_be_on_its_way(self):
        self.lock()
        update_draft(self.post, revision=self.post.draft.revision + 1)
        self.assertEqual(self.lock().status_code, 200)

    def test_a_window_needs_a_name(self):
        for window in ("", "x" * 33, "a\0b"):
            with self.subTest(window=window):
                self.assertEqual(self.lock(window=window).status_code, 400)

    def test_only_those_who_may_edit_take_the_lock(self):
        self.sign_in(Role.CONTRIBUTOR)
        self.assertIn(self.lock().status_code, (403, 404))
        self.assertEqual(self.client.get(self.url("lock", self.post)).status_code, 405)


class LockedEntryTest(LockCase):
    """What another window may not do meanwhile."""

    def test_nobody_else_saves(self):
        self.held(self.author)
        before = self.post.draft.title
        self.assertEqual(self.save(self.post, window="one").status_code, 423)
        self.assertEqual(self.save(self.post).status_code, 423)
        self.post.refresh_from_db()
        self.assertEqual(self.post.draft.title, before)
        self.assertEqual(self.save(self.post, window="other").status_code, 200)

    def test_a_closing_window_may_save_after_it_freed_the_entry(self):
        self.lock()
        self.lock(leaves="1")
        self.assertEqual(self.save(self.post, window="one").status_code, 200)
        self.assertEqual(self.holder(), "")

    def test_nobody_else_publishes_or_deletes(self):
        for action in ("publish", "trash"):
            with self.subTest(action=action):
                self.held(self.author)
                response = self.act(self.post, action, window="one")
                self.assertRedirects(response, self.url("locked", self.post))
                self.post.refresh_from_db()
                self.assertEqual((self.post.status, self.post.trashed_at), ("draft", None))

        self.act(self.post, "publish", window="other")
        self.post.refresh_from_db()
        self.assertEqual(self.post.status, "published")

    def test_the_trash_frees_the_entry(self):
        self.held(self.author)
        self.act(self.post, "trash", window="other")
        data = {"action": "restore", "selected": [f"post-{self.post.pk}"]}
        self.client.post(reverse("change_trash", args=["ada"]), data)
        self.assertEqual(self.holder(), "")
        self.assertEqual(list(Post.objects.all()), [self.post])

    def test_no_version_replaces_the_text(self):
        self.act(self.post, "publish")
        self.post.refresh_from_db()
        self.save(self.post, title="Newer")
        self.held(self.author)
        [version] = versions(self.post)
        kind, site = "post", self.site.slug
        for url in (
            reverse(f"restore_version_{kind}", args=[site, self.post.pk, version.pk]),
            self.url("discard", self.post),
        ):
            with self.subTest(url=url):
                self.assertRedirects(self.client.post(url), self.url("locked", self.post))
                self.post.refresh_from_db()
                self.assertEqual(self.post.draft.title, "Newer")

    def test_the_list_leaves_it_out_and_names_it(self):
        free = self.draft(self.author, draft__title="Free")
        self.held(self.people[Role.EDITOR])
        data = {"action": "trash", "selected": [self.post.pk, free.pk]}
        response = self.client.post(reverse("change_posts", args=["ada"]), data, follow=True)
        self.assertContains(response, "“Hello” is open in an editor")
        self.assertEqual(list(Post.objects.all()), [self.post])


class LockedPageTest(LockCase):
    def page(self):
        return self.client.get(self.url("edit", self.post))

    def test_it_replaces_the_editor_of_somebody_else(self):
        editor = self.people[Role.EDITOR]
        User.objects.filter(pk=editor.pk).update(name="Eve")
        self.held(editor)
        page = self.page()
        self.assertTemplateNotUsed(page, "studio/editor.html")
        self.assertContains(page, "Eve has been editing this")
        self.assertContains(page, "Text")
        self.assertNotContains(page, "Continue here")

        self.held(editor, minutes=3)
        self.assertTemplateUsed(self.page(), "studio/editor.html")
        self.assertContains(self.client.get(self.url("locked", self.post)), "free now")

    def test_it_tells_a_login_to_editors_alone(self):
        editor = self.people[Role.EDITOR]
        self.held(editor)
        page = self.page()
        self.assertContains(page, "somebody has been editing this")
        self.assertNotContains(page, editor.get_username())
        self.sign_in(Role.ADMIN)
        self.assertContains(self.page(), f"{editor.get_username()} has been editing this")

    def test_a_window_of_ones_own_can_be_replaced(self):
        self.held(self.author)
        page = self.client.get(self.url("locked", self.post))
        self.assertContains(page, "you have been editing this in another window")
        self.assertContains(page, "Continue here")

        response = self.client.post(self.url("take", self.post))
        self.assertRedirects(response, self.url("edit", self.post), fetch_redirect_response=False)
        # The editor gets the name under which the entry is held now.
        data = self.data(self.page())
        self.assertEqual(data["former"], self.holder())
        self.assertNotIn(data["former"], ("", "other"))
        self.assertEqual(self.save(self.post, window="other").status_code, 423)
        self.assertEqual(self.lock(window="new", former=data["former"]).status_code, 200)
        self.assertEqual(self.data(self.page())["former"], "")

    def test_the_replaced_state_becomes_a_version(self):
        self.save(self.post, title="First")
        self.held(self.author)
        self.client.post(self.url("take", self.post))
        self.assertEqual([each.field_dict["title"] for each in versions(self.post)], ["First"])

    def test_only_editors_replace_the_window_of_somebody_else(self):
        self.held(self.people[Role.ADMIN])
        self.assertEqual(self.client.post(self.url("take", self.post)).status_code, 403)
        self.assertEqual(self.holder(), "other")

        self.sign_in(Role.EDITOR)
        self.assertContains(self.page(), "Continue here")
        self.client.post(self.url("take", self.post))
        self.assertNotEqual(self.holder(), "other")
        self.assertEqual(self.post.draft.held_by, self.people[Role.EDITOR])

    def test_pages_have_it_too(self):
        self.sign_in(Role.EDITOR)
        page = self.draft(model=Page)
        self.assertEqual(self.lock(page).status_code, 200)
        self.assertEqual(self.lock(page, window="two").status_code, 423)
        self.assertContains(self.client.get(self.url("locked", page)), "Text")
