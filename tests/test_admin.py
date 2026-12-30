# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tags and folders in the Django admin."""

from django.contrib.auth.models import Permission
from django.db import models
from django.test import TestCase
from django.urls import reverse
from ithibati.testing import sign_in_confirmed
from model_bakery import baker

from chapisho.models import Folder, Site, Tag, User


class SiteObjectsTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.site, cls.other_site = (Site.objects.create(name=n, slug=n) for n in ("ada", "bob"))
        cls.admin = baker.make(User, is_superuser=True, is_staff=True)
        cls.tag, cls.other_tag = (
            Tag.objects.create(site=cls.site, name=name, slug=name.lower())
            for name in ("Sea", "Travel")
        )
        cls.folder, cls.other_folder = (
            Folder.objects.create(site=cls.site, name=name) for name in ("Sea", "Travel")
        )

    def setUp(self):
        sign_in_confirmed(self.client, self.admin)

    def change(self, item: models.Model, **data: str | int):
        url = reverse(f"admin:chapisho_{item._meta.model_name}_change", args=[item.pk])
        response = self.client.post(url, data)
        item.refresh_from_db()
        return response

    def test_a_taken_name_is_refused(self):
        for item, error in (
            (self.tag, "Another tag has this name."),
            (self.folder, "Another folder has this name."),
        ):
            with self.subTest(error):
                self.assertContains(self.change(item, name="travel", slug="sea"), error)
                self.assertEqual(item.name, "Sea")

    def test_a_taken_address_is_refused(self):
        response = self.change(self.tag, name="Sea", slug="travel")
        self.assertContains(response, "already exists")
        self.assertEqual(self.tag.slug, "sea")

    def test_a_change_keeps_the_site(self):
        for item in (self.tag, self.folder):
            with self.subTest(item._meta.model_name):
                data = {"name": "Wind", "slug": "wind", "site": self.other_site.pk}
                self.assertEqual(self.change(item, **data).status_code, 302)
                self.assertEqual((item.name, item.site), ("Wind", self.site))

    def test_a_fixed_site_offers_no_new_one(self):
        url = reverse("admin:chapisho_tag_change", args=[self.tag.pk])
        self.assertNotContains(self.client.get(url), 'id="add_id_site"')
        self.assertContains(self.client.get(reverse("admin:chapisho_tag_add")), 'id="add_id_site"')

    def test_descriptions_are_written_in_the_studio_alone(self):
        for item in (self.site, self.tag):
            with self.subTest(item._meta.model_name):
                self.change(item, name="Wind", slug="wind", description='{"a": 1}')
                self.assertEqual(item.description, {})
                url = reverse(f"admin:chapisho_{item._meta.model_name}_change", args=[item.pk])
                self.assertNotContains(self.client.get(url), 'name="description"')

    def test_who_may_only_view_sees_the_page(self):
        viewer = baker.make(User, is_staff=True)
        viewer.user_permissions.set(
            Permission.objects.filter(codename__in=("view_tag", "view_folder"))
        )
        sign_in_confirmed(self.client, viewer)

        for item in (self.tag, self.folder):
            with self.subTest(item._meta.model_name):
                url = reverse(f"admin:chapisho_{item._meta.model_name}_change", args=[item.pk])
                self.assertContains(self.client.get(url), "Sea")

    def test_a_new_one_gets_the_chosen_site(self):
        for model in (Tag, Folder):
            with self.subTest(model.__name__):
                data = {"name": "Sea", "slug": "sea", "site": self.other_site.pk}
                url = reverse(f"admin:chapisho_{model._meta.model_name}_add")
                self.assertEqual(self.client.post(url, data).status_code, 302)
                self.assertTrue(model.objects.filter(site=self.other_site, name="Sea").exists())
