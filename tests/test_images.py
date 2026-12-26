# SPDX-License-Identifier: AGPL-3.0-or-later
import io
import random
from contextlib import suppress
from pathlib import Path
from typing import cast
from unittest import mock

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, TransactionTestCase
from django.urls import reverse
from model_bakery import baker
from PIL import Image as Pillow
from PIL import ImageCms, ImageSequence

from chapisho import images
from chapisho.models import Image, ImageFile, Membership, Site, User

from tests.utils import image_file, stored_image

Role = Membership.Role


def camera_data(orientation: int = 1) -> Pillow.Exif:
    exif = Pillow.Exif()
    exif[0x0112] = orientation
    exif[0x010F] = "SecretCamera"
    exif.get_ifd(0x8825).update({1: "N", 2: (53.0, 33.0, 0.0), 3: "E", 4: (8.0, 34.0, 0.0)})
    return exif


def srgb_profile() -> bytes:
    return ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()


def timing(image: Pillow.Image) -> tuple[list[int], int | None]:
    """The milliseconds of every frame, and how often the animation plays."""

    durations = []
    for frame in ImageSequence.Iterator(image):
        frame.load()
        durations.append(round(frame.info["duration"]))
    return durations, image.info.get("loop")


class CleanUploadTest(SimpleTestCase):
    def test_no_format_keeps_the_location_or_the_camera(self):
        packet = b"<x:xmpmeta xmlns:x='adobe:ns:meta/'>SecretPacket</x:xmpmeta>"
        for kind in ("JPEG", "PNG", "WEBP", "AVIF"):
            with self.subTest(kind):
                # PNG ignores the packet, and only JPEG knows the comment.
                upload = image_file(
                    kind=kind, exif=camera_data(), xmp=packet, comment=b"SecretComment"
                )
                self.assertIn(b"SecretCamera", upload.read())

                cleaned = images.clean_upload(upload).file.read()
                self.assertNotIn(b"Secret", cleaned)

    def test_a_turned_photo_is_stored_upright(self):
        cleaned = images.clean_upload(image_file((40, 30), exif=camera_data(orientation=6)))
        self.assertEqual(Pillow.open(cleaned.file).size, (30, 40))

    def test_the_colour_profile_stays(self):
        profile = srgb_profile()
        cleaned = images.clean_upload(image_file(icc_profile=profile))
        self.assertEqual(Pillow.open(cleaned.file).info["icc_profile"], profile)

    def test_transparency_stays(self):
        upload = image_file(kind="PNG", transparency=(0, 90, 160))
        cleaned = Pillow.open(images.clean_upload(upload).file)
        self.assertEqual(cleaned.convert("RGBA").getpixel((0, 0)), (0, 90, 160, 0))

    def test_a_large_photo_is_scaled_down(self):
        for size, stored in {(3000, 1500): (2560, 1280), (1500, 3000): (1280, 2560)}.items():
            with self.subTest(size):
                cleaned = images.clean_upload(image_file(size))
                self.assertEqual(Pillow.open(cleaned.file).size, stored)

    def test_animations_keep_their_frames(self):
        for kind in ("GIF", "WEBP", "PNG", "AVIF"):
            with self.subTest(kind):
                cleaned = images.clean_upload(image_file(kind=kind, frames=3))
                self.assertTrue(cleaned.is_animated)
                self.assertEqual(getattr(Pillow.open(cleaned.file), "n_frames", 1), 3)

    def test_animations_lose_their_metadata_too(self):
        for kind in ("WEBP", "PNG", "AVIF"):
            with self.subTest(kind):
                upload = image_file(kind=kind, frames=3, exif=camera_data())
                self.assertIn(b"SecretCamera", upload.read())
                self.assertNotIn(b"Secret", images.clean_upload(upload).file.read())

    def test_animations_keep_their_timing(self):
        for kind in ("GIF", "WEBP", "PNG", "AVIF"):
            with self.subTest(kind):
                upload = image_file(kind=kind, frames=3, duration=[200, 300, 500], loop=2)
                cleaned = Pillow.open(images.clean_upload(upload).file)
                self.assertEqual(timing(cleaned), timing(Pillow.open(upload)))
                self.assertEqual(timing(cleaned)[0], [200, 300, 500])

    def test_a_turned_animation_is_stored_upright(self):
        for kind in ("WEBP", "PNG"):
            with self.subTest(kind):
                upload = image_file(kind=kind, frames=2, exif=camera_data(orientation=6))
                self.assertEqual(Pillow.open(images.clean_upload(upload).file).size, (30, 40))

    def test_a_large_animation_is_refused(self):
        with self.assertRaises(ValidationError):
            images.clean_upload(image_file((2561, 10), "GIF", frames=2))

    def test_an_animated_gif_keeps_everything_but_its_metadata(self):
        original = image_file(kind="GIF", frames=3, loop=0).read()
        comment = b"\x21\xfe\x06Secret\x00"
        packet = b"\x21\xff\x0bXMP DataXMP\x06Secret\x00"
        # Behind the header and the global colours, where editors write both.
        start = 13 + 3 * 2 ** ((original[10] & 7) + 1)
        written = original[:start] + comment + packet + original[start:] + b"Secret"

        cleaned = images.clean_upload(SimpleUploadedFile("a.gif", written)).file.read()
        self.assertEqual(cleaned, original)

    def test_a_photo_with_several_pictures_is_no_animation(self):
        # Some phones add a second picture to a JPEG, such as for the depth. Pillow calls it MPO.
        cleaned = images.clean_upload(image_file(kind="MPO", frames=2))
        self.assertFalse(cleaned.is_animated)
        self.assertEqual(
            (cleaned.file.name, Pillow.open(cleaned.file).format), ("image.jpg", "JPEG")
        )

    def test_the_content_decides_about_the_type_not_the_name(self):
        upload = image_file(kind="PNG")
        upload.name = "photo.html"
        self.assertEqual(images.clean_upload(upload).file.name, "image.png")

    def test_a_scan_with_16_bits_keeps_its_greys(self):
        # Browsers and the variants show 8 bits, and Pillow cuts off instead of scaling.
        buffer = io.BytesIO()
        Pillow.new("I;16", (40, 30), 30000).save(buffer, "PNG")
        cleaned = images.clean_upload(SimpleUploadedFile("scan.png", buffer.getvalue()))
        self.assertEqual(Pillow.open(cleaned.file).convert("RGB").getpixel((0, 0)), (117,) * 3)

    def test_a_transparent_grey_with_16_bits_stays_transparent(self):
        scan = Pillow.new("I;16", (40, 30), 30000)
        scan.putpixel((0, 0), 60000)
        buffer = io.BytesIO()
        scan.save(buffer, "PNG", transparency=30000)

        cleaned = images.clean_upload(SimpleUploadedFile("scan.png", buffer.getvalue()))
        alpha = Pillow.open(cleaned.file).getchannel("A")
        self.assertEqual((alpha.getpixel((0, 0)), alpha.getpixel((1, 1))), (255, 0))

    def test_an_animation_keeps_a_transparent_colour(self):
        for mode, colour in (("RGB", (0, 90, 160)), ("L", 71)):
            with self.subTest(mode):
                upload = image_file(kind="PNG", frames=2, mode=mode, transparency=colour)
                before, after = Pillow.open(upload), Pillow.open(images.clean_upload(upload).file)
                expected = before.convert("RGBA").getchannel("A").getextrema()
                self.assertEqual(expected, (0, 0))
                self.assertEqual(after.convert("RGBA").getchannel("A").getextrema(), expected)

    def test_damaged_files_are_refused_in_every_format(self):
        chance = random.Random(1)
        for kind in ("JPEG", "PNG", "WEBP", "AVIF", "GIF"):
            for frames in (1, 3):
                original = image_file(kind=kind, frames=frames if kind != "JPEG" else 1).read()
                for _attempt in range(60):
                    damaged = bytearray(original)
                    for _byte in range(8):
                        damaged[chance.randrange(len(damaged))] = chance.randrange(256)

                    with self.subTest(kind, frames=frames), suppress(ValidationError):
                        images.clean_upload(SimpleUploadedFile("a", bytes(damaged)))

    def test_anything_else_is_refused(self):
        photo = image_file().read()
        wrong = {
            "svg": b"<svg xmlns='http://www.w3.org/2000/svg'/>",
            "html": b"<script>alert(1)</script>",
            "empty": b"",
            "cut off": photo[: len(photo) // 2],
            "another image type": image_file(kind="BMP").read(),
        }
        for name, content in wrong.items():
            with self.subTest(name), self.assertRaises(ValidationError):
                images.clean_upload(SimpleUploadedFile("photo.jpg", content))

    def test_files_that_would_exhaust_the_server_are_refused(self):
        upload = image_file((40, 30))
        for limit, value in (("MAX_BYTES", 10), ("MAX_PIXELS", 40 * 30 - 1)):
            with self.subTest(limit), mock.patch.object(images, limit, value):
                with self.assertRaises(ValidationError):
                    images.clean_upload(upload)

        # All frames of an animation count.
        with mock.patch.object(images, "MAX_PIXELS", 40 * 30 * 2):
            with self.assertRaises(ValidationError):
                images.clean_upload(image_file(kind="WEBP", frames=3))


class StoredImageTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.site, cls.other = (Site.objects.create(name=n, slug=n) for n in ("one", "two"))
        cls.user = baker.make(User)

    def store(self, upload, *, process: bool = True) -> Image:
        with self.captureOnCommitCallbacks(execute=process):
            image = stored_image(self.site, self.user, upload)
        image.refresh_from_db()
        return image

    def test_an_image_gets_variants_without_metadata(self):
        image = self.store(image_file((1000, 500), exif=camera_data()))
        picture = images.picture(image)

        self.assertEqual((image.width, image.height, image.name), (1000, 500, "photo.jpeg"))
        self.assertEqual((picture.src, picture.width, picture.height), (image.file.url, 1000, 500))
        variants = [part.split(" ") for part in picture.srcset.split(", ")]
        self.assertEqual([width for _url, width in variants], ["300w", "600w", "900w"])
        for url, width in variants:
            with self.subTest(width):
                variant = Path(image.file.storage.path(url.removeprefix("/media/")))
                self.assertEqual(f"{Pillow.open(variant).width}w", width)
                self.assertNotIn(b"Secret", variant.read_bytes())

    def test_every_kind_of_colour_gets_variants(self):
        # The variants are converted to sRGB, which fails for a profile that does not fit.
        kinds = [("PNG", mode) for mode in ("RGBA", "P", "L", "LA", "1", "I;16")]
        kinds += [("JPEG", mode) for mode in ("RGB", "L", "CMYK")]
        for kind, mode in kinds:
            for profile in (None, srgb_profile(), b"damaged"):
                with self.subTest(kind, mode=mode, profile=profile and profile[:7]):
                    upload = image_file((400, 300), kind, mode=mode, icc_profile=profile)
                    self.assertTrue(self.store(upload).has_variants)

    def test_a_transparent_colour_stays_transparent_in_the_variants(self):
        upload = image_file(
            (400, 300), "PNG", transparency=(0, 90, 160), icc_profile=srgb_profile()
        )
        image = self.store(upload)
        variant = Pillow.open(Path(image.file.path).with_suffix("") / "300w.avif")
        self.assertEqual(variant.getchannel("A").getextrema(), (0, 0))

    def test_variants_written_after_the_deletion_are_removed(self):
        image = self.store(image_file((1000, 500)))
        folder = Path(image.file.path).with_suffix("")
        file = cast(ImageFile, image.file)
        variants = [variant.deconstruct() for variant in file.get_picture_files_list()]
        Image.objects.filter(pk=image.pk).delete()

        images.mark_processed(None, file_name=str(file.name), new=variants)
        self.assertEqual(list(folder.iterdir()), [])

    def test_a_page_shows_the_original_until_the_variants_exist(self):
        image = self.store(image_file((1000, 500)), process=False)
        self.assertEqual(images.picture(image).srcset, "")

    def test_animated_and_small_images_have_no_variants(self):
        for upload in (image_file((1000, 500), "GIF", frames=2), image_file((40, 30))):
            with self.subTest(upload.name):
                image = self.store(upload)
                self.assertEqual(images.picture(image).srcset, "")
                self.assertFalse(Path(image.file.path).with_suffix("").exists())

    def test_the_address_tells_nothing_and_cannot_be_guessed(self):
        first, second = self.store(image_file()), self.store(image_file(red=90))
        self.assertRegex(first.file.url, r"^/media/images/[\w-]{22}\.jpg$")
        self.assertNotEqual(first.file.url, second.file.url)

    def test_a_content_shows_only_images_of_its_site(self):
        own = self.store(image_file())
        foreign = baker.make(Image, site=self.other, file="x.jpg", width=1, height=1)
        content = {
            "root": {
                "type": "root",
                "children": [
                    {"type": "image", "image": number} for number in (own.pk, foreign.pk, 2**62)
                ],
            }
        }
        self.assertEqual(set(images.pictures(self.site, content)), {own.pk})

    def test_deleting_an_image_or_its_site_deletes_the_files(self):
        for owner in ("image", "site"):
            with self.subTest(owner):
                image = self.store(image_file((1000, 500)))
                original = Path(image.file.path)
                variant = original.with_suffix("") / "300w.avif"
                self.assertTrue(original.exists() and variant.exists())

                with self.captureOnCommitCallbacks(execute=True):
                    (image if owner == "image" else self.site).delete()
                    # A rollback would need them.
                    self.assertTrue(original.exists() and variant.exists())
                self.assertFalse(original.exists() or variant.exists())

    def test_deleting_an_account_keeps_its_images(self):
        image = self.store(image_file())
        User.objects.get(pk=self.user.pk).delete()
        image.refresh_from_db()
        self.assertIsNone(image.uploaded_by)


class VanishedSiteTest(TransactionTestCase):
    def test_an_upload_to_a_site_deleted_meanwhile_leaves_no_file(self):
        site = Site.objects.create(name="one", slug="one")
        user = baker.make(User, is_superuser=True)
        self.client.force_login(user)
        clean_upload = images.clean_upload

        def delete_site(upload):
            Site.objects.filter(pk=site.pk).delete()
            return clean_upload(upload)

        folder = Path(settings.MEDIA_ROOT) / "images"
        before = set(folder.rglob("*"))
        with mock.patch.object(images, "clean_upload", delete_site):
            response = self.client.post(
                reverse("upload_image", args=["one"]), {"file": image_file((1000, 500))}
            )

        self.assertEqual(response.status_code, 404)
        self.assertEqual(set(folder.rglob("*")), before)


class UploadViewTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.site = Site.objects.create(name="one", slug="one")
        cls.user = baker.make(User)
        baker.make(Membership, user=cls.user, site=cls.site, role=Role.CONTRIBUTOR)
        cls.url = reverse("upload_image", args=["one"])

    def setUp(self):
        self.client.force_login(self.user)

    def test_whoever_writes_may_upload(self):
        response = self.client.post(self.url, {"file": image_file((40, 30))})
        image = Image.objects.get()

        self.assertEqual(response.status_code, 201)
        self.assertEqual(
            response.json(),
            {"image": image.pk, "src": image.file.url, "width": 40, "height": 30, "alt": ""},
        )
        self.assertEqual((image.site, image.uploaded_by), (self.site, self.user))

    def test_a_refused_file_is_explained(self):
        response = self.client.post(self.url, {"file": SimpleUploadedFile("a.svg", b"<svg/>")})
        self.assertEqual(response.status_code, 400)
        self.assertIn("JPEG", response.json()["message"])
        self.assertFalse(Image.objects.exists())

    def test_a_request_without_a_file_is_refused(self):
        self.assertEqual(self.client.post(self.url).status_code, 400)
        self.assertEqual(self.client.get(self.url).status_code, 405)

    def test_strangers_and_visitors_upload_nothing(self):
        self.client.force_login(baker.make(User))
        self.assertEqual(self.client.post(self.url, {"file": image_file()}).status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.post(self.url, {"file": image_file()}).status_code, 302)
        self.assertFalse(Image.objects.exists())
