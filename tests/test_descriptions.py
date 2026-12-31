# SPDX-License-Identifier: AGPL-3.0-or-later
"""An image has one description, and every use shows it."""

from typing import Any

from model_bakery import baker

from chapisho import images
from chapisho.models import Image, User
from chapisho.rights import Role
from tests.test_media import showing, single
from tests.test_writing import WritingCase


class DescriptionCase(WritingCase):
    def image(self, user: User | None = None, **fields: Any) -> Image:
        values: dict[str, Any] = {"site": self.site, "file": "images/x.jpg"} | fields
        return baker.make(Image, uploaded_by=user, width=4, height=3, **values)

    def alt(self, image: Image) -> str:
        return Image.objects.get(pk=image.pk).alt


class ShownDescriptionTest(DescriptionCase):
    def test_every_picture_brings_its_description(self):
        image = self.image(alt="Fog")
        self.assertEqual(images.pictures(self.site, single(image))[image.pk].alt, "Fog")

    def test_the_editor_knows_whose_images_are_fixed(self):
        user = self.sign_in(Role.CONTRIBUTOR)
        own, foreign = self.image(user), self.image(alt="Before")
        content = showing(*({"type": "image", "image": image.pk} for image in (own, foreign)))
        found = self.data(
            self.client.get(self.url("edit", self.entry(author=user, draft__content=content)))
        )
        shown = [found["images"][str(image.pk)] for image in (own, foreign)]
        self.assertEqual([each["isFixed"] for each in shown], [False, True])
        self.assertEqual(shown[1]["alt"], "Before")
