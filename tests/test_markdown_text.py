# SPDX-License-Identifier: AGPL-3.0-or-later
"""Markdown that somebody pastes into the editor becomes blocks."""

from django.test import SimpleTestCase
from django.urls import reverse

from chapisho import content, markdown_text
from tests.test_site_look import LookCase


class BlocksTest(SimpleTestCase):
    def check(self, source: str, expected: str):
        state = {"root": {"type": "root", "children": markdown_text.blocks(source)}}
        self.assertEqual(content.render(state, {}), expected)

    def test_blocks(self):
        for source, expected in (
            (
                "# A\n\nOne\ntwo **b** ~~c~~ `d`",
                "<h2>A</h2><p>One two <strong>b</strong> <s>c</s> <code>d</code></p>",
            ),
            (
                "a\n***\n> q\n> > r",
                "<p>a</p><hr><blockquote><p>q</p><blockquote><p>r</p></blockquote></blockquote>",
            ),
            ("3. a\n   - b\n4. c", '<ol start="3"><li>a<ul><li>b</li></ul></li><li>c</li></ol>'),
            (
                "```python\na = 1\n\nb\n```",
                '<pre><code class="language-python">a = 1\n\nb</code></pre>',
            ),
            (
                "[a](https://a.example/) <https://b.example/>",
                '<p><a href="https://a.example/">a</a> <a href="https://b.example/">https://b.example/</a></p>',
            ),
            (
                "| A | B |\n| --- | ---: |\n| a | 1 |",
                '<figure class="table"><table><thead><tr><th scope="col">A</th>'
                '<th scope="col" align="right">B</th></tr></thead>'
                '<tbody><tr><td>a</td><td align="right">1</td></tr></tbody></table></figure>',
            ),
            (
                "a <b>b</b> <script>alert(1)</script>\n\n<div onclick='x'>c</div>",
                "<p>a <strong>b</strong></p><p>c</p>",
            ),
            ("[a](javascript:alert(1))", "<p>[a](javascript:alert(1))</p>"),
            (
                '![A "boat"](https://a.example/b.jpg)',
                '<p><a href="https://a.example/b.jpg">A &quot;boat&quot;</a></p>',
            ),
            ("![](b.jpg)", "<p>b.jpg</p>"),
            # The link around an image counts.
            (
                "[![A <b>](https://a.example/b.svg)](https://b.example/) ![c](https://c.example/)",
                '<p><a href="https://b.example/">A &lt;b&gt;</a> '
                '<a href="https://c.example/">c</a></p>',
            ),
            (" \n", ""),
        ):
            with self.subTest(source=source):
                self.check(source, expected)

    def test_a_diagram(self):
        [block] = markdown_text.blocks("```mermaid\nflowchart LR\n  A --> B\n```")
        self.assertEqual((block["type"], block["code"]), ("diagram", "flowchart LR\n  A --> B"))


class ViewTest(LookCase):
    def ask(self, text: str):
        return self.client.post(reverse("read_markdown", args=["ada"]), {"text": text})

    def test_an_answer(self):
        [block] = self.ask("# A\r\n").json()["blocks"]
        self.assertEqual((block["type"], block["tag"]), ("heading", "h2"))

    def test_a_refusal(self):
        for text, message in (("a" * 200_001, "too long"), ("> " * 40 + "a", "nested too deeply")):
            with self.subTest(message):
                self.assertContains(self.ask(text), message, status_code=400)

    def test_strangers(self):
        self.client.logout()
        self.assertEqual(self.ask("a").status_code, 302)
