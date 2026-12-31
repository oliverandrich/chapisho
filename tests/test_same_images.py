# SPDX-License-Identifier: AGPL-3.0-or-later
"""An image that somebody uploads again is the one that the site already has."""

from concurrent.futures import ThreadPoolExecutor
from typing import Any

from django.db import connections, transaction
from django.test import TestCase, TransactionTestCase
from model_bakery import baker

from chapisho import images
from chapisho.models import Image, Site, User
from chapisho.rights import Access, Role
from chapisho.tasks import fingerprint_images
from tests.test_image_texts import ALT, CREDIT, STATEMENT, packet
from tests.utils import image_file


class SameImageTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.site, cls.other_site = (Site.objects.create(name=n, slug=n) for n in ("ada", "bob"))
        cls.user, cls.other_user = baker.make(User, _quantity=2)

    def upload(self, *, by=None, site=None, role=Role.EDITOR, size=(40, 30), **options: Any):
        access = Access(site or self.site, (by or self.user).pk, role)
        return images.store(access, image_file(size, **options))

    def test_the_same_image_is_stored_once(self):
        first = self.upload()
        self.assertEqual(self.upload(by=self.other_user), first)
        # Metadata makes no other image, but another picture or format does.
        self.assertEqual(self.upload(xmp=packet()), first)
        self.assertNotEqual(self.upload(size=(41, 30)), first)
        self.assertNotEqual(self.upload(kind="PNG"), first)
        self.assertEqual(Image.objects.count(), 3)

    def test_each_site_has_its_own(self):
        self.assertNotEqual(self.upload(), self.upload(site=self.other_site))

    def test_nobody_learns_about_the_images_of_others(self):
        foreign = self.upload()
        for role in (Role.AUTHOR, Role.CONTRIBUTOR):
            with self.subTest(role):
                own = self.upload(by=self.other_user, role=role)
                self.assertNotEqual(own, foreign)
                self.assertEqual(self.upload(by=self.other_user, role=role), own)

    def test_the_texts_stay_and_empty_ones_are_filled(self):
        described = packet(ALT + CREDIT + STATEMENT)
        image = self.upload()
        self.assertIsNone(image.texts_changed_at)
        image = self.upload(xmp=described)
        image.refresh_from_db()
        texts = ("Coast at six", "Agency & Co", "https://a.example/r")
        self.assertEqual((image.alt, image.credit, image.credit_url), texts)
        self.assertIsNotNone(image.texts_changed_at)

        # The link belongs to the credit of the file.
        Image.objects.update(alt="Fog", credit="Jane", credit_url="", name="sea")
        image = self.upload(xmp=described)
        image.refresh_from_db()
        found = (image.alt, image.credit, image.credit_url, image.name)
        self.assertEqual(found, ("Fog", "Jane", "", "sea"))

    def test_a_lost_file_is_stored_again(self):
        first = self.upload()
        first.file.storage.delete(first.file.name)
        self.assertNotEqual(self.upload(), first)

    def test_older_images_get_a_fingerprint(self):
        first, lost = self.upload(), self.upload(size=(50, 30))
        lost.file.storage.delete(lost.file.name)
        Image.objects.update(fingerprint="")
        self.assertNotEqual(self.upload(), first)
        Image.objects.exclude(pk__in=[first.pk, lost.pk]).delete()

        fingerprint_images.func()
        self.assertEqual(self.upload(), first)
        # The task does not try the lost one again and again.
        self.assertFalse(Image.objects.filter(fingerprint="").exists())


class AtOnceTest(TransactionTestCase):
    def setUp(self):
        self.access = Access(baker.make(Site), baker.make(User).pk, Role.EDITOR)

    def upload(self, file) -> int:
        """Runs in a thread, which has connections of its own."""

        try:
            return images.store(self.access, file).pk
        finally:
            connections.close_all()

    def test_two_uploads_at_once_store_one_image(self):
        files = [image_file((900, 600)) for _ in range(4)]
        with ThreadPoolExecutor(4) as pool:
            self.assertEqual(len(set(pool.map(self.upload, files))), 1)

    def test_an_image_deleted_at_the_same_time_is_stored_again(self):
        cases: list[dict[str, Any]] = [{}, {"xmp": packet(ALT)}]
        for options in cases:
            with self.subTest(options=options), ThreadPoolExecutor(1) as pool:
                image = images.store(self.access, image_file())
                with transaction.atomic():
                    Image.objects.filter(pk=image.pk).delete()
                    upload = pool.submit(self.upload, image_file(**options))
                    # It waits for the deletion, so no result comes.
                    with self.assertRaises(TimeoutError):
                        upload.result(timeout=0.5)
                self.assertTrue(Image.objects.filter(pk=upload.result(timeout=10)).exists())

    def process(self, image: Image) -> None:
        try:
            images.mark_processed(None, file_name=str(image.file.name), new=[()])
        finally:
            connections.close_all()

    def test_variants_that_are_ready_during_a_publication(self):
        site = self.access.site
        image = images.store(self.access, image_file())
        with ThreadPoolExecutor(1) as pool:
            with transaction.atomic():
                Site.objects.select_for_update().get(pk=site.pk)
                task = pool.submit(self.process, image)
                with self.assertRaises(TimeoutError):
                    task.result(timeout=0.5)
                # The task must not hold the image while it waits for the site.
                images.lock_for_use(site.pk, {image.pk})
            task.result(timeout=10)

        image.refresh_from_db()
        self.assertTrue(image.has_variants)
