# SPDX-License-Identifier: AGPL-3.0-or-later
"""An image has one description. The editor changes it, and every use shows it."""

import unicodedata
from importlib import import_module
from typing import Any

from django.apps import apps
from django.db import connection
from model_bakery import baker

from chapisho import images
from chapisho.models import Image, Page, User
from chapisho.rights import Role
from tests.test_media import showing, single
from tests.test_writing import WritingCase


class DescriptionCase(WritingCase):
    def image(self, user: User | None = None, **fields: Any) -> Image:
        values: dict[str, Any] = {"site": self.site, "file": "images/x.jpg"} | fields
        return baker.make(Image, uploaded_by=user, width=4, height=3, **values)

    def alt(self, image: Image) -> str:
        return Image.objects.get(pk=image.pk).alt


class SaveDescriptionTest(DescriptionCase):
    def test_a_save_describes_the_images(self):
        user = self.sign_in(Role.AUTHOR)
        image = self.image(user)
        post = self.entry(author=user)
        text = unicodedata.normalize("NFD", " Küste\n am  Abend ")
        response = self.save(post, content=single(image), descriptions={str(image.pk): text})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.alt(image), "Küste am Abend")

        # The next one says nothing about it.
        post.refresh_from_db()
        self.assertEqual(self.save(post, content=single(image), title="Newer").status_code, 200)
        self.assertEqual(self.alt(image), "Küste am Abend")

    def test_a_description_alone_changes_no_entry(self):
        user = self.sign_in(Role.AUTHOR)
        image = self.image(user)
        post = self.entry(author=user, title="New", content=single(image))
        before = post.updated_at
        response = self.save(post, content=single(image), descriptions={str(image.pk): "Fog"})
        self.assertEqual(response.json()["revision"], 1)
        post.refresh_from_db()
        self.assertEqual((post.revision, post.updated_at), (1, before))
        self.assertEqual(self.alt(image), "Fog")

    def test_nobody_describes_the_images_of_others(self):
        user = self.sign_in(Role.CONTRIBUTOR)
        placed = self.image(alt="Before")
        elsewhere = self.image(user, site=self.other_site, alt="Before")
        post = self.entry(author=user, content=single(placed))
        for image in (placed, elsewhere):
            with self.subTest(site=image.site.slug):
                post.refresh_from_db()
                changes = {"content": post.content, "descriptions": {str(image.pk): "Mine"}}
                self.assertEqual(self.save(post, **changes).status_code, 200)
                self.assertEqual(self.alt(image), "Before")

        found = self.data(self.client.get(self.url("edit", post)))["images"][str(placed.pk)]
        self.assertEqual((found["alt"], found["isFixed"]), ("Before", True))

    def test_only_descriptions_are_saved(self):
        user = self.sign_in(Role.AUTHOR)
        image = self.image(user)
        post = self.entry(author=user)
        number = str(image.pk)
        for wrong in ([], "x", {number: 1}, {"x": "a"}, {number: "a\0"}, {number: "x" * 1001}):
            with self.subTest(wrong=wrong):
                self.assertEqual(self.save(post, descriptions=wrong).status_code, 400)
        self.assertEqual(self.alt(image), "")

    def test_a_conflict_keeps_the_description(self):
        user = self.sign_in(Role.AUTHOR)
        image = self.image(user)
        post = self.entry(author=user, revision=5)
        changes = {"revision": 4, "descriptions": {str(image.pk): "Fog"}}
        self.assertEqual(self.save(post, **changes).status_code, 409)
        self.assertEqual(self.alt(image), "")


class MoveTest(DescriptionCase):
    def move(self) -> None:
        module = import_module("chapisho.migrations.0031_one_description")
        with connection.schema_editor() as editor:
            module.move_to_images(apps, editor)

    def test_the_latest_text_of_an_entry_describes_the_image(self):
        first, second, described = self.image(), self.image(), self.image(alt="Own")
        old = showing(
            {"type": "image", "image": first.pk, "alt": "Old", "caption": "At six"},
            {"type": "image", "image": described.pk, "alt": "Other"},
        )
        gallery = {"type": "gallery", "images": [{"image": first.pk, "alt": " Kü\n ste "}]}
        diagram = {"type": "diagram", "alt": "Stays"}
        cover = {"image": second.pk, "alt": "Fog", "caption": "Seven"}
        post = self.entry(content=old, public_content=old)
        page = self.entry(Page, content=showing(gallery, diagram), cover=cover, public_cover=cover)
        # A text somebody only published says less than a later one.
        other = self.image(site=self.other_site)
        self.entry(content=showing({"type": "image", "image": other.pk, "alt": "Foreign"}))
        self.entry(content={"root": 1}, public_content=[1])
        before = post.updated_at

        self.move()
        self.assertEqual(self.alt(first), "Kü ste")
        self.assertEqual([self.alt(i) for i in (second, described, other)], ["Fog", "Own", ""])

        post.refresh_from_db()
        page.refresh_from_db()
        self.assertEqual(post.updated_at, before)
        self.assertEqual(post.content, post.public_content)
        self.assertEqual(
            post.content["root"]["children"][0],
            {"type": "image", "image": first.pk, "caption": "At six"},
        )
        self.assertEqual(
            page.content, showing({"type": "gallery", "images": [{"image": first.pk}]}, diagram)
        )
        self.assertEqual(page.cover, {"image": second.pk, "caption": "Seven"})
        self.assertEqual(page.public_cover, page.cover)


class ShownDescriptionTest(DescriptionCase):
    def test_every_picture_brings_its_description(self):
        image = self.image(alt="Fog")
        self.assertEqual(images.pictures(self.site, single(image))[image.pk].alt, "Fog")
