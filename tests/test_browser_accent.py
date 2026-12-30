# SPDX-License-Identifier: AGPL-3.0-or-later
from playwright.sync_api import expect

from tests.browser import BrowserTestCase

# Computed colours arrive as oklch(); a canvas turns them into comparable numbers.
CONTRAST = """(element) => {
    const luminance = (color) => {
        const context = new OffscreenCanvas(1, 1).getContext('2d');
        context.fillStyle = color;
        context.fillRect(0, 0, 1, 1);
        const [r, g, b] = [...context.getImageData(0, 0, 1, 1).data].slice(0, 3)
            .map((value) => value / 255)
            .map((value) => value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4);
        return 0.2126 * r + 0.7152 * g + 0.0722 * b;
    };
    const style = getComputedStyle(element);
    const values = [luminance(style.color), luminance(style.backgroundColor)].sort((a, b) => b - a);
    return (values[0] + 0.05) / (values[1] + 0.05);
}"""


class AccentTest(BrowserTestCase):
    def test_the_button_and_errors_differ_and_stay_readable(self):
        backgrounds = set()
        for scheme in ("light", "dark"):
            with self.subTest(scheme=scheme):
                self.page.emulate_media(color_scheme=scheme)
                self.page.goto(self.url("/studio/login/"))
                button = self.page.locator("[data-passkey-button]")

                # A copy: passkeys.mjs writes into the original whenever a ceremony fails.
                self.page.locator("[data-passkey-message]").evaluate(
                    "(element) => { const copy = document.createElement('p');"
                    " copy.id = 'copy'; copy.className = element.className; element.after(copy); }"
                )
                message = self.page.locator("#copy")

                accent = self.page.evaluate(
                    "getComputedStyle(document.documentElement).getPropertyValue('--color-accent')"
                )
                self.assertTrue(accent)
                expect(message).to_be_hidden()

                message.evaluate("(element) => { element.textContent = 'Refused.'; }")
                expect(message).to_be_visible()

                for element in (button, message):
                    self.assertGreaterEqual(element.evaluate(CONTRAST), 4.5)
                    backgrounds.add(
                        element.evaluate("(element) => getComputedStyle(element).backgroundColor")
                    )

        self.assertEqual(len(backgrounds), 4)
