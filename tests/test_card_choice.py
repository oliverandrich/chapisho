# SPDX-License-Identifier: AGPL-3.0-or-later
"""The image that somebody chooses for the links to a post or page."""

import io
from base64 import b64decode

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.urls import reverse
from PIL import Image as Pillow

from chapisho import cards, sharing
from chapisho.forms import details_version
from chapisho.models import Image, Page, Post
from tests.test_media import single
from tests.test_publishing import PublishingCase
from tests.test_writing import Role


class CardChoiceTest(PublishingCase):
    def image(self, color: str = "red", size=(1600, 900), **fields) -> Image:
        buffer = io.BytesIO()
        Pillow.new("RGB", size, color).save(buffer, "PNG")
        file = ContentFile(buffer.getvalue(), f"{color}.png")
        return Image.objects.create(**{"site": self.site, "file": file, "alt": "Sea"} | fields)

    def chosen(self, entry: Post | Page) -> Image | None:
        entry.refresh_from_db()
        return entry.card_image

    def example(self, entry: Post | Page, **query) -> tuple[int, Pillow.Image | None]:
        response = self.client.get(self.url("card", entry), query)
        if response.status_code != 200:
            return response.status_code, None
        data = response.json()["image"].removeprefix("data:image/jpeg;base64,")
        return 200, Pillow.open(io.BytesIO(b64decode(data)))

    def test_the_chosen_image_comes_first(self):
        self.sign_in(Role.EDITOR)
        for model in (Post, Page):
            with self.subTest(model=model):
                first, chosen = self.image(), self.image("blue")
                entry = self.entry(
                    model, draft__content=single(first), slug=f"a-{model.__name__}".lower()
                )
                self.act(entry, "publish", card_image=chosen.pk)
                self.assertEqual(self.chosen(entry), chosen)
                self.assertEqual(sharing.entry_card(self.site, entry).image, chosen.file.name)

                self.act(entry, "publish")
                self.assertIsNone(self.chosen(entry))
                self.assertEqual(sharing.entry_card(self.site, entry).image, first.file.name)

    def test_the_title_card_comes_before_the_images_of_the_text(self):
        self.sign_in(Role.EDITOR)
        for model in (Post, Page):
            with self.subTest(model=model):
                image = self.image()
                entry = self.entry(
                    model, draft__content=single(image), slug=f"b-{model.__name__}".lower()
                )
                self.act(entry, "publish", card_is_drawn="on")
                entry.refresh_from_db()
                self.assertEqual(sharing.entry_card(self.site, entry).image, "")

                # An image and the title card exclude each other.
                self.act(entry, "publish", card_image=image.pk, card_is_drawn="on")
                self.assertIsNone(self.chosen(entry))
                self.act(entry, "publish")
                entry.refresh_from_db()
                self.assertEqual(sharing.entry_card(self.site, entry).image, image.file.name)

    def test_the_example_shows_the_title_card(self):
        self.sign_in(Role.EDITOR)
        post = self.draft()
        post.draft.content = single(self.image())
        post.draft.save()
        automatic, drawn = self.example(post)[1], self.example(post, drawn="on")[1]
        assert automatic and drawn
        self.assertEqual(automatic.getpixel((600, 300)), (254, 0, 0))
        self.assertNotEqual(automatic.tobytes(), drawn.tobytes())

    def test_the_example_names_the_texts_that_stand_in_for_missing_ones(self):
        self.sign_in(Role.EDITOR)
        post = self.draft(share_title="Mine", share_description="Mine too")
        shown = self.client.get(self.url("card", post)).json()
        self.assertEqual((shown["title"], shown["description"]), ("Hello", "Text"))

        post.draft.excerpt = "In short"
        post.draft.title = ""
        post.draft.save()
        shown = self.client.get(self.url("card", post)).json()
        self.assertEqual((shown["title"], shown["description"]), ("In short", "In short"))

    def test_the_example_draws_the_typed_title(self):
        self.sign_in(Role.EDITOR)
        post = self.draft()
        plain, typed = self.example(post)[1], self.example(post, title="Another one")[1]
        assert plain and typed
        self.assertNotEqual(plain.tobytes(), typed.tobytes())
        self.assertEqual(self.example(post, title="\0" + "long " * 999)[0], 200)

    def test_only_images_that_the_account_may_use(self):
        author = self.sign_in(Role.AUTHOR)
        own, foreign = self.image(uploaded_by=author), self.image()
        elsewhere = self.image(site=self.other_site, uploaded_by=author)
        small = self.image(size=(300, 200), uploaded_by=author)
        post = self.draft(author)
        for image, message in (
            (foreign, "This image no longer exists."),
            (elsewhere, "This image no longer exists."),
            (small, "The image needs at least 600 x 315 pixels."),
        ):
            with self.subTest(message=message):
                self.assertContains(self.act(post, "save", card_image=image.pk), message)
                self.assertIsNone(self.chosen(post))
        for image in (foreign, elsewhere):
            self.assertEqual(self.example(post, image=image.pk)[0], 404)
        self.assertEqual(self.example(post, image="x")[0], 404)

        self.act(post, "save", card_image=own.pk)
        self.assertEqual(self.chosen(post), own)
        # An editor chose it, so the author may keep it.
        post.card_image = foreign
        post.save()
        self.act(post, "save", card_image=foreign.pk)
        self.assertEqual(self.chosen(post), foreign)
        # Whoever wrote the text may use its images.
        another = self.image()
        post.draft.content = single(another)
        post.draft.save()
        self.act(post, "save", card_image=another.pk)
        self.assertEqual(self.chosen(post), another)

    def test_the_example_shows_the_working_copy(self):
        author = self.sign_in(Role.AUTHOR)
        post = self.draft(author)
        drawn = self.example(post)[1]
        assert drawn
        self.assertEqual(drawn.size, cards.SIZE)

        image = self.image(uploaded_by=author)
        shown = self.example(post, image=image.pk)[1]
        assert shown
        self.assertEqual(shown.getpixel((600, 300)), (254, 0, 0))
        self.assertIsNone(self.chosen(post))

        self.sign_in(Role.CONTRIBUTOR)
        self.assertEqual(self.example(post)[0], 404)

    def test_another_choice_makes_an_open_window_outdated(self):
        author = self.sign_in(Role.AUTHOR)
        image = self.image(uploaded_by=author)
        post = self.draft(author)
        self.act(post, "save", card_image=image.pk)
        page = self.client.get(self.url("edit", post))
        self.assertContains(page, f'name="card_image" value="{image.pk}"')
        self.act(post, "save", version="outdated")
        self.assertEqual(self.chosen(post), image)

        for name in ("share_title", "share_description"):
            with self.subTest(name):
                before = details_version(post)
                setattr(post, name, "Changed")
                self.assertNotEqual(details_version(post), before)

    def test_the_texts_for_shared_links_are_stored_as_one_line(self):
        self.sign_in(Role.EDITOR)
        for model in (Post, Page):
            with self.subTest(model=model):
                entry = self.entry(
                    model, draft__content=single(self.image()), slug=model.__name__.lower()
                )
                self.act(
                    entry, "publish", share_title=" Look  here ", share_description="One\r\n two "
                )
                entry.refresh_from_db()
                self.assertEqual(entry.share_title, "Look here")
                self.assertEqual(entry.share_description, "One two")
                self.assertEqual(entry.title, "Hello")

                self.act(entry, "save")
                entry.refresh_from_db()
                self.assertEqual((entry.share_title, entry.share_description), ("", ""))

    def test_a_chosen_image_is_in_use(self):
        self.sign_in(Role.EDITOR)
        image = self.image()
        post = self.draft()
        self.act(post, "save", card_image=image.pk)
        self.assertContains(self.client.get(reverse("media", args=["ada"])), "In use")

        delete = reverse("delete_images", args=["ada"])
        self.client.post(delete, {"selected": image.pk})
        self.assertEqual(self.chosen(post), image)
        self.act(post, "save")
        self.client.post(delete, {"selected": image.pk})
        self.assertFalse(Image.objects.exists())

    def test_a_lost_file_gives_way_to_a_card(self):
        self.sign_in(Role.EDITOR)
        image = self.image()
        post = self.draft()
        self.act(post, "save", card_image=image.pk)
        default_storage.delete(str(image.file.name))
        self.assertEqual(self.example(post, image=image.pk)[0], 200)
