# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a page of a stranger says about its link, and that no page takes long to read."""

import time
from datetime import UTC, datetime
from email.message import Message
from urllib.parse import urldefrag

from django.test import SimpleTestCase

from chapisho.microformats import Description, describe

URL = "https://bob.example/reply/"
TARGET = "https://ada.example/beach-k3f9/"
LINK = f'<a href="{TARGET}">Beach</a>'


class DescribeCase(SimpleTestCase):
    def read(self, html: str | bytes, content_type: str = "text/html; charset=utf-8", url=URL):
        headers = Message()
        headers["Content-Type"] = content_type
        body = html.encode() if isinstance(html, str) else html
        return describe(body, headers, url, lambda address: urldefrag(address).url == TARGET)

    def found(self, html: str | bytes, **options) -> Description:
        found = self.read(html, **options)
        assert found
        return found


class LinkTest(DescribeCase):
    def test_a_page_without_the_link(self):
        for html in (
            "",
            "Text",
            f"<p>{TARGET}</p>",
            f"<!-- {LINK} -->",
            f"<script>'{LINK}'</script>",
            f'<a href="{TARGET}other/">x</a>',
            '<a href="http://[/">x</a>',
            f'<a title="{TARGET}">x</a>',
        ):
            with self.subTest(html):
                self.assertIsNone(self.read(html))

    def test_every_spelling_of_the_link(self):
        for html in (
            LINK,
            f'<a href=" {TARGET}#part ">x</a>',
            '<a href="//ada.example/beach-k3f9/">x</a>',
            '<base href="https://ada.example/a/"><a href="../beach-k3f9/">x</a>',
            f'<img src="{TARGET}">',
        ):
            with self.subTest(html):
                self.assertEqual(self.read(html), Description("mention", URL))


class EntryTest(DescribeCase):
    def test_a_reply(self):
        found = self.found(f"""
            <article class="h-entry">
                <a class="p-author h-card" href="/">
                    <img class="u-photo" src="/me.jpg" alt=""> Bob &amp; Co
                </a>
                <a class="u-url" href="/reply/"><time class="dt-published"
                    datetime="2026-05-04T10:00:00+02:00">4 May</time></a>
                <p>In reply to <a class="u-in-reply-to" href="{TARGET}">Beach</a></p>
                <div class="e-content"><p>I <b>love</b> it.</p><script>x()</script></div>
            </article>""")
        self.assertEqual(
            found,
            Description(
                kind="reply",
                url=URL,
                author_name="Bob & Co",
                author_url="https://bob.example/",
                text="I love it.",
                published_at=datetime(2026, 5, 4, 8, tzinfo=UTC),
            ),
        )

    def test_the_kind(self):
        cite = '<div class="{} h-cite"><a class="u-url" href="' + TARGET + '">x</a></div>'
        for name, kind in (
            ("u-like-of", "like"),
            ("u-repost-of", "repost"),
            ("u-in-reply-to", "reply"),
            ("u-bookmark-of", "mention"),
        ):
            with self.subTest(name):
                html = f'<div class="h-entry">{cite.format(name)}</div>'
                self.assertEqual(self.found(html).kind, kind)

        # The quoted entry replies to the post, the page only mentions both.
        html = f'<p class="u-in-reply-to"><div class="h-entry"><p>{LINK}</p></div></p>'
        self.assertEqual(self.found(html).kind, "mention")

    def test_the_entry_with_the_link_counts(self):
        found = self.found(f"""
            <div class="h-feed">
            <p class="p-author h-card"><a class="p-name u-url" href="/b">Bob</a></p>
            <div class="h-entry"><p class="p-name">Other</p></div>
            <div class="h-entry"><p class="p-name">Mine</p><div class="e-content">{LINK} is far
                <div class="p-comment h-entry"><p class="p-author">Eve</p></div></div></div></div>
            """)
        self.assertEqual((found.title, found.author_name), ("Mine", "Bob"))
        self.assertEqual(found.author_url, "https://bob.example/b")

    def test_the_kind_belongs_to_the_entry_of_its_link(self):
        found = self.found(f"""
            <div class="h-entry"><p class="p-author">Ann</p>{LINK}</div>
            <div class="h-entry"><p class="p-author">Bob</p>
                <a class="u-like-of" href="{TARGET}">x</a></div>""")
        self.assertEqual((found.kind, found.author_name), ("like", "Bob"))

    def test_classes_of_tailwind_are_no_microformats(self):
        found = self.found(f"""<div class="h-entry">{LINK}<div class="h-full">
            <p class="p-author">Bob</p><p class="e-content">Hi</p></div></div>""")
        self.assertEqual((found.author_name, found.text), ("Bob", "Hi"))

    def test_spaces_follow_the_page(self):
        for html, text in (
            ("I <b>love</b>, un<i>believ</i>able", "I love, unbelievable"),
            ("One<br>two<p>three<p>four<ul><li>five<li>six</ul>", "One two three four five six"),
            ("a<style>b</style><!-- c -->d", "ad"),
        ):
            with self.subTest(html):
                page = f'<div class="h-entry">{LINK}<div class="e-content">{html}</div></div>'
                self.assertEqual(self.found(page).text, text)

    def test_left_out_end_tags(self):
        found = self.found(f'<div class="h-entry"><p class="p-name">A<p class="e-content">B{LINK}')
        self.assertEqual((found.title, found.text), ("A", "BBeach"))

        found = self.found(f"""<ul><li class="h-entry"><p>{LINK}<p class="p-author">A
            <li class="h-entry"><p class="p-author">B</ul>""")
        self.assertEqual(found.author_name, "A")

        found = self.found(f"""<div class="h-entry">{LINK}<p class="p-name">Title
            <div class="e-content"><ul><li>One<ul><li>Two</ul>Three</ul></div></div>""")
        self.assertEqual((found.title, found.text), ("Title", "One Two Three"))

    def test_a_title_that_repeats_the_text_is_left_out(self):
        html = '<div class="h-entry"><p class="p-name e-content">{} {}</p></div>'
        self.assertEqual(self.found(html.format("Short", LINK)).title, "")
        found = self.found(html.format("long " * 200, LINK))
        self.assertEqual((found.title, len(found.text)), ("", 500))

    def test_nobody_speaks_for_another_host(self):
        html = f"""<div class="h-entry">{LINK}
            <a class="u-url" href="https://famous.example/x">x</a>
            <a class="p-author h-card" href="javascript:alert(1)">Famous</a></div>"""
        found = self.found(html)
        self.assertEqual((found.url, found.author_url), (URL, ""))

    def test_strange_values(self):
        html = '<div class="h-entry">{}{}</div>'
        for name, value in (
            ("no date", '<time class="dt-published">yesterday</time>'),
            ("no day", '<time class="dt-published" datetime="2026-13-45">x</time>'),
            ("the future", '<time class="dt-published" datetime="2999-01-01">x</time>'),
            (
                "the first year",
                '<time class="dt-published" datetime="0001-01-01T00:00+14:00">x</time>',
            ),
            ("NUL", '<p class="p-author">a\0&#0;b</p>'),
            ("half a character", '<p class="p-name">\\ud800</p>'),
            ("long address", f'<a class="u-url" href="/{"x" * 2000}">x</a>'),
            ("broken address", '<a class="u-url" href="http://[">x</a>'),
        ):
            with self.subTest(name):
                found = self.found(html.format(LINK, value))
                self.assertIsNone(found.published_at)
                self.assertEqual(found.url, URL)
                self.assertNotIn("\0", found.author_name)

        found = self.found(html.format(LINK, '<time class="dt-published">2026-05-04</time>'))
        self.assertEqual(found.published_at, datetime(2026, 5, 4, tzinfo=UTC))

    def test_other_encodings(self):
        html = f'<div class="h-entry">{LINK}<p class="p-author">Jürgen</p></div>'
        for encoding in ("utf-8", "latin-1", "nonsense", "hex"):
            with self.subTest(encoding):
                body = html.encode("latin-1" if encoding == "latin-1" else "utf-8")
                found = self.found(body, content_type=f"text/html; charset={encoding}")
                self.assertEqual(found.author_name, "Jürgen")

    def test_an_encoding_that_only_the_page_names(self):
        html = f'<meta charset="latin-1"><div class="h-entry">{LINK}<p class="p-author">Jürgen</p>'
        found = self.found(html.encode("latin-1"), content_type="text/html")
        self.assertEqual(found.author_name, "Jürgen")


class HostilePageTest(DescribeCase):
    def test_encodings_that_are_none_for_pages(self):
        body = b"a" * 300_000 + b"-" + b"b" * 300_000
        start = time.process_time()
        for encoding in ("punycode", "idna", "unicode_escape", "utf-7"):
            self.read(body, content_type=f"text/html; charset={encoding}")
        self.assertLess(time.process_time() - start, 2)

    def test_combining_characters_keep_the_limits(self):
        many = "a" + "\u0315" * 3000
        found = self.found(f"""<div class="h-entry">{LINK}<p class="p-author">{many}</p>
            <p class="p-name">b{many}</p><p class="e-content">{many}</p></div>""")
        self.assertLessEqual(len(found.author_name), 100)
        self.assertLessEqual(len(found.title), 200)
        self.assertLessEqual(len(found.text), 500)

    def test_a_broken_base(self):
        found = self.found(f"""<base href="http://[/"><div class="h-entry">{LINK}
            <a class="u-url" href="http://[/">x</a><a class="p-author" href="/bob">Bob</a></div>""")
        self.assertEqual((found.url, found.author_url), (URL, "https://bob.example/bob"))

    def test_no_page_takes_long(self):
        size = 1024 * 1024
        words = "word <a href=y>x</a> " * 40_000
        entry = '<div class="h-entry h-feed e-content p-name p-author h-card u-in-reply-to">'
        pages = {
            "open elements": "<div>" * (size // 5),
            "open entries": entry * 13_000 + LINK,
            "text in entries": entry * 2000 + LINK + words,
            "links in entries": (entry + LINK) * 8000,
            "properties": entry + '<p class="p-name">x</p>' * 40_000 + LINK,
            "classes": f'<p class="{"e-x " * (size // 4)}">{LINK}',
            "attributes": "<p " + " ".join(f"a{n}=1" for n in range(100_000)) + f">{LINK}",
            "misnested": "<b><p><i>" * (size // 9) + LINK,
            "closed twice": "<b>" * 2000 + "</i>" * (size // 5) + LINK,
            "strings": f'<div class="h-entry">{LINK}<p class="e-content">' + "<b></b> " * 100_000,
            "deep and many": "<b>" * 60_000 + "x<br>" * 120_000 + LINK,
            "deep and closed": "<b>" * 190 + "<i></i></p>" * (size // 11) + LINK,
            "open attributes": "<a href='" * (size // 9),
            "half tags": "<a" * (size // 2),
            "comments": "<!--" * (size // 4),
            "scripts": "<script>" * (size // 8),
            "ends": "</" * (size // 2),
            "numbers": "&#" + "9" * size,
            "a long base": f'<base href="/{"a/" * (size // 4)}">' + "<a href=1>" * 50_000 + LINK,
            "unknown declarations": "<![x[" * (size // 5),
            "declarations": "<![" * (size // 3),
            "references": "&amp" * (size // 4) + LINK,
        }
        for name, html in pages.items():
            with self.subTest(name):
                start = time.process_time()
                self.read(html)
                self.assertLess(time.process_time() - start, 4)
