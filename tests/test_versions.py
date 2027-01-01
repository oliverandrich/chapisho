# SPDX-License-Identifier: AGPL-3.0-or-later
"""The versions of posts and pages: when one is recorded, what it holds and when it goes."""

from datetime import timedelta
from typing import cast

from django.db.models import F
from django.utils import timezone
from reversion.models import Revision

from tests.entries import update_draft
from chapisho import tasks
from chapisho.models import EntryVersion, Page, Post, Tag, User
from chapisho.versions import about, present_tag_names, record_before_change, versions
from tests.test_publishing import PublishingCase
from tests.test_writing import Role, written

Reason = EntryVersion.Reason


class VersionCase(PublishingCase):
    def old(self, author: User | None = None, **fields) -> Post | Page:
        """A draft from an hour ago."""

        entry = self.draft(author, **fields)
        self.age(entry, timedelta(hours=1))
        return entry

    def age(self, entry: Post | Page, by: timedelta) -> None:
        """Move the entry and its versions into the past."""

        then = timezone.now() - by
        type(entry).everything.filter(pk=entry.pk).update(created_at=then)
        update_draft(entry, updated_at=then)
        EntryVersion.objects.update(recorded_at=then)
        Revision.objects.update(date_created=F("date_created") - by)
        entry.refresh_from_db()

    def titles(self, entry: Post | Page) -> list[str]:
        """The titles of the versions, the newest one first."""

        return [version.field_dict["title"] for version in versions(entry)]

    def reasons(self, entry: Post | Page) -> list[str]:
        return [about(version).reason for version in versions(entry)]


class WritingVersionTest(VersionCase):
    def test_saving_keeps_the_state_it_overwrites(self):
        post = self.old(self.sign_in(Role.AUTHOR), draft__excerpt="Short")
        written_at = post.draft.updated_at
        self.save(post, title="New", content=written("New"))

        (version,) = versions(post)
        held = version.field_dict
        self.assertEqual((held["title"], held["excerpt"]), ("Hello", "Short"))
        self.assertEqual(held["content"], written("Text"))
        self.assertEqual(version.revision.date_created, written_at)
        self.assertEqual(about(version).reason, Reason.WRITING)

    def test_five_minutes_pass_between_two_versions(self):
        post = self.old(self.sign_in(Role.AUTHOR))
        for title in ("One", "Two", "Three"):
            self.save(post, title=title)
            post.refresh_from_db()
        self.assertEqual(self.titles(post), ["Hello"])

        self.age(post, timedelta(minutes=4))
        self.save(post, title="Four")
        self.assertEqual(self.titles(post), ["Hello"])

        self.age(post, timedelta(minutes=6))
        self.save(post, title="Five")
        self.assertEqual(self.titles(post), ["Four", "Hello"])

    def test_the_first_words_of_a_new_entry_are_no_version(self):
        post = self.draft(self.sign_in(Role.AUTHOR))
        self.save(post, title="Hel")
        self.assertEqual(self.titles(post), [])

    def test_an_entry_nobody_wrote_in_has_no_version(self):
        post = self.old(self.sign_in(Role.AUTHOR), draft__revision=0)
        self.save(post, title="First")
        self.assertEqual(self.titles(post), [])

    def test_an_unchanged_state_is_recorded_once(self):
        post = self.old(self.sign_in(Role.AUTHOR))
        self.save(post, title="New")
        post.refresh_from_db()
        self.save(post, title="Hello", content=written("Text"))
        self.age(post, timedelta(hours=1))
        self.save(post, title="Newer")
        self.assertEqual(self.titles(post), ["Hello"])

    def test_the_first_words_after_a_break_are_no_version(self):
        post = self.draft(self.sign_in(Role.AUTHOR))
        self.act(post, "publish")
        self.age(post, timedelta(hours=1))
        for title in ("N", "New par", "New paragraph"):
            self.save(post, title=title)
            post.refresh_from_db()
        self.assertEqual(self.titles(post), ["Hello"])

    def test_a_version_names_the_person_who_wrote_it(self):
        author = self.sign_in(Role.AUTHOR)
        post = self.old(author)
        self.save(post, title="By the author")
        self.age(post, timedelta(hours=1))

        self.sign_in(Role.EDITOR)
        self.save(post, title="By the editor")
        newest = versions(post)[0]
        self.assertEqual(newest.field_dict["title"], "By the author")
        self.assertEqual(newest.revision.user, author)

    def test_pages_have_versions_too(self):
        self.sign_in(Role.EDITOR)
        page = self.old(model=Page)
        post = self.old()
        self.save(page, title="New")
        self.assertEqual((self.titles(page), self.titles(post)), (["Hello"], []))


class DetailsVersionTest(VersionCase):
    def test_a_version_holds_the_details_and_the_names_of_the_tags(self):
        post = self.old(self.sign_in(Role.AUTHOR))
        details = {"reference": "https://bob.example/", "share_title": "Look", "tags": "Sea, Sun"}
        self.act(post, "save", **details)
        self.age(post, timedelta(hours=1))
        self.act(post, "save")
        Tag.objects.all().delete()

        held = versions(post)[0]
        self.assertEqual(held.field_dict["reference"], "https://bob.example/")
        self.assertEqual(held.field_dict["share_title"], "Look")
        self.assertEqual(about(held).tag_names, ["Sea", "Sun"])

    def test_other_tags_alone_make_a_new_version(self):
        post = self.old(self.sign_in(Role.AUTHOR))
        self.act(post, "save", tags="Sea")
        self.age(post, timedelta(hours=1))
        self.act(post, "save", tags="Sun")

        found = [about(version).tag_names for version in versions(post)]
        self.assertEqual(found, [["Sea"], []])


class PublishedVersionTest(VersionCase):
    def test_every_publication_is_a_version(self):
        post = self.draft(self.sign_in(Role.AUTHOR))
        self.act(post, "publish")
        for title in ("Two", "Three"):
            post.refresh_from_db()
            self.save(post, title=title)
            self.act(post, "publish", slug="hello")

        self.assertEqual(self.titles(post), ["Three", "Two", "Hello"])
        self.assertEqual(set(self.reasons(post)), {Reason.PUBLISHED})

    def test_an_update_without_a_change_is_none(self):
        post = self.draft(self.sign_in(Role.AUTHOR))
        self.act(post, "publish")
        self.act(post, "publish", slug="hello")
        self.assertEqual(self.reasons(post), [Reason.PUBLISHED])

    def test_a_recorded_draft_becomes_a_published_version_too(self):
        post = self.old(self.sign_in(Role.AUTHOR))
        self.save(post, title="New")
        post.refresh_from_db()
        self.save(post, title="Hello", content=written("Text"))
        self.act(post, "publish")
        self.assertEqual(self.reasons(post), [Reason.PUBLISHED, Reason.WRITING])

    def test_new_details_are_part_of_the_next_publication(self):
        post = self.draft(self.sign_in(Role.AUTHOR))
        self.act(post, "publish", tags="Sea")
        self.act(post, "save", slug="hello", tags="Sun")
        self.assertEqual([about(version).tag_names for version in versions(post)], [["Sea"]])

        self.act(post, "publish", slug="hello", tags="Sun")
        found = [about(version) for version in versions(post)]
        self.assertEqual([meta.tag_names for meta in found], [["Sun"], ["Sea"]])
        self.assertEqual({meta.reason for meta in found}, {Reason.PUBLISHED})

    def test_a_version_of_a_draft_has_its_tags(self):
        post = self.draft(self.sign_in(Role.AUTHOR))
        self.act(post, "publish", slug="hello", tags="Sea")
        self.act(post, "save", slug="hello", tags="Sun")
        post.refresh_from_db()
        record_before_change(post, at_once=True)

        self.assertEqual(about(versions(post)[0]).tag_names, ["Sun"])
        self.assertEqual(present_tag_names(versions(post)[0]), ["Sun"])

    def test_the_state_readers_saw_before_there_were_versions(self):
        post = self.published(self.sign_in(Role.AUTHOR))
        self.age(post, timedelta(days=90))
        self.save(post, title="New")
        self.assertEqual(self.reasons(post), [Reason.PUBLISHED])

    def test_an_update_keeps_the_details_it_replaces(self):
        post = self.published(self.sign_in(Role.AUTHOR))
        cast(Post, post).set_tags(["Sea"])
        self.act(post, "publish", slug="hello", tags="Sun")
        found = [about(version).tag_names for version in versions(post)]
        self.assertEqual(found, [["Sun"], ["Sea"]])

    def test_an_update_keeps_the_text_readers_saw_before_there_were_versions(self):
        post = self.published(self.sign_in(Role.AUTHOR))
        seen_at = post.updated_at
        update_draft(post, title="Unpublished")
        self.age(post, timedelta(hours=1))
        self.save(post, title="New", content=written("New"))
        self.act(post, "publish", slug="hello")

        self.assertEqual(self.titles(post), ["New", "Hello", "Unpublished"])
        seen = versions(post)[1]
        self.assertEqual(about(seen).reason, Reason.PUBLISHED)
        self.assertEqual(seen.field_dict["content"], written("Text"))
        self.assertEqual(seen.revision.date_created, seen_at)
        # Somebody else may have written it.
        self.assertIsNone(seen.revision.user)


class CleanupTest(VersionCase):
    def test_versions_of_drafts_expire_and_published_ones_stay(self):
        post = self.draft(self.sign_in(Role.AUTHOR))
        self.act(post, "publish")
        self.age(post, timedelta(hours=1))
        post.refresh_from_db()
        self.save(post, title="Draft")
        self.age(post, timedelta(hours=1))
        self.save(post, title="Newer")
        self.assertEqual(self.titles(post), ["Draft", "Hello"])

        self.age(post, timedelta(days=29))
        tasks.prune_versions.call()
        self.assertEqual(self.titles(post), ["Draft", "Hello"])

        self.age(post, timedelta(days=31))
        tasks.prune_versions.call()
        self.assertEqual(self.titles(post), ["Hello"])

    def test_an_old_text_is_kept_for_a_month_after_it_was_overwritten(self):
        post = self.draft(self.sign_in(Role.AUTHOR))
        self.age(post, timedelta(days=90))
        self.save(post, title="New")
        tasks.prune_versions.call()
        self.assertEqual(self.titles(post), ["Hello"])

    def test_an_entry_takes_its_versions_along(self):
        user = self.sign_in(Role.AUTHOR)
        gone, kept = self.draft(user), self.draft(user)
        for post in (gone, kept):
            self.act(post, "publish")
        gone.delete()
        self.assertEqual(Revision.objects.count(), 1)
        self.assertEqual(self.titles(kept), ["Hello"])

    def test_a_site_does_so_too(self):
        self.act(self.draft(self.sign_in(Role.AUTHOR)), "publish")
        self.assertTrue(Revision.objects.exists())

        self.site.delete()
        self.assertFalse(Revision.objects.exists())
        self.assertFalse(EntryVersion.objects.exists())
