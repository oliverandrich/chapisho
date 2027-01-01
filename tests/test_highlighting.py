# SPDX-License-Identifier: AGPL-3.0-or-later
import html
import time

from unittest import mock

from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils.html import strip_tags
from model_bakery import baker

from chapisho import content, highlighting
from chapisho.models import Membership, Site, User
from tests.test_content import document, node, text


def code_block(value: str, language: str | None = "python") -> dict:
    return node("code", text(value), language=language)


def shown(*blocks: dict) -> str:
    return content.render(document(*blocks), {}, on_page=True)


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


class EditorTest(TestCase):
    def setUp(self):
        site = Site.objects.create(name="Ada", slug="ada")
        user = baker.make(User)
        baker.make(Membership, user=user, site=site, role="contributor")
        self.client.force_login(user)

    def parts(self, code: str, language: str) -> list:
        data = {"code": code, "language": language}
        response = self.client.post(reverse("highlight_code", args=["ada"]), data)
        self.assertEqual(response.status_code, 200)
        return response.json()["parts"]

    def test_the_editor_gets_the_kind_and_the_text_of_each_part(self):
        self.assertEqual(
            self.parts('if a:\r\n  "é😀"', "py"),
            [["keyword", "if"], ["", " a:\n  "], ["string", '"é😀"']],
        )

    def test_the_editor_gets_no_parts_where_the_blog_shows_none(self):
        long = "x = 1\n" * (highlighting.MAX_BLOCK // 6 + 1)
        for code, language in (("if a", ""), ("if a", "klingon"), (long, "python")):
            with self.subTest(language, length=len(code)):
                self.assertEqual(self.parts(code, language), [])
