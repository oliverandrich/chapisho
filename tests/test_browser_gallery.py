# SPDX-License-Identifier: AGPL-3.0-or-later
"""Dragging the images of a gallery in the editor."""

from playwright.sync_api import FilePayload, expect

from chapisho.models import Post
from tests.entries import make_entry
from tests.test_browser_editor import EditorCase
from tests.test_media import showing
from tests.utils import image_file, stored_image


# Chrome offers an image of the page as a file too, next to its HTML. Playwright leaves that out.
DROP_OF_THE_PAGE = """() => {
    const data = new DataTransfer();
    data.items.add(new File(["GIF89a"], "a.gif", { type: "image/gif" }));
    data.setData("text/html", "<img>");
    const options = { dataTransfer: data, bubbles: true, cancelable: true };
    document.querySelector("[data-tile]").dispatchEvent(new DragEvent("drop", options));
}"""


class GalleryDragTest(EditorCase):
    def setUp(self):
        super().setUp()
        self.page.set_viewport_size({"width": 1280, "height": 900})
        self.tiles = self.text.locator("[data-tile]")

    def gallery(self, *widths: int) -> Post:
        """A post whose images have the names 0, 1, 2 and so on, and a height of 400."""

        self.names = {}
        items = []
        for name, width in enumerate(widths):
            file = image_file((width, 400), red=name * 20)
            image = stored_image(self.site, self.user, file)
            self.names[image.pk] = name
            items.append({"image": image.pk})

        post = make_entry(
            Post,
            site=self.site,
            author=self.user,
            draft__content=showing({"type": "gallery", "images": items}),
        )
        self.open(post)
        expect(self.tiles).to_have_count(len(widths))
        self.sources = self.shown()
        self.assertEqual(len(set(self.sources)), len(widths))
        return post

    def shown(self) -> list[str]:
        images = self.tiles.locator("img").all()
        return [image.get_attribute("src") or "" for image in images]

    def order(self) -> list[int]:
        """The names of the tiles as the page shows them."""

        return [self.sources.index(source) for source in self.shown()]

    def assert_order(self, *names: int) -> None:
        """Wait for this order."""

        for place, name in enumerate(names):
            image = self.tiles.nth(place).locator("img")
            expect(image).to_have_attribute("src", self.sources[name])

    def stored(self, post: Post) -> list[int]:
        self.saved(post)
        gallery = post.draft.content["root"]["children"][0]
        return [self.names[item["image"]] for item in gallery["images"]]

    def grab(self, name: int) -> None:
        self.tiles.nth(name).locator("img").hover()
        self.page.mouse.down()

    def over(self, place: int, across: float, down: float = 0.5) -> None:
        """Move the pointer to a point of the tile that is at this place now."""

        box = self.tiles.nth(place).bounding_box()
        assert box
        x, y = box["x"] + box["width"] * across, box["y"] + box["height"] * down
        self.page.mouse.move(x, y, steps=8)
        self.rest(x, y)

    def rest(self, x: float, y: float) -> None:
        """Keep the pointer there while the tiles slide.

        Browsers report a dragged image all the time, but Playwright only when the pointer moves.
        """

        for step in range(6):
            self.page.wait_for_timeout(60)
            self.page.mouse.move(x + step % 2, y)

    def test_the_tiles_make_room_before_the_drop(self):
        post = self.gallery(600, 600, 600)
        self.grab(0)
        self.over(1, 0.25)
        self.assertEqual(self.order(), [0, 1, 2])
        self.over(1, 0.75)
        self.assertEqual(self.order(), [1, 0, 2])
        expect(self.tiles.nth(1)).to_have_css("opacity", "0.4")
        self.over(2, 0.75)
        self.assertEqual(self.order(), [1, 2, 0])

        self.page.mouse.up()
        self.assertEqual(self.stored(post), [1, 2, 0])
        self.assertEqual(self.order(), [1, 2, 0])

        # One step takes back the whole way.
        self.page.keyboard.press("ControlOrMeta+z")
        self.assert_order(0, 1, 2)

    def test_a_drop_outside_restores_the_order(self):
        post = self.gallery(600, 600, 600)
        self.grab(2)
        self.over(0, 0.25)
        self.assertEqual(self.order(), [2, 0, 1])

        title = self.page.locator("header").first.bounding_box()
        assert title
        self.page.mouse.move(title["x"] + 300, title["y"] + 10, steps=8)
        self.page.mouse.up()
        self.assert_order(0, 1, 2)
        self.assertEqual(self.stored(post), [0, 1, 2])

    def test_a_resting_pointer_moves_the_tiles_once(self):
        # Of these widths, the rows break elsewhere after the move, and another tile lies below the
        # pointer. Its half would ask for the old order again, and so on.
        self.gallery(900, 300, 1200)
        self.grab(2)
        box = self.tiles.first.locator("..").bounding_box()
        assert box
        x, y = box["x"] + 488, box["y"] + 322
        self.page.mouse.move(x, y, steps=8)
        self.rest(x, y)
        order = self.order()
        self.assertNotEqual(order, [0, 1, 2])

        for _moment in range(3):
            self.rest(x, y)
            self.assertEqual(self.order(), order)
        self.page.mouse.up()

    def test_tiles_below_each_other_move_past_the_middle_of_the_height(self):
        self.page.set_viewport_size({"width": 400, "height": 900})
        post = self.gallery(1200, 1200, 1200)
        self.grab(0)
        self.over(1, 0.25, 0.25)
        self.assertEqual(self.order(), [0, 1, 2])
        self.over(1, 0.25, 0.75)
        self.assertEqual(self.order(), [1, 0, 2])
        self.page.mouse.up()
        self.assertEqual(self.stored(post), [1, 0, 2])

    def test_the_same_image_twice_keeps_its_buttons(self):
        post = self.gallery(600, 300)
        content = post.draft.content
        images = content["root"]["children"][0]["images"]
        images.insert(1, images[0])
        post.draft.save()
        self.open(post)

        # The order looks the same afterwards.
        self.grab(0)
        self.over(1, 0.75)
        self.page.mouse.up()
        self.tiles.nth(1).hover()
        self.tiles.nth(1).get_by_role("button", name="Move right").click()
        self.assertEqual(self.stored(post), [0, 1, 0])

    def test_an_upload_during_a_drag_ends_the_move(self):
        post = self.gallery(600, 600, 600)
        self.grab(0)
        self.over(1, 0.75)
        self.assertEqual(self.order(), [1, 0, 2])

        # The gallery draws its tiles again. The browser still drags the old one.
        photo = image_file((600, 400), red=200).read()
        more: FilePayload = {"name": "a.jpg", "mimeType": "image/jpeg", "buffer": photo}
        self.text.locator("[data-block=gallery] input[type=file]").set_input_files(more)
        expect(self.finished_tiles).to_have_count(4)
        self.page.evaluate(DROP_OF_THE_PAGE)
        self.page.mouse.up()
        self.saved(post)
        images = post.draft.content["root"]["children"][0]["images"]
        self.assertEqual(len(images), 4)
        self.assertEqual([self.names.get(item["image"]) for item in images], [0, 1, 2, None])

        expect(self.text.get_by_role("alert")).to_have_count(0)

        # The next one moves again.
        self.grab(0)
        self.over(1, 0.75)
        self.page.mouse.up()
        self.saved(post)
        images = post.draft.content["root"]["children"][0]["images"]
        self.assertEqual([self.names.get(item["image"]) for item in images], [1, 0, 2, None])
