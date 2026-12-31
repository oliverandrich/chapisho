# SPDX-License-Identifier: AGPL-3.0-or-later
"""The images that other sites show with a link."""

import io
import os
import time
from dataclasses import replace
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import cast

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.test import SimpleTestCase
from PIL import Image as Pillow
from PIL import ImageFilter

from chapisho import cards, tasks
from chapisho.cards import Card
from chapisho.models import Image, Page, Post
from tests.entries import make_entry
from tests.test_blog import DAY
from tests.test_images import srgb_profile
from tests.test_media import showing, single
from tests.test_sharing import MetaCase


def opened(data: bytes) -> Pillow.Image:
    return Pillow.open(io.BytesIO(data))


def color_at(image: Pillow.Image, x: int, y: int) -> cards.Color:
    return cast(cards.Color, image.getpixel((x, y)))


class DrawingTest(SimpleTestCase):
    drawn = tuple(style for style in cards.STYLES if style != "background")

    def test_every_style_is_a_small_jpeg_of_the_usual_size(self):
        for style in self.drawn:
            with self.subTest(style=style):
                data = cards.render(Card(title="Fog", label="ada", seed="a", style=style))
                image = opened(data)
                self.assertEqual((image.format, image.size), ("JPEG", (1200, 630)))
                # Messengers leave out larger files.
                self.assertLess(len(data), 300_000)

    def test_the_seed_alone_decides_the_pattern(self):
        for style in self.drawn:
            with self.subTest(style=style):
                card = Card(seed="k3f9", style=style)
                self.assertEqual(cards.render(card), cards.render(replace(card)))
                self.assertNotEqual(cards.render(card), cards.render(replace(card, seed="rbv9")))

    def test_the_key_follows_everything_that_is_visible(self):
        card = Card(title="Fog", label="ada", seed="k3f9")
        self.assertEqual(card.key, replace(card, alt="A lake").key)
        for change in ({"title": "Rain"}, {"label": "bob"}, {"palette": "teal"}, {"image": "x"}):
            with self.subTest(change=change):
                self.assertNotEqual(card.key, replace(card, **change).key)

    def test_the_title_is_readable_on_every_pattern(self):
        # Large letters need a contrast of 3, see WCAG 2.2.
        for style, palette, seed in product(self.drawn, cards.PALETTES, "abc"):
            with self.subTest(style=style, palette=palette, seed=seed):
                image = opened(cards.render(Card(seed=seed, style=style, palette=palette)))
                ground = image.filter(ImageFilter.BoxBlur(12)).crop((72, 170, 732, 558))
                small = ground.resize((66, 39)).convert("RGB")
                places = product(range(66), range(39))
                values = [cards.luminance(color_at(small, x, y)) for x, y in places]
                if style == "shapes":
                    contrast = (min(values) + 0.05) / (cards.luminance(cards.BLACK) + 0.05)
                else:
                    contrast = 1.05 / (max(values) + 0.05)
                self.assertGreaterEqual(contrast, 3)

    def test_words_are_readable_on_a_white_background(self):
        with TemporaryDirectory() as folder, self.settings(MEDIA_ROOT=folder):
            Pillow.new("RGB", (1600, 900), "white").save(Path(folder) / "white.png")
            image = opened(cards.render(Card(style="background", background="white.png")))
        for y in (62, 170, 558):
            with self.subTest(y=y):
                contrast = 1.05 / (cards.luminance(color_at(image, 100, y)) + 0.05)
                self.assertGreaterEqual(contrast, 3)

    def test_a_title_that_the_font_cannot_write_is_left_out(self):
        for text, expected in (
            ("Ein Tag am Meer 🌊", "Ein Tag am Meer"),
            ("Łódź & Привет", "Łódź & Привет"),
            ("日本語のブログ 2026", ""),
            ("🌊", ""),
        ):
            with self.subTest(text=text):
                self.assertEqual(cards.drawable(text), expected)

    def test_long_titles_stay_on_the_card(self):
        for text in ("Fog", "word " * 200, "x" * 250, "W" * 250, "Привет " * 40):
            with self.subTest(text=text[:10]):
                lines, size = cards.fit(text, 660, 390)
                self.assertLessEqual(len(lines) * size * cards.LINE_HEIGHT, 390)
                for line in lines:
                    self.assertLessEqual(cards.text_width(line, size, 900), 660)
        self.assertTrue(cards.fit("word " * 200, 660, 390)[0][-1].endswith("…"))
        self.assertLessEqual(
            cards.text_width(cards.shortened("word " * 50, 660, 28, 700), 28, 700), 660
        )
        self.assertEqual(cards.shortened("ada", 660, 28, 700), "ada")


class SharedImageTest(MetaCase):
    def upload(self, name="x.jpg", size=(1600, 900), color="red", mode="RGB") -> Image:
        buffer = io.BytesIO()
        kind = {"jpg": "JPEG"}.get(name[-3:], name.rpartition(".")[2].upper())
        Pillow.new(mode, size, color).save(buffer, kind)
        file = ContentFile(buffer.getvalue(), name)
        return Image.objects.create(site=self.site, file=file)

    def image_of(self, path: str) -> Pillow.Image:
        meta = self.meta(path)
        address = str(meta["og:image"])
        self.assertTrue(address.startswith("http://ada.example/card/"), address)
        self.assertEqual((meta["og:image:width"], meta["og:image:height"]), ("1200", "630"))
        self.assertEqual(meta["twitter:card"], "summary_large_image")

        response = self.get(address.removeprefix("http://ada.example"))
        self.assertEqual((response.status_code, response["Content-Type"]), (200, "image/jpeg"))
        self.assertIn("immutable", response["Cache-Control"])
        image = opened(response.content)
        self.assertEqual(image.size, (1200, 630))
        return image

    def test_the_first_image_of_a_post_is_cropped(self):
        tiny = self.upload("tiny.png", (200, 200), "blue")
        red = self.upload("red.avif", (900, 1600))
        Image.objects.filter(pk=red.pk).update(alt="Waves")
        later = self.upload("later.jpg", color="green")
        post = make_entry(Post, site=self.site, draft__title="Sea")
        post.draft.content = showing(
            {"type": "image", "image": tiny.pk},
            {"type": "gallery", "images": [{"image": 0}, {"image": red.pk}]},
            {"type": "image", "image": later.pk},
        )
        post.draft.save()
        post.publish(DAY)

        path = f"/{post.address}/"
        red_part, green, blue = color_at(self.image_of(path), 600, 300)
        self.assertTrue(red_part > 240 and green < 20 and blue < 20)
        self.assertEqual(self.meta(path)["og:image:alt"], "Waves")

    def test_the_colour_profile_of_an_image_applies(self):
        # This profile calls green what sRGB calls red.
        profile = srgb_profile().replace(b"rXYZ", b"swap").replace(b"gXYZ", b"rXYZ")
        profile = profile.replace(b"swap", b"gXYZ")
        for mode in ("RGB", "RGBA"):
            with self.subTest(mode=mode):
                buffer = io.BytesIO()
                Pillow.new(mode, (1200, 630), "red").save(buffer, "PNG", icc_profile=profile)
                name = default_storage.save("images/swap.png", ContentFile(buffer.getvalue()))
                red, green, _blue = color_at(cards.cropped(name, cards.SIZE), 600, 300)
                self.assertTrue(green > 240 and red < 100)

    def test_transparent_parts_become_white(self):
        image = self.upload("clear.png", (1200, 630), (0, 0, 0, 0), "RGBA")
        post = make_entry(Post, site=self.site, draft__title="Sea", draft__content=single(image))
        post.publish(DAY)
        self.assertEqual(color_at(self.image_of(f"/{post.address}/"), 5, 5), (255, 255, 255))

    def test_every_page_has_a_card_of_its_own(self):
        self.published().set_tags(["Sea"])
        note = self.published(draft__title="", slug="", kind="note", text="Just a thought")
        self.published(Page, draft__title="About", slug="about")
        paths = ("/", "/tag/sea/", "/archive/", "/about/", f"/{note.address}/")
        addresses = set()
        for path in paths:
            with self.subTest(path=path):
                self.image_of(path)
                addresses.add(self.meta(path)["og:image"])
        # The archive shares that of the start page.
        self.assertEqual(len(addresses), 4)
        self.assertEqual(self.meta(f"/{note.address}/")["og:image:alt"], "Just a thought")

    def test_the_icon_of_the_site_is_not_used(self):
        before = self.meta("/")["og:image"]
        self.site.icon = "sites/x.png"
        self.site.save()
        self.assertEqual(self.meta("/")["og:image"], before)

    def test_an_old_address_leads_to_the_new_image(self):
        post = self.published(draft__title="Fog")
        old = str(self.meta(f"/{post.address}/")["og:image"]).removeprefix("http://ada.example")
        post.draft.title = "Rain"
        post.draft.save()
        post.publish()
        new = str(self.meta(f"/{post.address}/")["og:image"]).removeprefix("http://ada.example")

        self.assertNotEqual(old, new)
        response = self.get(old)
        self.assertRedirects(response, new, fetch_redirect_response=False)
        # The next title may lead elsewhere.
        self.assertNotIn("immutable", response.get("Cache-Control", ""))

    def test_nobody_sees_the_card_of_a_draft_or_of_another_site(self):
        post = self.published(draft__title="Fog")
        path = str(self.meta(f"/{post.address}/")["og:image"]).removeprefix("http://ada.example")
        self.assertEqual(self.get(path, host="bob.example").status_code, 404)
        post.status = Post.Status.DRAFT
        post.save()
        self.assertEqual(self.get(path).status_code, 404)

        draft = make_entry(Post, site=self.site, draft__title="Draft")
        draft.set_tags(["Hidden"])
        self.assertEqual(self.get("/card/tag/hidden/x.jpg").status_code, 404)

    def test_a_damaged_image_gives_way_to_a_card(self):
        image = self.upload()
        post = make_entry(Post, site=self.site, draft__title="Sea", draft__content=single(image))
        post.publish(DAY)
        with default_storage.open(str(image.file.name), "wb") as file:
            file.write(b"no image")
        self.image_of(f"/{post.address}/")

    def test_a_drawn_card_is_stored_for_a_month(self):
        post = self.published(draft__title="Stored")
        self.image_of(f"/{post.address}/")
        folder = Path(settings.MEDIA_ROOT) / cards.FOLDER
        key = str(self.meta(f"/{post.address}/")["og:image"]).rpartition("/")[2]
        file = folder / key
        self.assertTrue(file.exists())

        tasks.prune_cards.call()
        self.assertTrue(file.exists())
        old = time.time() - 31 * 24 * 60 * 60
        os.utime(file, (old, old))
        tasks.prune_cards.call()
        self.assertFalse(file.exists())
        # It comes back on the next request.
        self.image_of(f"/{post.address}/")
