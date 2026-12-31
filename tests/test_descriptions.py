# SPDX-License-Identifier: AGPL-3.0-or-later
"""An image has one description, and every use shows it."""

from importlib import import_module
from typing import Any

from django.apps import apps
from django.db import connection
from model_bakery import baker

from chapisho import images
from chapisho.models import Image, Page, Post, User
from chapisho.rights import Role
from tests.test_media import showing, single
from tests.test_writing import WritingCase


class DescriptionCase(WritingCase):
    def image(self, user: User | None = None, **fields: Any) -> Image:
        values: dict[str, Any] = {"site": self.site, "file": "images/x.jpg"} | fields
        return baker.make(Image, uploaded_by=user, width=4, height=3, **values)

    def alt(self, image: Image) -> str:
        return Image.objects.get(pk=image.pk).alt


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
        # No save() accepts such a content.
        broken = Post.objects.filter(pk=self.entry(content=old).pk)
        broken.update(content={"root": 1}, public_content=[1])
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

    def test_the_editor_knows_whose_images_are_fixed(self):
        user = self.sign_in(Role.CONTRIBUTOR)
        own, foreign = self.image(user), self.image(alt="Before")
        content = showing(*({"type": "image", "image": image.pk} for image in (own, foreign)))
        found = self.data(
            self.client.get(self.url("edit", self.entry(author=user, content=content)))
        )
        shown = [found["images"][str(image.pk)] for image in (own, foreign)]
        self.assertEqual([each["isFixed"] for each in shown], [False, True])
        self.assertEqual(shown[1]["alt"], "Before")
