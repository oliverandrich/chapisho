# SPDX-License-Identifier: AGPL-3.0-or-later
"""The images of a post, large and one after another, in Chromium."""

from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from django.conf import settings
from django.test import override_settings
from model_bakery import baker
from playwright.sync_api import Locator, expect

from chapisho import theme
from chapisho.models import Domain, Image, Membership, Post, Site, User
from tests.entries import make_entry
from tests.browser import BrowserTestCase
from tests.test_media import showing
from tests.utils import image_file, stored_image


@override_settings(ROOT_URLCONF="chapisho.urls")
class LightboxTest(BrowserTestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        media = override_settings(MEDIA_ROOT=directory.name)
        media.enable()
        self.addCleanup(media.disable)

        super().setUp()
        self.site = Site.objects.create(name="Ada", slug="ada", shows_covers=True)
        Domain.objects.create(site=self.site, host="ada.localhost", is_primary=True)
        self.user = baker.make(User)
        baker.make(Membership, user=self.user, site=self.site, role="editor")
        self.blog = f"http://ada.localhost:{urlsplit(self.live_server_url).port}"
        self.sea = self.image(1, (1600, 400), alt="Waves <1>", credit="Ada")
        self.wood = self.image(2, (300, 1200), alt="Trees", credit="Bob")
        Image.objects.filter(pk=self.wood.pk).update(credit_url="https://bob.example/")
        self.hill = self.image(3, (60, 40))

    def image(self, red: int, size: tuple[int, int], **texts: str) -> Image:
        image = stored_image(self.site, self.user, image_file(size, red=red * 40))
        Image.objects.filter(pk=image.pk).update(**texts)
        return image

    def published(self, *blocks: dict, **fields) -> Post:
        post = make_entry(Post, site=self.site, draft__content=showing(*blocks), **fields)
        post.publish()
        return post

    def gallery(self) -> dict:
        items = [{"image": image.pk} for image in (self.sea, self.wood, self.hill)]
        return {"type": "gallery", "images": items, "caption": "Three walks"}

    @property
    def box(self) -> Locator:
        return self.page.get_by_role("dialog", name="Images")

    def opener(self, name: str) -> Locator:
        return self.page.get_by_role("button", name=name)

    def words(self) -> list[str]:
        """The lines below the image that somebody sees."""

        slide = self.box.locator(".lightbox-slide").filter(visible=True)
        shown = slide.evaluate_all(
            """(slides) => slides.find((slide) =>
                Math.abs(slide.getBoundingClientRect().left) < 2)?.innerText ?? "" """
        )
        return [line for line in shown.split("\n") if line]

    def expect_place(self, place: str) -> None:
        expect(self.box.get_by_text(place, exact=True)).to_be_visible()
        number = int(place.partition(" ")[0]) - 1
        slide = self.box.locator(".lightbox-slide").nth(number)
        # The strip may still move.
        expect(slide).to_be_in_viewport(ratio=0.99)

    def test_readers_leaf_through_the_images_of_a_post(self):
        for name in theme.names():
            with (
                self.subTest(theme=name),
                self.settings(SECURE_CSP=settings.CONTENT_SECURITY_POLICY),
            ):
                Site.objects.filter(pk=self.site.pk).update(theme=name)
                cover = {"image": self.hill.pk, "caption": "Above"}
                single = {"type": "image", "image": self.wood.pk, "caption": "In the wood"}
                post = self.published(
                    self.gallery(),
                    single,
                    draft__title="Walks",
                    slug=f"on-{name}",
                    draft__cover=cover,
                )
                self.page.goto(f"{self.blog}/{post.address}/")
                expect(self.page.locator("[aria-haspopup=dialog]")).to_have_count(5)

                self.opener("Waves").click()
                self.expect_place("2 / 5")
                self.assertEqual(self.words(), ["Three walks", "Waves <1>", "Photo: Ada"])
                self.box.get_by_role("button", name="Next image").click()
                self.expect_place("3 / 5")
                self.assertEqual(self.words(), ["Three walks", "Trees", "Photo: Bob"])
                link = self.box.get_by_role("link", name="Bob").first
                expect(link).to_have_attribute("href", "https://bob.example/")
                # Somebody may press a key again before the strip has moved.
                self.page.keyboard.press("ArrowRight")
                self.page.keyboard.press("ArrowRight")
                self.expect_place("5 / 5")
                # The caption stands in place of the description.
                self.assertEqual(self.words(), ["In the wood", "Photo: Bob"])

                self.page.keyboard.press("ArrowRight")
                self.expect_place("5 / 5")
                for _step in range(4):
                    self.page.keyboard.press("ArrowLeft")
                self.expect_place("1 / 5")
                self.assertEqual(self.words(), ["Above"])
                before = self.box.get_by_role("button", name="Previous image")
                expect(before).to_have_attribute("aria-disabled", "true")

                self.page.keyboard.press("Escape")
                expect(self.box).to_have_count(0)
                expect(self.opener("Waves")).to_be_focused()

    def test_an_image_is_whole_and_no_larger_than_it_is(self):
        post = self.published(self.gallery(), kind="photo")
        self.page.goto(f"{self.blog}/{post.address}/")
        for width, height in ((1200, 800), (390, 700)):
            self.page.set_viewport_size({"width": width, "height": height})
            for place, image in enumerate((self.sea, self.wood, self.hill), 1):
                with self.subTest(width=width, place=place):
                    self.page.locator("[aria-haspopup=dialog]").nth(place - 1).click()
                    self.expect_place(f"{place} / 3")
                    shown = self.box.locator("img").nth(place - 1)
                    expect(shown).to_have_js_property("complete", True)
                    size = shown.bounding_box()
                    assert size is not None
                    caption = self.box.locator("figcaption").nth(place - 1).bounding_box()
                    assert caption is not None
                    self.assertGreaterEqual(size["x"], 0)
                    self.assertLessEqual(size["x"] + size["width"], width)
                    self.assertGreaterEqual(size["y"], 0)
                    self.assertLessEqual(size["y"] + size["height"], caption["y"])
                    self.assertLessEqual(caption["y"] + caption["height"], height)

                    self.assertLessEqual(size["width"], image.width)
                    self.assertGreater(size["height"], 30)
                    ratio = size["width"] / size["height"]
                    self.assertAlmostEqual(ratio * image.height / image.width, 1, delta=0.05)
                    self.page.keyboard.press("Escape")

    def test_a_click_beside_the_image_closes_the_box(self):
        post = self.published(self.gallery(), kind="photo")
        self.page.goto(f"{self.blog}/{post.address}/")

        self.opener("Waves").focus()
        self.page.keyboard.press("Enter")
        self.expect_place("1 / 3")
        self.box.locator("img").first.click()
        self.expect_place("1 / 3")
        self.page.mouse.click(300, 30)
        expect(self.box).to_have_count(0)

        self.opener("Trees").press("Space")
        self.expect_place("2 / 3")
        self.box.get_by_role("button", name="Close").click()
        expect(self.box).to_have_count(0)

    def test_a_swipe_leads_to_the_next_image(self):
        post = self.published(self.gallery(), kind="photo")
        self.page.goto(f"{self.blog}/{post.address}/")
        self.opener("Waves").click()
        self.expect_place("1 / 3")

        self.box.locator(".lightbox-strip").evaluate(
            "(strip) => strip.scrollTo({ left: strip.clientWidth, behavior: 'instant' })"
        )
        self.expect_place("2 / 3")
        self.page.keyboard.press("ArrowRight")
        self.expect_place("3 / 3")

    def test_an_extension_that_expects_elements_does_no_harm(self):
        # The ad blocker Wipr for Safari wraps append() like this, and fails for a text.
        self.page.add_init_script(
            """const { append } = Element.prototype;
            Element.prototype.append = function (...nodes) {
                for (const node of nodes) node.nodeName.toLowerCase();
                append.apply(this, nodes);
            };"""
        )
        post = self.published(self.gallery(), kind="photo")
        self.page.goto(f"{self.blog}/{post.address}/")
        self.opener("Trees").click()
        self.expect_place("2 / 3")
        self.assertEqual(self.words(), ["Three walks", "Trees", "Photo: Bob"])

    def test_a_list_keeps_the_posts_apart(self):
        self.published(self.gallery(), kind="photo")
        self.published({"type": "image", "image": self.sea.pk}, kind="note")
        self.page.goto(f"{self.blog}/")
        expect(self.page.locator("[aria-haspopup=dialog]")).to_have_count(4)

        self.opener("Waves").first.click()
        expect(self.box.locator("img")).to_have_count(1)
        # A single image needs no arrows.
        expect(self.box.get_by_role("button", name="Next image")).to_have_count(0)
        expect(self.box.get_by_text("1 / 1")).to_have_count(0)
        self.page.keyboard.press("Escape")

        self.opener("Waves").last.click()
        self.expect_place("1 / 3")

    def test_images_of_other_blocks_stay_as_they_are(self):
        url = "https://youtu.be/dQw4w9WgXcQ"
        video = {"type": "embed", "url": url, "title": "Film", "image": self.wood.pk}
        code = f'<img src="{self.sea.file.url}" alt="Mine" width="40" height="10">'
        own = {"type": "html", "html": code, "images": [], "size": "regular"}
        card = {"type": "bookmark", "url": "https://b.example/", "title": "B"}
        shown = {"type": "image", "image": self.sea.pk}
        post = self.published(
            video, own, card | {"image": self.hill.pk}, shown, draft__title="Mixed"
        )
        self.page.goto(f"{self.blog}/{post.address}/")
        expect(self.page.locator("[aria-haspopup=dialog]")).to_have_count(1)
