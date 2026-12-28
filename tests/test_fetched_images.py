# SPDX-License-Identifier: AGPL-3.0-or-later
"""Images that the server fetched from other sites. They belong to a block, not to the media."""

from datetime import timedelta
from importlib import import_module
from typing import Any
from unittest import mock

from django.apps import apps
from django.db import connection
from django.urls import reverse
from django.utils import timezone

from chapisho import images, tasks, versions
from chapisho.models import EntryVersion, Image, Page, Post
from chapisho.rights import Access
from tests.test_media import showing
from tests.test_writing import Role, WritingCase, written
from tests.utils import image_file


class FetchedCase(WritingCase):
    def setUp(self):
        super().setUp()
        self.user = self.sign_in(Role.EDITOR)
        self.access = Access(self.site, self.user.pk, Role.EDITOR)

    def store(self, red: int = 0, name: str = "a.jpg", **options: Any) -> Image:
        file = image_file(red=red)
        file.name = name
        return images.store(self.access, file, **options)

    def fetched(self, red: int = 0) -> Image:
        return self.store(red, is_fetched=True)


class MediaTest(FetchedCase):
    def names(self, view: str) -> set[str]:
        response = self.client.get(reverse(view, args=["ada"]))
        return {row["image"].name for row in response.context["rows"]}

    def test_only_uploads_are_listed(self):
        self.store(red=10, name="mine.jpg")
        self.fetched(red=20)
        for view in ("media", "choose_images"):
            with self.subTest(view):
                self.assertEqual(self.names(view), {"mine.jpg"})
                response = self.client.get(reverse(view, args=["ada"]))
                # The number beside "All".
                self.assertEqual(response.context["folder_row"][0][2], 1)

    def test_an_upload_makes_the_same_image_visible(self):
        image = self.fetched()
        old = timezone.now() - timedelta(days=9)
        Image.objects.update(created_at=old, unused_since=old)
        self.assertEqual(self.store(name="mine.jpg"), image)

        image.refresh_from_db()
        self.assertFalse(image.is_fetched)
        self.assertEqual((image.name, image.unused_since), ("mine.jpg", None))
        # It stands where a new upload does.
        self.assertGreater(image.created_at, old + timedelta(days=8))
        self.assertEqual(self.names("media"), {"mine.jpg"})

    def test_an_uploaded_image_stays_visible(self):
        image = self.store(name="mine.jpg")
        self.assertEqual(self.fetched(), image)
        self.assertEqual(self.names("media"), {"mine.jpg"})


class PruneTest(FetchedCase):
    def prune(self, *, days: int = 0) -> None:
        with mock.patch.object(timezone, "now", return_value=timezone.now() + timedelta(days=days)):
            tasks.prune_fetched_images.func()

    def test_an_unused_one_goes_a_day_later(self):
        image, upload = self.fetched(red=10), self.store(red=20)
        self.prune()
        self.assertEqual(Image.objects.count(), 2)

        with self.captureOnCommitCallbacks(execute=True):
            self.prune(days=1)
        self.assertEqual(Image.objects.get(), upload)
        self.assertFalse(image.file.storage.exists(str(image.file.name)))

    def test_one_in_use_stays(self):
        shown = [self.fetched(red=red) for red in (10, 60, 110, 160)]
        bookmark, public, trashed, version = (
            showing({"type": "bookmark", "url": "https://sea.example/", "image": image.pk})
            for image in shown
        )
        self.entry(content=bookmark)
        self.entry(Page, content=written("x"), public_content=public)
        self.entry(content=trashed, trashed_at=timezone.now())
        post = self.entry(content=version)
        versions.record(post, EntryVersion.Reason.PUBLISHED, timezone.now(), self.user)
        Post.objects.filter(pk=post.pk).update(content=written("x"))

        self.prune()
        self.prune(days=1)
        self.assertEqual(Image.objects.count(), 4)

    def test_another_use_begins_the_day_anew(self):
        image = self.fetched()
        self.prune()
        post = self.entry(content=showing({"type": "embed", "image": image.pk}))
        self.prune(days=1)
        Post.objects.filter(pk=post.pk).update(content=written("x"))
        self.prune(days=2)
        self.assertTrue(Image.objects.exists())

    def test_an_undo_begins_the_day_anew(self):
        image = self.fetched()
        post = self.entry(author=self.user, content=written("x"))
        self.prune()
        self.save(post, content=showing({"type": "embed", "image": image.pk}))
        post.refresh_from_db()
        self.save(post, content=written("x"))
        self.prune(days=1)
        self.assertTrue(Image.objects.exists())

    def test_one_that_was_fetched_again_stays(self):
        self.fetched()
        self.prune()
        # The browser has not saved the block yet.
        self.fetched()
        self.prune(days=1)
        self.assertTrue(Image.objects.exists())


class MigrationTest(FetchedCase):
    def test_images_that_only_previews_show_count_as_fetched(self):
        preview, both, photo, old = (self.store(red=red) for red in (10, 60, 110, 160))

        def bookmark(image: Image) -> dict:
            return {"type": "bookmark", "url": "https://sea.example/", "image": image.pk}

        self.entry(content=showing(bookmark(preview), bookmark(both)))
        self.entry(Page, content=written("x"), cover={"image": both.pk})
        self.entry(content=showing({"type": "image", "image": photo.pk}, bookmark(old)))
        post = self.entry(content=showing({"type": "image", "image": old.pk}))
        versions.record(post, EntryVersion.Reason.PUBLISHED, timezone.now(), self.user)
        Post.objects.filter(pk=post.pk).update(content=written("x"))

        migration = import_module("chapisho.migrations.0043_fetched_images")
        with connection.schema_editor() as editor:
            migration.mark_fetched(apps, editor)
        self.assertEqual(list(Image.objects.filter(is_fetched=True)), [preview])
