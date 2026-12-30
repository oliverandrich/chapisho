# SPDX-License-Identifier: AGPL-3.0-or-later
"""Images that a published version shows stay, since the version does."""

from importlib import import_module
from unittest import mock

from django.apps import apps
from django.db import connection

from chapisho import versions as versions_module
from chapisho.models import EntryVersion, Image
from chapisho.versions import about, versions
from tests.test_media import single
from tests.test_versions import VersionCase
from tests.test_writing import Role, written


class VersionImagesTest(VersionCase):
    def image(self, name: str = "x") -> Image:
        return Image.objects.create(
            site=self.site,
            name=name,
            file=f"images/{name}.jpg",
            width=1200,
            height=630,
            alt="Sea",
        )

    def delete(self, image: Image):
        return self.client.post(
            "/studio/sites/ada/media/delete/", {"selected": [image.pk]}, follow=True
        )

    def replaced(self, image: Image, **fields):
        """A post whose text showed the image once it was published, and shows it no more."""

        post = self.draft(self.people[Role.EDITOR], **fields)
        type(post).objects.filter(pk=post.pk).update(content=single(image))
        self.act(post, "publish", slug="hello")
        post.refresh_from_db()
        self.save(post, content=written("Without"))
        self.act(post, "publish", slug="hello")
        return post

    def test_an_image_of_a_published_version_stays(self):
        self.sign_in(Role.EDITOR)
        image = self.image()
        post = self.replaced(image)
        self.assertContains(self.delete(image), "in use and stays")
        self.assertTrue(Image.objects.exists())

        # The media page says so, and leads to the entry.
        self.assertContains(self.client.get("/studio/sites/ada/media/?use=used"), "images/x")
        response = self.client.get("/studio/sites/ada/media/?use=unused")
        self.assertNotContains(response, "images/x")
        response = self.client.get(f"/studio/sites/ada/media/{image.pk}/")
        self.assertContains(response, self.url("edit", post))
        self.assertContains(response, "in a version")

    def test_its_preview_image_and_its_cover_stay_too(self):
        self.sign_in(Role.EDITOR)
        card, cover = self.image("card"), self.image("cover")
        post = self.draft(self.people[Role.EDITOR], cover={"image": cover.pk})
        self.act(post, "publish", slug="hello", card_image=card.pk)
        post.refresh_from_db()
        self.save(post, cover={})
        type(post).objects.filter(pk=post.pk).update(cover={})
        self.act(post, "publish", slug="hello")
        for image in (card, cover):
            with self.subTest(image.name):
                self.delete(image)
                self.assertTrue(Image.objects.filter(pk=image.pk).exists())

    def test_one_that_moves_into_a_version_meanwhile_stays(self):
        self.sign_in(Role.EDITOR)
        image = self.image()
        # Published before there were versions, so the next change records the first one.
        post = self.published(self.people[Role.EDITOR], card_image=image)
        read, calls = versions_module.kept_images, []

        def read_before_a_save(site):
            found = read(site)
            calls.append(site)
            if len(calls) == 2:
                self.act(post, "save", slug="hello")
            return found

        with mock.patch.object(versions_module, "kept_images", read_before_a_save):
            self.delete(image)
        self.assertEqual(versions(post).count(), 2)
        self.assertTrue(Image.objects.exists())

    def test_one_of_a_version_from_writing_may_go(self):
        self.sign_in(Role.EDITOR)
        image = self.image()
        post = self.old(self.people[Role.EDITOR])
        type(post).objects.filter(pk=post.pk).update(content=single(image))
        self.save(post, content=written("Without"))
        self.assertEqual(versions(post).count(), 1)
        self.delete(image)
        self.assertFalse(Image.objects.exists())

    def test_it_may_go_after_the_entry(self):
        self.sign_in(Role.EDITOR)
        image = self.image()
        self.replaced(image).delete()
        self.delete(image)
        self.assertFalse(Image.objects.exists())

    def test_the_migration_reads_the_images_of_known_versions(self):
        self.sign_in(Role.EDITOR)
        image = self.image()
        post = self.replaced(image)
        EntryVersion.objects.update(image_ids=[])
        migration = import_module("chapisho.migrations.0036_version_images")
        with connection.schema_editor() as editor:
            migration.read_images(apps, editor)
        found = [about(version).image_ids for version in versions(post)]
        self.assertEqual(found, [[], [image.pk]])
