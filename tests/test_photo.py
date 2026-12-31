# SPDX-License-Identifier: AGPL-3.0-or-later
"""The photo of a person: in the account, and on the images that other sites show with a link."""

import io
from dataclasses import replace
from pathlib import Path
from typing import cast

from django.conf import settings
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from model_bakery import baker
from PIL import Image as Pillow

from chapisho import cards, sharing, tasks
from chapisho.models import Membership, User
from tests.test_site_look import LookCase
from tests.utils import image_file

# The blue of image_file(), after the JPEG.
BLUE = (0, 90, 160)


def is_blue(color: tuple[int, ...]) -> bool:
    return all(abs(part - blue) < 12 for part, blue in zip(color, BLUE, strict=True))


class PhotoTest(LookCase):
    def setUp(self):
        super().setUp()
        self.author = baker.make(User)
        baker.make(Membership, user=self.author, site=self.site, role="author")
        self.url = reverse("profile")

    def upload(self, user: User | None = None, **options):
        self.client.force_login(user or self.author)
        photo = image_file((800, 600), **options)
        return self.client.post(reverse("photo"), {"photo": photo})

    def card(self) -> cards.Card:
        self.site.refresh_from_db()
        return sharing.entry_card(self.site, self.post_of_author())

    def post_of_author(self):
        if not hasattr(self, "entry"):
            self.entry = self.published(draft__title="Fog", author=self.author)
        self.entry.refresh_from_db()
        return self.entry

    def show_photos(self) -> None:
        self.site.card_photo = True
        self.site.save()

    def files(self, folder: str) -> list[Path]:
        return [path for path in (Path(settings.MEDIA_ROOT) / folder).rglob("*") if path.is_file()]

    def test_a_person_uploads_replaces_and_deletes_it(self):
        self.client.force_login(self.author)
        self.assertNotContains(self.client.get(self.url), "Delete the photo")

        with self.captureOnCommitCallbacks(execute=True):
            self.assertRedirects(self.upload(), self.url)
        self.author.refresh_from_db()
        first = str(self.author.photo.name)
        with default_storage.open(first) as file, Pillow.open(file) as photo:
            self.assertEqual((photo.format, photo.size), ("JPEG", (400, 400)))
        self.assertContains(self.client.get(self.url), self.author.photo.url)

        with self.captureOnCommitCallbacks(execute=True):
            self.upload()
        self.assertEqual(len(self.files("people")), 1)
        self.assertFalse(default_storage.exists(first))

        with self.captureOnCommitCallbacks(execute=True):
            self.assertRedirects(self.client.post(reverse("remove_photo")), self.url)
        self.author.refresh_from_db()
        self.assertFalse(self.author.photo)
        self.assertEqual(self.files("people"), [])

    def test_an_unusable_file_says_why(self):
        self.client.force_login(self.author)
        for data, message in (
            ({}, "This field is required."),
            ({"photo": SimpleUploadedFile("a.jpg", b"no")}, "This is no image"),
            ({"photo": image_file((90, 90))}, "The image needs at least 200 x 200 pixels."),
        ):
            with self.subTest(message=message):
                self.assertContains(self.client.post(reverse("photo"), data), message)
        self.assertEqual(self.files("people"), [])

    def test_visitors_have_no_photo(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)

    def test_a_site_shows_it_only_if_it_wants_to(self):
        self.upload()
        self.assertEqual(self.card().photo, "")
        self.show_photos()
        self.author.refresh_from_db()
        self.assertEqual(self.card().photo, self.author.photo.name)

        # Neither the start page nor a tag belongs to one person.
        self.assertEqual(sharing.site_card(self.site).photo, "")
        # The corner of somebody without a photo stays empty.
        self.entry.author = self.admin
        self.entry.save()
        self.assertEqual(self.card().photo, "")
        self.entry.author = None
        self.entry.save()
        self.assertEqual(self.card().photo, "")

    def test_it_is_a_circle_in_the_corner(self):
        self.upload()
        self.show_photos()
        for style in ("lines", "gradient", "shapes"):
            with self.subTest(style=style):
                self.site.card_style = style
                self.site.save()
                image = Pillow.open(io.BytesIO(cards.render(self.card())))
                middle = (1095, 105) if style == "shapes" else (1062, 118)
                self.assertTrue(is_blue(cast(cards.Color, image.getpixel(middle))))
                self.assertFalse(is_blue(cast(cards.Color, image.getpixel((1190, 10)))))

    def test_deleting_it_deletes_the_images_that_show_it(self):
        self.upload()
        self.show_photos()
        path = sharing.entry_card(self.site, self.post_of_author())
        cards.stored(path)
        cards.stored(sharing.site_card(self.site))
        self.assertEqual(len(self.files("cards")), 2)

        tasks.prune_cards.call()
        self.assertEqual(len(self.files("cards")), 2)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("remove_photo"))
        self.assertEqual(len(self.files("cards")), 1)

    def test_it_goes_with_the_account(self):
        self.upload()
        with self.captureOnCommitCallbacks(execute=True):
            User.objects.get(pk=self.author.pk).delete()
        self.assertEqual(self.files("people"), [])

    def test_a_lost_file_gives_way_to_an_empty_corner(self):
        self.upload()
        self.show_photos()
        self.site.card_style = "shapes"
        self.site.save()
        card = self.card()
        default_storage.delete(card.photo)

        response = sharing.card_response(card, card.key, "/")
        self.assertEqual(response.content, cards.render(replace(card, photo="")))
        self.client.force_login(self.admin)
        fields = {"card_style": "lines", "card_palette": "pink", "card_photo": "on"}
        self.assertContains(self.post("preview_card", **fields), "data:image/jpeg")

    def test_a_damaged_animation_is_refused(self):
        # images.py stores the frames of a GIF without decoding them.
        whole = image_file((800, 600), "GIF", frames=2).read()
        start = whole.index(b"\x2c", 800) + 10
        damaged = whole[:start] + b"\x0c" + whole[start + 1 :]
        self.client.force_login(self.author)
        response = self.client.post(
            reverse("photo"), {"photo": SimpleUploadedFile("a.gif", damaged)}
        )
        self.assertContains(response, "This is no image")

    def test_the_example_shows_where_a_photo_would_be(self):
        self.client.force_login(self.admin)

        def example(**fields) -> bytes:
            values = {"card_style": "lines", "card_palette": "pink"} | fields
            return self.post("preview_card", **values).content

        for posts in ("none", "one of an author without a photo"):
            with self.subTest(posts=posts):
                self.assertNotEqual(example(card_photo="on"), example())
            self.post_of_author()
        outlined = example(card_photo="on")

        self.show_photos()
        # The blog itself leaves the corner empty.
        self.assertEqual(self.card().photo, "")
        self.client.force_login(self.author)
        self.upload()
        self.client.force_login(self.admin)
        self.assertNotEqual(example(card_photo="on"), outlined)

    def test_the_settings_offer_the_choice(self):
        self.client.force_login(self.admin)
        self.assertFalse(self.site.card_photo)
        self.post("card_settings", card_style="lines", card_palette="pink", card_photo="on")
        self.site.refresh_from_db()
        self.assertTrue(self.site.card_photo)
