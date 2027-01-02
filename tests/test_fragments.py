# SPDX-License-Identifier: AGPL-3.0-or-later
from django.test import SimpleTestCase

from chapisho import content, fragments


class FragmentTest(SimpleTestCase):
    """The HTML goes through the editor's nodes and comes back the same, apart from its blanks."""

    def check(self, html: str, expected: str):
        state = {"root": {"type": "root", "children": fragments.read(html)}}
        self.assertEqual(content.render(state, {}), expected)

    def test_same(self):
        for html in (
            "<p>One</p><p>Two</p>",
            "<p>a <strong>b</strong> c</p>",
            "<p>One<br>Two</p>",
            "<h2>Title</h2><p>Text</p><hr>",
            "<blockquote><p>One</p><p>Two</p></blockquote>",
            "<ul><li>a</li><li>b<ul><li>c</li></ul></li></ul>",
            '<ol start="3"><li>a</li></ol>',
            '<pre><code class="language-python">a = 1\n\n  b</code></pre>',
        ):
            with self.subTest(html=html):
                self.check(html, html)

    def test_a_link_keeps_its_words(self):
        [line] = fragments.read('<p>See <a href="https://sea.example/"><em>the</em> sea</a>.</p>')
        before, link, after = line["children"]
        self.assertEqual((before["text"], after["text"]), ("See ", "."))
        self.assertEqual(link["url"], "https://sea.example/")
        self.assertEqual(
            [(n["text"], n["format"]) for n in link["children"]], [("the", 2), (" sea", 0)]
        )

    def test_changed(self):
        for html, expected in (
            # Words outside of any element.
            ("One <b>two</b>", "<p>One <strong>two</strong></p>"),
            ("<p>\n  a\n  <i> b</i> \n</p>\n\n<p> </p>", "<p>a <em>b</em></p>"),
            ("<h1>Title</h1>", "<h2>Title</h2>"),
            ("<div><p>a</p>b</div>", "<p>a</p><p>b</p>"),
            ("<ul>\n<li><p>a</p><p>b</p></li>\n</ul>", "<ul><li>a<br>b</li></ul>"),
            ("<script>alert(1)</script><p>a", "<p>a</p>"),
            ("<ul></ul><blockquote> </blockquote>", ""),
            ("<blockquote><p>a</p><hr></blockquote>", "<blockquote><p>a</p></blockquote>"),
            ("<blockquote><hr></blockquote>", ""),
        ):
            with self.subTest(html=html):
                self.check(html, expected)

    def test_words(self):
        self.assertEqual(
            fragments.words('Photo by <a href="https://a.example">Ada</a> &amp;<br>Bob'),
            "Photo by Ada & Bob",
        )
