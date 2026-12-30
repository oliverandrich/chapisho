# SPDX-License-Identifier: AGPL-3.0-or-later
import html
import re
import time

from unittest import mock

from django.test import SimpleTestCase
from django.utils.html import strip_tags

from chapisho import content, highlighting, theme
from tests.test_content import document, node, text


def code_block(value: str, language: str | None = "python") -> dict:
    return node("code", text(value), language=language)


def shown(*blocks: dict) -> str:
    return content.render(document(*blocks), {}, on_page=True)


def luminance(color: str) -> float:
    digits = color.removeprefix("#")
    if len(digits) == 3:
        digits = "".join(digit * 2 for digit in digits)

    parts = [int(digits[at : at + 2], 16) / 255 for at in (0, 2, 4)]
    red, green, blue = (
        part / 12.92 if part <= 0.04045 else ((part + 0.055) / 1.055) ** 2.4 for part in parts
    )
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast(one: str, other: str) -> float:
    low, high = sorted((luminance(one), luminance(other)))
    return (high + 0.05) / (low + 0.05)


class HighlightingTest(SimpleTestCase):
    def test_the_parts_of_code_get_classes(self):
        self.assertEqual(
            shown(code_block('if a: # <b>\n  return "x"')),
            '<pre><code class="language-python"><span class="code-keyword">if</span> a: '
            '<span class="code-comment"># &lt;b&gt;</span>\n'
            '  <span class="code-keyword">return</span> <span class="code-string">"x"</span>'
            "</code></pre>".replace('"x"', "&quot;x&quot;"),
        )

    def test_short_names_of_a_language_work(self):
        for language in ("py", "js", "sh", "yml", "c++", "ts"):
            with self.subTest(language):
                self.assertIn("code-", shown(code_block('"x" # y // z', language)))

    def test_php_needs_no_opening_tag(self):
        for code in ("return 1;", "<?php\nreturn 1;"):
            with self.subTest(code):
                self.assertIn('<span class="code-keyword">return', shown(code_block(code, "php")))

    def test_without_a_known_language_code_stays_plain(self):
        for language in (None, "", "klingon", "ng2", "python onclick"):
            with self.subTest(language):
                self.assertNotIn("<span", shown(code_block("if a: pass", language)))

    def test_no_language_changes_the_code(self):
        code = "\n\n  <a b=\"c\">&amp; 'd'\t#e\n\n/* f */ -- g\n$h = {i: [1, 2.5]}; é😀\n\n"
        for language in highlighting.LANGUAGES:
            for value in (code, "", "\n", "x"):
                with self.subTest(language, value=value):
                    found = shown(code_block(value, language))
                    self.assertEqual(html.unescape(strip_tags(found)), value)

    def test_no_language_is_slow(self):
        # Each part repeated is slow for some lexer of Pygments. A short limit leaves the time
        # of the longest token, which no limit ends.
        self.enterContext(mock.patch.object(highlighting, "MAX_SECONDS", 0.01))
        patterns = [("", part) for part in ("//", "$", "&", "#{", "<<a\n", "{%")]
        patterns += [("int ", " "), ("int ", "//\\\n"), ("{{", '"a\\'), ("<a ", " ")]
        for language in highlighting.LANGUAGES:
            for first, part in patterns:
                with self.subTest(language, first=first, part=part):
                    code = first + part * ((highlighting.MAX_BLOCK - len(first)) // len(part))
                    start = time.thread_time()
                    highlighting.find_tokens(code, language)
                    self.assertLess(time.thread_time() - start, 1)

    def test_slow_code_stays_plain_and_ends_the_work_for_its_entry(self):
        self.addCleanup(highlighting.highlight.cache_clear)
        self.enterContext(mock.patch.object(highlighting, "MAX_SECONDS", 0))
        found = shown(code_block("slow = 1"), code_block("return 2"))
        self.assertEqual(strip_tags(found), "slow = 1return 2")
        self.assertNotIn("<span", found)

    def test_a_second_view_does_not_find_the_parts_again(self):
        first = shown(code_block("seen = 1"))
        with mock.patch.object(highlighting, "find_tokens") as find_tokens:
            self.assertEqual(shown(code_block("seen = 1")), first)
        find_tokens.assert_not_called()

    def test_long_code_stays_plain(self):
        long = "x = 1\n" * (highlighting.MAX_BLOCK // 6)
        self.assertIn("<span", shown(code_block(long)))
        self.assertNotIn("<span", shown(code_block(long + "x = 1\n")))

        blocks = highlighting.MAX_CODE // len(long)
        found = shown(*[code_block(long)] * (blocks + 1))
        self.assertEqual(found.count("<span"), shown(code_block(long)).count("<span") * blocks)

    def test_the_colors_are_readable(self):
        css = (theme.THEMES / "default/assets/theme.css").read_text()
        # The defaults of the settings.
        css = re.sub(r"var\(--setting-[a-z-]+, (#\w+)\)", r"\1", css)
        colors = dict(re.findall(r"--([a-z-]+): light-dark\((#\w+, #\w+)\)", css))
        grounds = colors["soft"].split(", ")
        for kind in highlighting.KINDS:
            with self.subTest(kind):
                found = re.search(rf"\.code-{kind}\b[^{{]*{{ color: var\(--([a-z-]+)\)", css)
                assert found
                for color, ground in zip(colors[found[1]].split(", "), grounds, strict=True):
                    self.assertGreaterEqual(contrast(color, ground), 4.5)
