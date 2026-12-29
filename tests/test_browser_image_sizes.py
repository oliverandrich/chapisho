# SPDX-License-Identifier: AGPL-3.0-or-later
"""An image smaller than its place stays sharp: no page shows it larger than it is."""

from urllib.parse import urlsplit

from django.utils import timezone
from playwright.sync_api import Locator, expect

from chapisho.models import Domain, Image, Site
from tests.test_browser_editor import EditorCase
from tests.test_media import showing
from tests.utils import image_file, stored_image

SIZES = ("regular", "wide", "full")


class ImageSizeTest(EditorCase):
    def setUp(self):
        super().setUp()
        Site.objects.filter(pk=self.site.pk).update(shows_covers=True)
        self.page.set_viewport_size({"width": 1400, "height": 1000})

    def image(self, width: int, height: int) -> Image:
        image = stored_image(self.site, self.user, image_file((width, height)))
        image.refresh_from_db()
        # The variants for a page arrive with a `sizes`, which must not enlarge the image either.
        self.assertTrue(image.has_variants)
        return image

    def box(self, locator: Locator) -> tuple[float, float, float, float]:
        box = locator.bounding_box()
        assert box
        return box["x"], box["y"], box["width"], box["height"]

    def assert_own_size(self, image: Locator, around: Locator) -> None:
        expect(image).not_to_have_js_property("naturalWidth", 0)
        x, _, width, height = self.box(image)
        self.assertEqual((round(width), round(height)), (300, 300))
        left, _, room, _ = self.box(around)
        self.assertAlmostEqual(x + width / 2, left + room / 2, delta=1)

    def test_the_blog(self):
        Domain.objects.create(site=self.site, host="ada.localhost", is_primary=True)
        small, large = self.image(300, 300), self.image(1600, 400)
        post = self.new_post()
        post.title, post.slug, post.cover = "Fog", "fog", {"image": small.pk, "caption": ""}
        blocks = [{"type": "image", "image": small.pk, "size": size} for size in SIZES]
        post.content = showing(
            *blocks,
            {"type": "image", "image": large.pk, "size": "wide"},
            {"type": "gallery", "images": [{"image": small.pk}]},
        )
        post.publish(timezone.now())
        port = urlsplit(self.live_server_url).port
        self.page.goto(f"http://ada.localhost:{port}/{post.address}/")

        figures = self.page.get_by_role("article").get_by_role("figure")
        expect(figures).to_have_count(6)
        for number, name in enumerate(("cover", *SIZES)):
            with self.subTest(name):
                figure = figures.nth(number)
                figure.scroll_into_view_if_needed()
                self.assert_own_size(figure.locator("img"), figure)

        # A large one fills its place, and a gallery sets the size of its images itself.
        for number in (4, 5):
            figure = figures.nth(number)
            self.assertEqual(self.box(figure.locator("img"))[2], self.box(figure)[2])

    def test_the_editor(self):
        small, large = self.image(300, 300), self.image(1600, 400)
        post = self.new_post()
        post.cover = {"image": small.pk, "caption": ""}
        post.content = showing(
            *({"type": "image", "image": small.pk, "size": size} for size in SIZES),
            {"type": "image", "image": large.pk},
        )
        post.save()
        self.open(post)
        blocks = self.text.locator("[data-block=image]")
        expect(blocks).to_have_count(4)
        places = [self.page.get_by_role("region", name="Cover image")]
        places += [blocks.nth(number) for number in range(len(SIZES))]
        for name, place in zip(("cover", *SIZES), places, strict=True):
            with self.subTest(name):
                image = place.locator("img")
                image.scroll_into_view_if_needed()
                self.assert_own_size(image, place)
                # The label lies on the image, not beside it.
                x, y, width, height = self.box(image)
                left, top, room, line = self.box(
                    place.get_by_role("button", name="Alt text missing")
                )
                self.assertTrue(x < left and left + room < x + width)
                self.assertTrue(y < top and top + line < y + height)

        self.assertEqual(self.box(blocks.last.locator("img"))[2], self.box(blocks.last)[2])

    def test_the_dialog(self):
        post = self.new_post()
        post.content = showing({"type": "image", "image": self.image(300, 300).pk})
        post.save()
        self.open(post)
        self.text.get_by_role("button", name="Alt text missing").click()
        dialog = self.page.get_by_role("dialog", name="Image")
        area = dialog.locator("picture")
        self.assert_own_size(area.locator("img"), area)

        # The area is as high as the form, whose description keeps its usual height.
        _, top, _, height = self.box(area)
        _, y, _, tall = self.box(area.locator("img"))
        self.assertAlmostEqual(y + tall / 2, top + height / 2, delta=1)
        _, last, _, line = self.box(dialog.get_by_label("Link of the credit"))
        self.assertAlmostEqual(last + line, top + height, delta=1)
        self.assertLess(self.box(dialog.get_by_label("Description"))[3], 200)
