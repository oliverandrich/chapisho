# SPDX-License-Identifier: AGPL-3.0-or-later
"""The folders of the media page."""

from typing import Any

from django.contrib import admin
from django.db import connection
from django.test import RequestFactory
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from model_bakery import baker

from chapisho.models import Folder, Image, Site, User
from tests.test_writing import Role, WritingCase


class FolderTest(WritingCase):
    def setUp(self):
        super().setUp()
        self.trips = Folder.objects.create(site=self.site, name="Trips")

    def image(self, name: str = "x", **fields) -> Image:
        values: dict[str, Any] = {"site": self.site, "file": "x.jpg", "width": 4, "height": 3}
        return baker.make(Image, name=name, **(values | fields))

    def inside(self, folder: Folder) -> set[Image]:
        return set(Image.objects.filter(folder=folder))

    def post(self, view: str, /, *args, query: str = "", **fields):
        return self.client.post(reverse(view, args=["ada", *args]) + query, fields)

    def page(self, **query):
        return self.client.get(reverse("media", args=["ada"]), query)

    def names(self, **query) -> set[str]:
        return {str(row["image"]) for row in self.page(**query).context["rows"]}

    def test_a_folder_shows_its_images(self):
        self.sign_in(Role.EDITOR)
        self.image("sea", folder=self.trips)
        self.image("tea", folder=self.trips)
        self.image("lake")

        self.assertEqual(self.names(), {"sea", "tea", "lake"})
        self.assertEqual(self.names(folder=self.trips.pk), {"sea", "tea"})
        self.assertEqual(self.names(folder=self.trips.pk, q="sea"), {"sea"})
        self.assertEqual(self.names(folder="none"), {"lake"})
        for unknown in ("x", 10**30, "0"):
            with self.subTest(unknown):
                self.assertEqual(self.names(folder=unknown), {"sea", "tea", "lake"})

        # The search stays in the folder.
        self.assertContains(
            self.page(folder=self.trips.pk),
            f'<input type="hidden" name="folder" value="{self.trips.pk}">',
            html=True,
        )

    def test_the_numbers_follow_the_search(self):
        self.sign_in(Role.EDITOR)
        self.image("sea", folder=self.trips)
        self.image("tea", folder=self.trips)
        self.image("sea")

        def numbers(**query) -> list[int]:
            return [number for _, _, number in self.page(**query).context["folder_row"]]

        # All images, those in the folder and those in none.
        self.assertEqual(numbers(folder=self.trips.pk), [3, 2, 1])
        self.assertEqual(numbers(q="tea"), [1, 1, 0])

    def test_the_size_of_the_tiles_is_remembered(self):
        self.sign_in(Role.EDITOR)
        self.assertFalse(self.page().context["has_small_tiles"])
        for size, is_small in (("small", True), ("x", False), ("small", True), ("large", False)):
            with self.subTest(size=size):
                response = self.post("media_tiles", query="?q=x", tiles=size)
                self.assertEqual(response["Location"], reverse("media", args=["ada"]) + "?q=x")
                self.assertEqual(self.page().context["has_small_tiles"], is_small)

    def test_an_empty_folder_says_so(self):
        self.sign_in(Role.EDITOR)
        empty = "This folder is empty."
        self.assertContains(self.page(folder=self.trips.pk), empty)
        self.assertNotContains(self.page(folder=self.trips.pk, q="sea"), empty)

    def test_images_move_also_those_in_use(self):
        self.sign_in(Role.EDITOR)
        used, other, stays = self.image("a"), self.image("b"), self.image("c")
        self.site.picture = used
        self.site.save()
        elsewhere = self.image("d", site=self.other_site)
        selected = [used.pk, other.pk, elsewhere.pk]

        response = self.post(
            "move_images", query="?q=x&page=2", selected=selected, folder=self.trips.pk
        )

        self.assertEqual(response["Location"], reverse("media", args=["ada"]) + "?q=x&page=2")
        self.assertEqual(self.inside(self.trips), {used, other})
        self.assertContains(self.page(), "2 images are moved to “Trips”.")
        self.assertIn(stays.name, self.names(folder="none"))

        self.post("move_images", selected=[used.pk], folder="none")
        self.assertEqual(self.inside(self.trips), {other})
        self.assertContains(self.page(), "1 image is in no folder now.")

    def test_images_move_to_a_new_folder(self):
        self.sign_in(Role.EDITOR)
        first, second = self.image(), self.image()
        self.post("move_images", selected=[first.pk], folder="new", name="  Tea   time ")
        folder = Folder.objects.get(name="Tea time")
        self.assertEqual(self.inside(folder), {first})

        # The name of a folder that exists means that one.
        self.post("move_images", selected=[second.pk], folder="new", name="TEA time")
        self.assertEqual(self.inside(folder), {first, second})
        self.assertEqual(Folder.objects.count(), 2)

        for name in ("", " ", "x" * 61, "a\0b"):
            with self.subTest(name=name):
                self.post("move_images", selected=[first.pk], folder="new", name=name)
                self.assertContains(self.page(), "error-message")
                self.assertEqual(Folder.objects.count(), 2)
        self.assertIn(first, self.inside(folder))

    def test_a_folder_of_another_site_is_missing(self):
        self.sign_in(Role.EDITOR)
        foreign = Folder.objects.create(site=self.other_site, name="Theirs")
        image = self.image()
        for value in (foreign.pk, "x", "", 10**30):
            with self.subTest(value=value):
                response = self.post("move_images", selected=[image.pk], folder=value)
                self.assertEqual(response.status_code, 404)
        self.assertEqual(self.post("rename_folder", foreign.pk, name="A").status_code, 404)
        self.assertEqual(self.post("delete_folder", foreign.pk).status_code, 404)
        self.assertNotContains(self.page(), "Theirs")

    def test_create_and_rename(self):
        self.sign_in(Role.EDITOR)
        response = self.post("create_folder", name=" Logos ")
        logos = Folder.objects.get(name="Logos")
        url = reverse("media", args=["ada"])
        self.assertEqual(response["Location"], f"{url}?folder={logos.pk}")

        self.assertEqual(
            self.post("rename_folder", logos.pk, name="Marks")["Location"],
            f"{url}?folder={logos.pk}",
        )
        logos.refresh_from_db()
        self.assertEqual(logos.name, "Marks")
        # Another case of its own name is no conflict.
        self.post("rename_folder", logos.pk, name="MARKS")
        logos.refresh_from_db()
        self.assertEqual(logos.name, "MARKS")

        for name, args in (("create_folder", []), ("rename_folder", [logos.pk])):
            with self.subTest(name):
                self.post(name, *args, name="trips")
                self.assertContains(self.page(), "Another folder has this name.")
        self.assertEqual(Folder.objects.count(), 2)

        # Another site may use the same name.
        Folder.objects.create(site=self.other_site, name="Trips")

    def test_the_images_of_a_deleted_folder_stay(self):
        self.sign_in(Role.EDITOR)
        image = self.image(folder=self.trips)
        response = self.post("delete_folder", self.trips.pk)
        self.assertRedirects(response, reverse("media", args=["ada"]))
        image.refresh_from_db()
        self.assertIsNone(image.folder)

    def test_a_folder_is_not_deleted_while_images_move_into_it(self):
        self.sign_in(Role.EDITOR)
        with CaptureQueriesContext(connection) as queries:
            self.post("delete_folder", self.trips.pk)
        statements = [query["sql"] for query in queries]
        locked = next(i for i, sql in enumerate(statements) if "FOR UPDATE" in sql)
        deleted = next(i for i, sql in enumerate(statements) if sql.startswith("DELETE"))
        self.assertIn("chapisho_site", statements[locked])
        self.assertLess(locked, deleted)

    def test_the_admin_refuses_a_name_that_is_taken(self):
        other = Folder.objects.create(site=self.site, name="Logos")
        request = RequestFactory().get("/")
        request.user = baker.make(User, is_superuser=True, is_staff=True)
        form_class = admin.site.get_model_admin(Folder).get_form(request, other, change=True)
        form = form_class({"name": "TRIPS"}, instance=other)
        self.assertEqual(form.errors, {"name": ["Another folder has this name."]})

    def test_what_contributors_may_do(self):
        user = self.sign_in(Role.CONTRIBUTOR)
        mine, theirs = self.image(uploaded_by=user), self.image()
        self.post("move_images", selected=[mine.pk, theirs.pk], folder=self.trips.pk)
        self.assertEqual(self.inside(self.trips), {mine})
        self.assertEqual(self.post("rename_folder", self.trips.pk, name="A").status_code, 403)
        self.assertEqual(self.post("delete_folder", self.trips.pk).status_code, 403)
        page = self.page(folder=self.trips.pk)
        self.assertNotContains(page, reverse("delete_folder", args=["ada", self.trips.pk]))

    def test_a_deleted_site_takes_its_folders_along(self):
        self.image(folder=self.trips)
        Site.objects.get(pk=self.site.pk).delete()
        self.assertFalse(Folder.objects.exists())

    def test_the_editor_offers_the_images_of_the_account(self):
        user = self.sign_in(Role.CONTRIBUTOR)
        self.image("sea", uploaded_by=user, folder=self.trips)
        self.image("tea", uploaded_by=user)
        self.image("theirs")

        def names(**query) -> set[str]:
            response = self.client.get(reverse("choose_images", args=["ada"]), query)
            return {str(row["image"]) for row in response.context["rows"]}

        self.assertEqual(names(), {"sea", "tea"})
        self.assertEqual(names(q="sea"), {"sea"})
        self.assertEqual(names(folder=self.trips.pk), {"sea"})
