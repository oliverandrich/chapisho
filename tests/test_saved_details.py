# SPDX-License-Identifier: AGPL-3.0-or-later
"""The details of the panel save themselves, in the same request as the text."""

from typing import Any, cast

from django.contrib.auth.hashers import check_password
from django.db import connection
from django.test.utils import CaptureQueriesContext

from chapisho.models import Page, Post, Series, Tag
from tests.entries import make_entry
from tests.test_publishing import PublishingCase
from tests.test_writing import Role


class SavedDetailsTest(PublishingCase):
    def setUp(self):
        self.post = cast(Post, self.draft(self.sign_in(Role.AUTHOR)))

    def saved(self, status: int = 200, **fields: Any) -> dict[str, Any]:
        """Change these fields only, beside all others as they are."""

        self.post.refresh_from_db()
        form = self.client.get(self.url("edit", self.post)).context["form"]
        present = {name: form[name].value() or "" for name in form.fields}
        # A browser sends a checked box only.
        sent: dict[str, Any] = {
            name: value for name, value in (present | fields).items() if value is not False
        }
        response = self.save_details(self.post, **sent)
        self.assertEqual(response.status_code, status, response.content)
        self.post.refresh_from_db()
        return response.json()

    def test_the_details_come_with_the_text(self):
        before = self.post.draft.revision
        answer = self.saved(tags="Sea, Fog", share_title="Look", series="new", new_series="Walks")
        draft = self.post.draft
        self.assertEqual((draft.new_tags, draft.share_title), (["Sea", "Fog"], "Look"))
        self.assertEqual(draft.new_series, "Walks")
        self.assertEqual((answer["revision"], draft.revision), (before + 1, before + 1))
        self.assertEqual(answer["details"]["errors"], {})
        self.assertEqual(answer["details"]["series"]["name"], "Walks")
        self.assertFalse(Tag.objects.exists() or Series.objects.exists())

    def test_the_text_alone_leaves_the_details(self):
        self.saved(share_title="Look")
        response = self.save(self.post, title="Newer")
        self.assertNotIn("details", response.json())
        self.post.draft.refresh_from_db()
        self.assertEqual((self.post.draft.title, self.post.draft.share_title), ("Newer", "Look"))

    def test_a_refused_field_holds_back_neither_the_text_nor_the_others(self):
        self.saved(reference="https://bob.example/")
        answer = self.saved(reference="no address", slug="a b", share_title="Look")
        self.assertEqual(set(answer["details"]["errors"]), {"reference", "slug"})
        draft = self.post.draft
        self.assertEqual((draft.reference, draft.slug), ("https://bob.example/", ""))
        self.assertEqual(draft.share_title, "Look")

    def test_a_new_series_waits_for_its_name(self):
        answer = self.saved(series="new")
        self.assertEqual(answer["details"]["errors"], {})
        self.assertEqual(self.post.draft.new_series, "")
        answer = self.saved(series="new", new_series="x" * 101)
        self.assertEqual(set(answer["details"]["errors"]), {"new_series"})
        self.assertContains(self.act(self.post, "publish", series="new"), "needs a name")

    def test_a_taken_address_is_a_hint(self):
        make_entry(Page, site=self.site, slug=f"taken-{self.post.code}")
        answer = self.saved(slug="taken")
        self.assertIn("Another post or page", answer["details"]["errors"]["slug"])
        # Only the publication refuses it.
        self.assertEqual(self.post.draft.slug, "taken")
        self.assertContains(self.act(self.post, "publish", slug="taken"), "Another post or page")

    def test_a_password_is_stored_as_a_hash(self):
        answer = self.saved(visibility="unlisted", password="fog")
        self.assertTrue(check_password("fog", self.post.draft.password))
        self.assertTrue(answer["details"]["has_password"])
        self.assertEqual(answer["details"]["ending"], self.post.secret)

        # Without a new one it stays, until somebody removes it.
        stored = self.post.draft.password
        self.saved(share_title="Look")
        self.assertEqual(self.post.draft.password, stored)
        answer = self.saved(removes_password="on")
        self.assertEqual((self.post.draft.password, answer["details"]["has_password"]), ("", False))

    def test_a_password_survives_a_short_change_of_the_visibility(self):
        self.saved(visibility="unlisted", password="fog")
        self.saved(visibility="public")
        self.saved(visibility="unlisted")
        self.assertTrue(check_password("fog", self.post.draft.password))

        # A public post has none.
        self.act(self.post, "publish", visibility="public")
        self.post.refresh_from_db()
        self.assertEqual((self.post.password, self.post.draft.password), ("", ""))
        self.assertFalse(self.post.has_changes)
        self.saved(visibility="unlisted", password="fog")
        self.saved(visibility="public")
        self.assertFalse(self.post.has_changes)

    def test_a_repeated_request_is_no_conflict(self):
        """The browser sends the same state again after a lost answer."""

        details: dict[str, Any] = {"visibility": "unlisted", "password": "fog", "tags": "Sea"}
        opened = self.post.draft.revision
        self.assertEqual(self.save_details(self.post, **details).status_code, 200)
        again = self.save_details(self.post, revision=opened, **details)
        self.assertEqual((again.status_code, again.json()["revision"]), (200, opened + 1))

        other = self.save_details(self.post, revision=opened, **(details | {"tags": "Fog"}))
        self.assertEqual(other.status_code, 409)
        self.post.refresh_from_db()
        self.assertEqual(self.post.draft.new_tags, ["Sea"])

    def test_an_untouched_choice_for_mastodon_stays_open(self):
        self.saved(share_title="Look")
        self.assertIsNone(self.post.draft.shares_on_mastodon)

    def test_the_answer_names_unpublished_changes(self):
        self.assertNotIn("Unpublished changes", self.saved(share_title="One")["state"])
        self.act(self.post, "publish", share_title="One")
        self.assertIn("Unpublished changes", self.saved(share_title="Two")["state"])
        self.assertNotIn("Unpublished changes", self.saved(share_title="One")["state"])

    def test_details_that_nobody_can_read_are_refused(self):
        for details in (3, ["a"], None):
            with self.subTest(details=details):
                response = self.save(self.post, title="x", details=details)
                self.assertEqual(response.status_code, 400 if details else 200)

    def test_the_site_is_locked_before_the_entry(self):
        # The other order could make two requests wait for each other.
        with CaptureQueriesContext(connection) as queries:
            self.save_details(self.post, tags="Sea")
        locks = [query["sql"] for query in queries if " UPDATE" in query["sql"]]
        self.assertIn('FROM "chapisho_site"', locks[0])
        self.assertIn('FROM "chapisho_post"', locks[1])

    def test_the_panel_has_no_button_to_save(self):
        self.assertNotContains(self.client.get(self.url("edit", self.post)), 'value="save"')
        response = self.client.post(self.url("change", self.post), {"action": "save"})
        self.assertEqual(response.status_code, 400)
