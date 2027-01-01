# SPDX-License-Identifier: AGPL-3.0-or-later
"""The button that copies the code of a post, on the blog."""

from collections.abc import Generator
from contextlib import contextmanager
from urllib.parse import urlsplit

from django.conf import settings
from django.test import override_settings
from playwright.sync_api import Locator, expect

from chapisho import theme
from chapisho.models import Domain, Post, Site
from tests.browser import BrowserTestCase
from tests.entries import make_entry
from tests.test_content import document, node, text

LONG = f"print({'1234567890 ' * 30!r})"
LINES = ("def add(a, b):", "    return a < b", "", LONG)
# Instead of the clipboard, which needs a permission that only Chromium can give.
CLIPBOARD = """
window.copied = [];
Object.defineProperty(navigator, "clipboard", {
    value: { writeText: async (text) => void copied.push(text) },
});
"""


def code(*lines: str, **fields: str) -> dict:
    parts: list[dict] = []
    for line in lines:
        parts += [text(line), {"type": "linebreak"}]
    return node("code", *parts[:-1], **fields)


@override_settings(ROOT_URLCONF="chapisho.urls")
class CopyCodeTest(BrowserTestCase):
    def setUp(self):
        super().setUp()
        self.site = Site.objects.create(name="Ada", slug="ada")
        Domain.objects.create(site=self.site, host="ada.localhost", is_primary=True)
        self.blog = f"http://ada.localhost:{urlsplit(self.live_server_url).port}"
        self.button = self.page.get_by_role("button", name="Copy the code")

    def show(self, *blocks: dict, **fields: str) -> None:
        post = make_entry(Post, site=self.site, draft__content=document(*blocks), **fields)
        post.publish()
        self.page.goto(f"{self.blog}/{post.address}/")

    @contextmanager
    def theme(self, name: str) -> Generator[None]:
        """This theme, with the policy that a browser gets outside of the tests."""

        Site.objects.filter(pk=self.site.pk).update(theme=name)
        policy = self.settings(SECURE_CSP=settings.CONTENT_SECURITY_POLICY)
        with self.subTest(theme=name), policy:
            yield

    def edge(self, button: Locator) -> float:
        """The space between the button and the right edge of its code."""

        return button.evaluate(
            "(button) => button.closest('pre').getBoundingClientRect().right"
            " - button.getBoundingClientRect().right"
        )

    def test_a_click_copies_the_code_as_it_was_written(self):
        self.context.add_init_script(CLIPBOARD)
        for name in theme.names():
            with self.theme(name):
                self.show(code(*LINES, language="python"), code("x"), slug=f"on-{name}")
                expect(self.button).to_have_count(2)
                first = self.page.locator("pre").first
                first.get_by_role("button").click()
                expect(first.get_by_role("status")).to_have_text("Copied")
                first.get_by_role("button").click()
                self.button.last.click()
                whole = "\n".join(LINES)
                self.assertEqual(self.page.evaluate("copied"), [whole, whole, "x"])

                # The sign and the message go away after a moment.
                expect(first.get_by_role("status")).to_be_empty()
                expect(self.button).to_have_count(2)

    def test_the_button_stays_at_the_edge_while_the_code_scrolls(self):
        for name in theme.names():
            with self.theme(name):
                self.show(code(*LINES), code("x"), slug=f"on-{name}")
                block = self.page.locator("pre").first
                expect(self.button).to_have_count(2)
                before = self.edge(self.button.first)
                self.assertGreaterEqual(before, 0)
                self.assertLess(before, 24)
                self.assertAlmostEqual(before, self.edge(self.button.last), delta=1)

                block.evaluate("(block) => block.scrollTo(200, 0)")
                self.assertEqual(block.evaluate("(block) => block.scrollLeft"), 200)
                self.assertAlmostEqual(self.edge(self.button.first), before, delta=1)

    def test_the_code_cuts_nothing_off_the_button(self):
        for name in theme.names():
            with self.theme(name):
                self.show(code("x"), slug=f"on-{name}")
                block, button = self.page.locator("pre").bounding_box(), self.button.bounding_box()
                assert block and button
                self.assertGreaterEqual(button["y"], block["y"])
                self.assertLessEqual(button["y"] + button["height"], block["y"] + block["height"])

    def test_the_button_moves_no_line(self):
        sizes = (
            "(blocks) => blocks.map((block) =>"
            " [block.offsetHeight, block.scrollHeight - block.clientHeight])"
        )
        for name in theme.names():
            with self.theme(name):
                blocks = self.page.locator("pre")
                self.show(code(*LINES), code("x"), slug=f"on-{name}")
                expect(self.button).to_have_count(2)
                found = blocks.evaluate_all(sizes)
                self.page.evaluate(
                    "document.querySelectorAll('.copy-code').forEach((each) => each.remove())"
                )
                self.assertEqual(found, blocks.evaluate_all(sizes))
                self.assertEqual([each[1] for each in found], [0, 0])

    def test_a_browser_without_a_clipboard_shows_no_button(self):
        # As on a blog without HTTPS.
        self.context.add_init_script(
            'Object.defineProperty(navigator, "clipboard", { value: undefined });'
        )
        self.show(code("x"))
        self.page.wait_for_load_state("networkidle")
        expect(self.page.locator("pre")).to_have_text("x")
        expect(self.button).to_have_count(0)
