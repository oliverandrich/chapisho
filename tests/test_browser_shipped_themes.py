# SPDX-License-Identifier: AGPL-3.0-or-later
"""The layout of the themes Microblog and Photos in Chromium."""

from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from django.test import override_settings
from model_bakery import baker
from playwright.sync_api import FloatRect, Locator, ViewportSize, expect

from chapisho.models import Domain, Post, Site, User
from tests.browser import BrowserTestCase
from tests.entries import make_entry
from tests.test_content import document, paragraph
from tests.utils import image_file, stored_image

DESK = ViewportSize(width=1200, height=900)
PHONE = ViewportSize(width=390, height=844)
OVERFLOW = "document.documentElement.scrollWidth - document.documentElement.clientWidth"


@override_settings(ROOT_URLCONF="chapisho.urls")
class ShippedThemesTest(BrowserTestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        media = override_settings(MEDIA_ROOT=directory.name)
        media.enable()
        self.addCleanup(media.disable)

        super().setUp()
        self.site = Site.objects.create(name="Ada", slug="ada")
        Domain.objects.create(site=self.site, host="ada.localhost", is_primary=True)
        self.blog = f"http://ada.localhost:{urlsplit(self.live_server_url).port}"
        user = baker.make(User)
        images = [
            stored_image(self.site, user, image_file((1600, 1000), red=red)) for red in (50, 200)
        ]
        self.blocks = [{"type": "image", "image": image.pk} for image in images]

        first, second = self.blocks
        self.post = self.published("photo", first, paragraph("Two evenings"), second, title="Sea")
        self.published("photo", first, title="Huts")
        self.published("note", paragraph("Fog until noon"))

    def published(self, kind: str, *blocks: dict, title: str = "") -> Post:
        post = make_entry(
            Post,
            site=self.site,
            kind=kind,
            draft__title=title,
            draft__content=document(*blocks),
        )
        post.publish()
        return post

    def show(self, theme: str, path: str, size: ViewportSize) -> None:
        Site.objects.filter(pk=self.site.pk).update(theme=theme)
        self.page.set_viewport_size(size)
        self.page.goto(f"{self.blog}{path}")

    def wait_for_photo(self) -> None:
        """Without its file, a photo may have no height yet."""

        self.wait_until("document.querySelector('main figure.image img').naturalWidth > 0")

    def box(self, place: Locator) -> FloatRect:
        found = place.bounding_box()
        assert found is not None
        return found

    def test_nothing_is_wider_than_the_window(self):
        for theme in ("microblog", "photos"):
            for path in ("/", f"/{self.post.address}/", "/photos/", "/archive/"):
                for size in (DESK, PHONE):
                    with self.subTest(theme, path=path, width=size["width"]):
                        self.show(theme, path, size)
                        self.assertEqual(self.page.evaluate(OVERFLOW), 0)

    def test_the_grid_has_three_squares_in_a_row(self):
        for size in (DESK, PHONE):
            with self.subTest(width=size["width"]):
                self.show("photos", "/", size)
                tiles = self.page.locator("main li > a")
                expect(tiles).to_have_count(3)

                boxes = [self.box(tile) for tile in tiles.all()]

                self.assertEqual(len({round(each["y"]) for each in boxes}), 1)
                for each in boxes:
                    self.assertAlmostEqual(each["width"], each["height"], delta=1)

    def test_a_tile_says_what_it_leads_to(self):
        self.show("photos", "/", DESK)

        expect(self.page.get_by_role("link", name="Fog until noon")).to_be_visible()
        expect(self.page.get_by_role("link", name="Sea 2 images")).to_be_visible()
        expect(self.page.get_by_role("link", name="Huts", exact=True)).to_be_visible()

    def test_the_text_stands_beside_the_photo_and_below_it_on_a_phone(self):
        path = f"/{self.post.address}/"
        self.show("photos", path, DESK)
        self.wait_for_photo()
        photos = self.page.locator("main figure.image")
        title = self.page.get_by_role("heading", name="Sea")
        words = self.page.get_by_text("Two evenings")

        photo, head, text = self.box(photos.first), self.box(title), self.box(words)
        self.assertAlmostEqual(photo["y"], head["y"], delta=8)
        self.assertGreater(head["x"], photo["x"] + photo["width"])
        self.assertGreater(text["x"], photo["x"] + photo["width"])
        self.assertLess(text["y"], photo["y"] + photo["height"])

        self.show("photos", path, PHONE)
        self.wait_for_photo()
        photo, head, text = self.box(photos.first), self.box(title), self.box(words)
        self.assertEqual((photo["x"], photo["width"]), (0, PHONE["width"]))
        self.assertLess(head["y"], photo["y"])
        self.assertGreaterEqual(text["y"], photo["y"] + photo["height"])
