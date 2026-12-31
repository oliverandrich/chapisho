# SPDX-License-Identifier: AGPL-3.0-or-later
"""The panel with the details beside the editor."""

from time import sleep

from playwright.sync_api import Locator, expect

from tests.utils import stored_image
from chapisho.models import Membership
from tests.test_browser_editor import EditorCase
from tests.test_images import image_file
from tests.test_media import showing, single


class DetailsTest(EditorCase):
    def setUp(self):
        super().setUp()
        self.panel = self.page.get_by_role("complementary", name="Details")
        self.header = self.page.get_by_role("banner")
        self.opener = self.header.get_by_role("button", name="Details")

    def box(self, element: Locator) -> tuple[float, float]:
        """The left and the right edge."""

        found = element.bounding_box()
        assert found
        return found["x"], found["x"] + found["width"]

    def resize(self, width: int) -> None:
        self.page.set_viewport_size({"width": width, "height": 800})

    def toggle(self, *, is_open: bool) -> None:
        self.opener.click()
        expect(self.panel).to_be_visible(visible=is_open)
        self.still()

    def still(self) -> None:
        """Wait for the end of each movement."""

        self.page.wait_for_function(
            "() => document.getAnimations().every((each) => each.playState !== 'running'"
            " || each.effect.getTiming().iterations === Infinity)"
        )

    def test_the_panel_stays_until_somebody_closes_it(self):
        self.new_post()
        self.toggle(is_open=True)
        self.text.click()
        self.page.keyboard.type("Some words")
        self.page.keyboard.press("Escape")
        expect(self.panel).to_be_visible()
        expect(self.text).to_contain_text("Some words")

        self.panel.get_by_role("button", name="Close").click()
        expect(self.panel).to_be_hidden()
        self.toggle(is_open=True)
        self.toggle(is_open=False)

    def test_the_panel_is_open_again_after_saving(self):
        post = self.new_post()
        self.text.click()
        self.page.keyboard.type("Some words")
        self.toggle(is_open=True)
        # Without scripts of the page, since it must not come in anew.
        self.page.route("**/page.mjs", lambda route: (sleep(0.5), route.continue_()))
        for name, message in (
            ("Publish", "Published."),
            ("Unpublish", "This is a draft again."),
        ):
            with self.subTest(name):
                expect(self.text).to_have_attribute("contenteditable", "true")
                self.panel.get_by_role("button", name=name, exact=True).click()
                expect(self.page.locator("p[role=status]")).to_contain_text(message)
                expect(self.panel).to_be_visible()
                self.assertEqual(self.box(self.panel)[1], 1280)

        # Another post has its own state.
        other = self.new_post()
        expect(self.panel).to_be_hidden()
        self.open(post)
        expect(self.panel).to_be_visible()
        self.panel.get_by_role("button", name="Close").click()
        expect(self.panel).to_be_hidden()
        self.page.reload()
        expect(self.text).to_have_attribute("contenteditable", "true")
        expect(self.panel).to_be_hidden()
        self.assertNotEqual(post, other)

    def test_a_narrow_window_shows_the_message_after_saving(self):
        self.new_post()
        self.text.click()
        self.page.keyboard.type("Some words")
        self.resize(390)
        self.toggle(is_open=True)
        self.panel.get_by_role("button", name="Publish").click()
        expect(self.page.locator("p[role=status]")).to_have_text("Published.")
        expect(self.text).to_have_attribute("contenteditable", "true")
        expect(self.panel).to_be_hidden()

    def test_the_text_stays_in_the_middle_of_the_window(self):
        self.new_post()
        self.text.click()
        self.page.keyboard.type("Some words")
        line = self.text.locator("p").first
        title = self.page.get_by_label("Title")
        # Above 1536 pixels there is room beside the text. The panel has a width of 384.
        for width, moves in ((1800, False), (1536, False), (1400, True), (1152, True)):
            with self.subTest(width=width):
                self.resize(width)
                before = self.box(line)
                self.toggle(is_open=True)
                after = self.box(line)
                panel = self.box(self.panel)

                self.assertEqual(panel[1], width)
                self.assertEqual(after != before, moves)
                self.assertEqual(after[1] - after[0], 720)
                self.assertEqual(self.box(title), after)
                if moves:
                    # No further than needed.
                    self.assertAlmostEqual(after[1], panel[0] - 24, delta=1)
                self.assertLessEqual(self.box(self.header)[1], panel[0] + 1)

                self.toggle(is_open=False)
                self.assertEqual(self.box(line), before)
                self.assertEqual(self.box(self.header), (0, width))

    def test_wide_and_full_images_end_at_the_panel(self):
        image = stored_image(self.site, self.user, image_file((2400, 900)))
        post = self.new_post()
        for size in ("wide", "full"):
            post.draft.content = showing(
                single(image)["root"]["children"][0] | {"size": size},
                {"type": "paragraph", "children": [{"type": "text", "text": "Words"}]},
            )
            post.draft.save()
            self.page.goto(self.url(f"/studio/sites/ada/posts/{post.pk}/"))
            block = self.text.locator("[data-size]")
            for width in (2000, 1836, 1500, 1200):
                with self.subTest(size=size, width=width):
                    self.resize(width)
                    self.toggle(is_open=True)
                    left, right = self.box(block)
                    start = self.box(self.panel)[0]
                    if size == "full":
                        self.assertAlmostEqual(left, 0, delta=1)
                        self.assertAlmostEqual(right, start, delta=1)
                    else:
                        self.assertLessEqual(right, start - 23)
                        middle = sum(self.box(self.text.locator("p").first)) / 2
                        self.assertAlmostEqual((left + right) / 2, middle, delta=1)
                    self.toggle(is_open=False)

    def test_the_bar_of_a_block_moves_with_it(self):
        image = stored_image(self.site, self.user, image_file((2400, 900)))
        post = self.new_post()
        for size in ("full", "wide"):
            with self.subTest(size=size):
                block = single(image)["root"]["children"][0] | {"size": size}
                post.draft.content = showing(block)
                post.draft.save()
                self.page.goto(self.url(f"/studio/sites/ada/posts/{post.pk}/"))
                self.resize(1600)
                figure = self.text.locator("[data-size]")
                figure.locator("img").click()
                bar = self.page.get_by_role("toolbar", name="Block").locator("visible=true")
                self.toggle(is_open=True)
                self.assertAlmostEqual(sum(self.box(bar)) / 2, sum(self.box(figure)) / 2, delta=1)
                self.toggle(is_open=False)

    def test_the_bar_of_code_moves_with_it(self):
        self.new_post()
        self.resize(1400)
        self.text.click()
        self.insert("code")
        self.page.keyboard.type("x = 1")
        code = self.text.locator("code").first
        code.hover()
        bar = self.page.get_by_role("toolbar", name="Block").locator("visible=true")
        bar.get_by_role("button", name="Wide").click()
        for is_open in (True, False):
            self.toggle(is_open=is_open)
            code.click()
            self.assertAlmostEqual(sum(self.box(bar)) / 2, sum(self.box(code)) / 2, delta=1)

    def test_a_narrow_window_shows_the_panel_above_the_text(self):
        self.new_post()
        for width in (1100, 390):
            with self.subTest(width=width):
                self.resize(width)
                before = self.box(self.text)
                self.toggle(is_open=True)
                self.assertEqual(self.box(self.text), before)
                self.assertAlmostEqual(self.box(self.panel)[0], max(width - 384, 0), delta=1)
                self.panel.get_by_role("button", name="Close").click()
                expect(self.panel).to_be_hidden()

    def test_the_preview_follows_the_text(self):
        self.new_post()
        self.toggle(is_open=True)
        section = self.page.get_by_role("region", name="When shared")
        self.page.get_by_label("Title", exact=True).fill("Morning fog")
        expect(section.locator("figure")).to_contain_text("Morning fog")

    def test_the_header_repeats_no_button_of_the_panel(self):
        post = self.new_post()
        for name in ("Publish", "Update"):
            with self.subTest(name):
                if name == "Update":
                    post.publish()
                self.open(post)
                button = self.header.get_by_role("button", name=name)
                expect(button).to_be_visible()
                self.toggle(is_open=True)
                expect(button).to_be_hidden()
                expect(self.panel.get_by_role("button", name=name, exact=True)).to_be_visible()
                self.toggle(is_open=False)
                expect(button).to_be_visible()

    def test_contributors_can_submit_beside_the_open_panel(self):
        Membership.objects.update(role="contributor")
        self.new_post()
        self.toggle(is_open=True)
        # The panel has no such button.
        expect(self.header.get_by_role("button", name="Submit for review")).to_be_visible()

    def test_the_toolbar_ends_at_the_panel(self):
        self.new_post()
        self.resize(1200)
        self.toggle(is_open=True)
        self.text.click()
        self.page.keyboard.type("word " * 14 + "last")
        for _ in range(4):
            self.page.keyboard.press("Shift+ArrowLeft")
        bar = self.page.get_by_role("toolbar", name="Format").locator("visible=true")
        self.assertLessEqual(self.box(bar)[1], self.box(self.panel)[0] - 8)
