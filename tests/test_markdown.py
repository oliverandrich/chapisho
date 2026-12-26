# SPDX-License-Identifier: AGPL-3.0-or-later
"""Content as Markdown. The expected texts were checked with a CommonMark parser."""

import time

from dataclasses import replace

from django.test import SimpleTestCase

from chapisho.content import ContentError
from chapisho.markdown import markdown
from tests.test_content import PICTURE, PLAIN, document, node, paragraph, text

BREAK = {"type": "linebreak"}


def link(url: str, *children: dict) -> dict:
    return node("link", *(children or [text("a")]), url=url)


def items(*values: str) -> list[dict]:
    return [node("listitem", text(value)) for value in values]


DESCRIBED = replace(PLAIN, alt="A [cat]")


class MarkdownCase(SimpleTestCase):
    def assert_writes(self, *nodes: dict, expected: str) -> None:
        found = markdown(document(*nodes), {1: PICTURE, 2: DESCRIBED}, "https://ada.example/post/")
        self.assertEqual(found, expected)


class TextTest(MarkdownCase):
    def test_blocks(self):
        self.assert_writes(
            node("heading", text("Head"), tag="h1"),
            node("heading", text("C# ##"), tag="h3"),
            paragraph("One"),
            node("paragraph"),
            node("quote", text("Two"), BREAK, text("Three")),
            {"type": "horizontalrule"},
            expected="## Head\n\n### C# \\#\\#\n\nOne\n\n> Two\\\n> Three\n\n---",
        )
        self.assertEqual(markdown({}, {}, ""), "")

    def test_signs_in_a_text_stay_signs(self):
        for value, expected in (
            (
                "*a* _b_ `c` [d](e) <f> &amp; ~~g~~",
                r"\*a\* \_b\_ \`c\` \[d\](e) \<f\> \&amp; \~\~g\~\~",
            ),
            ("# a", r"\# a"),
            ("- a", r"\- a"),
            ("1986. A year", r"1986\. A year"),
            ("1986 was a year", "1986 was a year"),
            ("===", r"\==="),
            (":--", r"\:--"),
            ("a - b", "a - b"),
            ("a | b", r"a \| b"),
        ):
            with self.subTest(value):
                self.assert_writes(paragraph(value), expected=expected)

    def test_formats(self):
        for style, expected in (
            (1, "**x y**"),
            (2, "*x y*"),
            (3, "***x y***"),
            (4, "~~x y~~"),
            (16, "`x y`"),
            (17, "**`x y`**"),
            # Markdown has no sign for underlined and marked text.
            (8 | 128, "x y"),
        ):
            with self.subTest(style):
                self.assert_writes(node("paragraph", text("x y", style)), expected=expected)
        self.assert_writes(node("paragraph", text("a`b``", 16)), expected="``` a`b`` ```")

    def test_a_mark_that_would_show_is_left_out(self):
        for runs, expected in (
            # The blank moves out of the marks.
            ([text("bold ", 1), text("text")], "**bold** text"),
            ([text("un", 1), text("clear")], "**un**clear"),
            ([text("Note:", 1), text("text")], "Note:text"),
            ([text("a", 1), text("b", 2)], "**a**b"),
            ([text("a", 1), text(" "), text("b", 2), text(" "), text("c", 16)], "**a** *b* `c`"),
            ([text("a"), text("b", 5), text("c")], "abc"),
            # A letter with a combining mark, and an emoji, which is a sign.
            ([text("की"), text('"x"', 1)], 'की"x"'),
            ([text("\u2764"), text('"x"', 1)], '\u2764**"x"**'),
            # Only the underlining differs, so both are one bold text.
            ([text("a", 1), text("b", 9)], "**ab**"),
        ):
            with self.subTest(expected):
                self.assert_writes(node("paragraph", *runs), expected=expected)

    def test_code(self):
        lines = [text("a = '```'"), BREAK, text("  b")]
        self.assert_writes(
            node("code", *lines, language="py"), expected="````py\na = '```'\n  b\n````"
        )
        self.assert_writes(node("code", text("x"), language="a\nb"), expected="```\nx\n```")
        # A carriage return ends a line too, and the quote with it.
        self.assert_writes(
            node("quote", node("code", text("a\r<b>"))), expected="> ```\n> a\n> <b>\n> ```"
        )


class LongTextTest(SimpleTestCase):
    def test_no_text_keeps_the_server_busy(self):
        # Each one is as long as an entry may be. Quadratic time would take minutes.
        length = 200_000
        for sign in ("#", "`", "*", "!", "1", " ", "\n", "&", "a b"):
            for style in (0, 1, 16):
                row = text(sign * length + "a", style)
                nodes = [node("heading", row, tag="h2"), node("paragraph", row), node("code", row)]
                with self.subTest(sign=sign, style=style):
                    start = time.process_time()
                    markdown(document(*nodes), {}, "")
                    self.assertLess(time.process_time() - start, 2)


class ListTest(MarkdownCase):
    def test_lists(self):
        self.assert_writes(node("list", *items("a", "b"), tag="ul"), expected="- a\n- b")
        self.assert_writes(
            node("list", *items("a", "b"), tag="ol", start=9), expected="9. a\n10. b"
        )

    def test_a_number_that_no_list_may_have(self):
        for start in (-1, 999_999_999):
            with self.subTest(start):
                numbered = node("list", *items("a", "b"), tag="ol", start=start)
                self.assert_writes(numbered, expected="1. a\n2. b")

    def test_two_lists_in_a_row_stay_two(self):
        bullets = node("list", *items("a"), tag="ul")
        numbers = node("list", *items("b"), tag="ol")
        self.assert_writes(bullets, bullets, bullets, expected="- a\n\n* a\n\n- a")
        empty = node("paragraph")
        self.assert_writes(bullets, bullets, empty, bullets, expected="- a\n\n* a\n\n- a")
        # The site no longer has this image.
        gone = {"type": "image", "image": 9}
        self.assert_writes(bullets, gone, bullets, expected="- a\n\n* a")
        self.assert_writes(numbers, empty, numbers, expected="1. b\n\n1) b")
        self.assert_writes(bullets, numbers, bullets, expected="- a\n\n1. b\n\n- a")

    def test_empty_items_are_left_out(self):
        nested = node("list", *items(""), tag="ul")
        for _ in range(3):
            nested = node("list", node("listitem", nested), tag="ul")
        self.assert_writes(nested, expected="")
        self.assert_writes(node("list", *items("a", "", "c"), tag="ol"), expected="1. a\n3. c")

    def test_nested_lists(self):
        inner = node("listitem", node("list", *items("b", "c"), tag="ol"))
        self.assert_writes(
            node("list", *items("a"), inner, *items("d"), tag="ul"),
            expected="- a\n  1. b\n  2. c\n- d",
        )
        # Only a list that starts with 1 may follow a line directly.
        inner = node("listitem", node("list", *items("b"), tag="ol", start=4))
        self.assert_writes(node("list", *items("a"), inner, tag="ul"), expected="- a\n\n  4. b")


class AddressTest(MarkdownCase):
    def test_links_are_complete(self):
        for url, expected in (
            ("https://a.example/b?c=d&e", "[a](https://a.example/b?c=d&e)"),
            ("/about/", "[a](https://ada.example/about/)"),
            ("#top", "[a](https://ada.example/post/#top)"),
            ("https://a.example/b(c) d>", "[a](https://a.example/b%28c%29%20d%3E)"),
            ("https://a.example/?a=1&copy;=2", "[a](https://a.example/?a=1&amp;copy;=2)"),
            ("https://a.example/\x01x", "[a](https://a.example/%01x)"),
            ("https://[x", "[a](https://[x)"),
            ("javascript:alert(1)", "a"),
        ):
            with self.subTest(url):
                self.assert_writes(node("paragraph", link(url)), expected=expected)

    def test_a_link_does_not_become_an_image(self):
        line = node("paragraph", text("Look!"), link("/x"))
        self.assert_writes(line, expected=r"Look\![a](https://ada.example/x)")
        line = node("paragraph", text("Look!"), link("/y", text("")), link("/x"))
        self.assert_writes(line, expected=r"Look\![a](https://ada.example/x)")

    def test_marks_next_to_a_link_without_text(self):
        line = node("paragraph", text("a", 1), link("/x", text("")), text("b", 1))
        self.assert_writes(line, expected="**ab**")

    def test_blanks_at_the_edges_of_a_link_stay(self):
        line = node("paragraph", text("see"), link("/x", text(" here ")), text("now"))
        self.assert_writes(line, expected="see [here](https://ada.example/x) now")

    def test_a_link_in_a_link_leaves_its_text(self):
        line = node("paragraph", link("/x", text("a "), link("/y", text("b"))))
        self.assert_writes(line, expected="[a b](https://ada.example/x)")

    def test_marks_next_to_an_unsafe_link(self):
        line = node("paragraph", text("Note:", 1), link("x.example", text("text")))
        self.assert_writes(line, expected="Note:text")

    def test_images_and_videos(self):
        self.assert_writes(
            {"type": "image", "image": 2, "caption": "1. Mia"},
            {"type": "gallery", "images": [{"image": 1}, {"image": 9}, {"image": 2}]},
            {"type": "image", "image": 9, "caption": "Gone"},
            {"type": "embed", "url": "https://youtu.be/dQw4w9WgXcQ"},
            {"type": "embed", "url": "https://vimeo.com/1", "title": "A [film]", "image": 1},
            {"type": "embed", "url": "javascript:x"},
            expected="\n\n".join(
                [
                    r"![A \[cat\]](https://ada.example/media/b.gif)",
                    r"1\. Mia",
                    "![](https://ada.example/media/a.jpg)\n"
                    r"![A \[cat\]](https://ada.example/media/b.gif)",
                    "[YouTube](https://youtu.be/dQw4w9WgXcQ)",
                    r"[Vimeo: A \[film\]](https://vimeo.com/1)",
                ]
            ),
        )


class RefusedContentTest(SimpleTestCase):
    def test_what_the_html_refuses_is_refused_here_too(self):
        deep = paragraph("x")
        for _ in range(40):
            deep = node("quote", deep)
        for content in (
            [],
            document({"type": "script"}),
            document(node("paragraph", {"type": "image", "image": 1})),
            document(node("heading", tag="h9")),
            document(node("list", paragraph("x"), tag="ul")),
            document(deep),
        ):
            with self.subTest(str(content)[:60]), self.assertRaises(ContentError):
                markdown(content, {}, "")
