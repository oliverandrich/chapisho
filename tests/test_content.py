# SPDX-License-Identifier: AGPL-3.0-or-later
from dataclasses import replace

from django.test import SimpleTestCase

from chapisho.content import ContentError, Picture, image_ids, render, rendered_blocks, words

PICTURE = Picture(src="/media/a.jpg", width=1200, height=800, srcset="/media/a/300w.avif 300w")
PLAIN = Picture(src="/media/b.gif", width=10, height=20)


def text(value: str, style: int = 0) -> dict:
    return {"type": "text", "text": value, "format": style}


def node(kind: str, *children: dict, **fields) -> dict:
    return {"type": kind, "children": list(children), **fields}


def paragraph(value: str) -> dict:
    return node("paragraph", text(value))


def document(*children: dict) -> dict:
    return {"root": node("root", *children)}


class RenderCase(SimpleTestCase):
    def assert_renders(self, *nodes: dict, html: str) -> None:
        self.assertEqual(render(document(*nodes), {1: PICTURE, 2: PLAIN}), html)


class TextTest(RenderCase):
    def test_an_entry_nobody_wrote_in_is_empty(self):
        self.assertEqual(render({}, {}), "")

    def test_formats_become_elements(self):
        formats = {1: "strong", 2: "em", 4: "s", 8: "u", 16: "code", 32: "sub", 64: "sup"}
        for style, tag in formats.items():
            with self.subTest(tag):
                styled = node("paragraph", text("x", style))
                self.assert_renders(styled, html=f"<p><{tag}>x</{tag}></p>")

        both = node("paragraph", text("x", 3))
        self.assert_renders(both, html="<p><em><strong>x</strong></em></p>")

    def test_text_is_escaped(self):
        self.assert_renders(
            paragraph("<script>alert('&')</script>"),
            html="<p>&lt;script&gt;alert(&#x27;&amp;&#x27;)&lt;/script&gt;</p>",
        )

    def test_empty_paragraphs_are_left_out(self):
        self.assert_renders(node("paragraph"), paragraph("a"), node("paragraph"), html="<p>a</p>")

    def test_a_line_break(self):
        broken = node("paragraph", text("a"), {"type": "linebreak"}, text("b"))
        self.assert_renders(broken, html="<p>a<br>b</p>")

    def test_code_can_be_wide(self):
        wide = node("code", text("x"), language="python", **{"$": {"size": "wide"}})
        html = '<pre class="wide"><code class="language-python">x</code></pre>'
        self.assert_renders(wide, html=html)
        self.assert_renders(
            node("code", text("x"), **{"$": {"size": "wide"}}),
            html='<pre class="wide"><code>x</code></pre>',
        )

        # Code from another editor may bring anything along.
        for state in ({"size": "huge"}, {"size": 1}, {}, None, "wide"):
            with self.subTest(state=state):
                odd = node("code", text("x"), **{"$": state})
                self.assert_renders(odd, html="<pre><code>x</code></pre>")

    def test_the_title_stays_the_only_first_level_heading(self):
        for tag, rendered in {"h1": "h2", "h2": "h2", "h3": "h3", "h6": "h6"}.items():
            with self.subTest(tag):
                heading = node("heading", text("x"), tag=tag)
                self.assert_renders(heading, html=f"<{rendered}>x</{rendered}>")

    def test_quote_and_divider(self):
        self.assert_renders(
            node("quote", text("x")),
            {"type": "horizontalrule"},
            html="<blockquote><p>x</p></blockquote><hr>",
        )

    def test_a_quote_with_paragraphs(self):
        # The editor stores every quote like this since it can hold more than one line.
        quote = node("quote-container", paragraph("a"), paragraph("b"))
        self.assert_renders(quote, html="<blockquote><p>a</p><p>b</p></blockquote>")
        (block,) = rendered_blocks(document(quote), {})
        self.assertTrue(block.is_text)

    def test_code_keeps_its_lines(self):
        code = node(
            "code",
            text("if a < b:"),
            {"type": "linebreak"},
            {"type": "tab", "text": "\t", "format": 0},
            text("pass"),
            language="python",
        )
        self.assert_renders(
            code, html='<pre><code class="language-python">if a &lt; b:\n\tpass</code></pre>'
        )
        # The language is free text.
        for language in ('python"><b>', "a b", 1, None):
            with self.subTest(language):
                odd = node("code", text("x"), language=language)
                self.assert_renders(odd, html="<pre><code>x</code></pre>")


class ListTest(RenderCase):
    def item(self, *children: dict) -> dict:
        return node("listitem", *children)

    def test_lists(self):
        items = self.item(text("a")), self.item(text("b"))
        self.assert_renders(
            node("list", *items, tag="ul", listType="bullet"),
            html="<ul><li>a</li><li>b</li></ul>",
        )
        self.assert_renders(
            node("list", *items, tag="ol", listType="number", start=3),
            html='<ol start="3"><li>a</li><li>b</li></ol>',
        )

    def test_a_nested_list_belongs_to_the_item_before_it(self):
        # Lexical wraps a nested list in an item of its own, which browsers show as a second bullet.
        inner = node("list", self.item(text("b")), tag="ul")
        outer = node("list", self.item(text("a")), self.item(inner), tag="ul")
        self.assert_renders(outer, html="<ul><li>a<ul><li>b</li></ul></li></ul>")

        deep = inner
        for _ in range(25):
            deep = node("list", self.item(deep), tag="ul")
        self.assertIn("<li>b</li>", render(document(deep), {}))

        first = node("list", self.item(inner), tag="ul")
        self.assert_renders(first, html="<ul><li><ul><li>b</li></ul></li></ul>")


class PastedTest(RenderCase):
    """Lexical keeps nestings of a pasted page that nobody could type."""

    def test_blocks_in_a_quote_and_in_a_list(self):
        inner = paragraph("a"), node("heading", text("b"), tag="h3")
        self.assert_renders(
            node("quote", text("x"), {"type": "linebreak"}, text("y"), *inner),
            html="<blockquote><p>x<br>y</p><p>a</p><h3>b</h3></blockquote>",
        )
        self.assert_renders(
            node("list", node("listitem", *inner, text("x")), tag="ul"),
            html="<ul><li><p>a</p><h3>b</h3>x</li></ul>",
        )

    def test_blocks_in_a_line_become_part_of_it(self):
        items = node("list", node("listitem", text("b")), node("listitem", text("c")), tag="ul")
        card = node("link", node("heading", text("a"), tag="h3"), items, url="https://a.example")
        self.assert_renders(
            node("paragraph", card), html='<p><a href="https://a.example">a<br>b<br>c</a></p>'
        )

    def test_code_in_code(self):
        nested = node("code", node("code", text("a"), {"type": "linebreak"}, text("b", 1)))
        self.assert_renders(nested, html="<pre><code>a\nb</code></pre>")

    def test_blocks_in_code_become_lines(self):
        items = node("list", node("listitem", text("b")), node("listitem", text("c")), tag="ul")
        nested = node("code", node("heading", text("a"), tag="h2"), items, text("d"))
        self.assert_renders(nested, html="<pre><code>a\nb\nc\nd</code></pre>")


class LinkTest(RenderCase):
    def link(self, url: str, kind: str = "link") -> dict:
        return node("paragraph", node(kind, text("x"), url=url))

    def test_safe_links(self):
        for url in ("https://a.example/?b=1", "HTTP://a.example", "mailto:a@b.example", "/a", "#a"):
            for kind in ("link", "autolink"):
                with self.subTest(url, kind=kind):
                    self.assert_renders(self.link(url, kind), html=f'<p><a href="{url}">x</a></p>')

    def test_an_unsafe_link_leaves_its_text(self):
        unsafe = (
            "javascript:alert(1)",
            "JavaScript:alert(1)",
            " javascript:alert(1)",
            "java\nscript:alert(1)",
            "data:text/html,x",
            "vbscript:x",
            "",
        )
        for url in unsafe:
            with self.subTest(url):
                self.assert_renders(self.link(url), html="<p>x</p>")

    def test_an_address_cannot_leave_its_attribute(self):
        self.assert_renders(
            self.link('https://a.example/"onclick="x'),
            html='<p><a href="https://a.example/&quot;onclick=&quot;x">x</a></p>',
        )


class ImageTest(RenderCase):
    def test_an_image_with_variants(self):
        # An earlier version kept a description in the text. That of the image counts.
        image = {"type": "image", "image": 1, "alt": "Old", "caption": "<i>", "size": "wide"}
        described = {1: replace(PICTURE, alt='A "b"')}
        self.assertEqual(
            render(document(image), described),
            (
                '<figure class="image wide"><picture>'
                '<source type="image/avif" srcset="/media/a/300w.avif 300w"'
                ' sizes="auto, (min-width: 1068px) 1020px, 100vw">'
                '<img src="/media/a.jpg" width="1200" height="800" alt="A &quot;b&quot;"'
                ' loading="lazy" decoding="async"></picture>'
                "<figcaption>&lt;i&gt;</figcaption></figure>"
            ),
        )

    def test_an_image_without_variants_is_a_plain_one(self):
        self.assert_renders(
            {"type": "image", "image": 2, "caption": "", "size": "regular"},
            html=(
                '<figure class="image"><img src="/media/b.gif" width="10" height="20" alt=""'
                ' loading="lazy" decoding="async"></figure>'
            ),
        )

    def test_an_image_the_site_does_not_have_is_left_out(self):
        missing = {"type": "image", "image": 9, "caption": "x", "size": "regular"}
        # The editor saves the block before somebody chose an image.
        empty = missing | {"image": 0}
        gallery = {"type": "gallery", "images": [{"image": 9}], "caption": "x"}
        self.assert_renders(missing, empty, gallery, html="")

    def test_a_gallery(self):
        gallery = {
            "type": "gallery",
            "images": [{"image": 2}, {"image": 9}, {"image": 2}],
            "caption": "All",
        }
        image = (
            '<img src="/media/b.gif" width="10" height="20" alt="Boat" loading="lazy"'
            ' decoding="async">'
        )
        self.assertEqual(
            render(document(gallery), {2: replace(PLAIN, alt="Boat")}),
            (
                f'<figure class="gallery wide"><div>{image}{image}</div>'
                "<figcaption>All</figcaption></figure>"
            ),
        )

    def test_the_images_of_a_document(self):
        content = document(
            {"type": "image", "image": 3},
            {"type": "image", "image": 0},
            {"type": "gallery", "images": [{"image": 1}, {"image": 3}]},
        )
        self.assertEqual(image_ids(content), {1, 3})
        self.assertEqual(image_ids({}), set())


class VideoTest(RenderCase):
    def test_a_video_is_a_link_until_somebody_plays_it(self):
        videos = {
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=3": ("youtube", "dQw4w9WgXcQ"),
            "https://youtu.be/dQw4w9WgXcQ?si=x": ("youtube", "dQw4w9WgXcQ"),
            "https://m.youtube.com/shorts/dQw4w9WgXcQ": ("youtube", "dQw4w9WgXcQ"),
            "https://www.youtube.com/live/dQw4w9WgXcQ": ("youtube", "dQw4w9WgXcQ"),
            "http://www.youtube.com/embed/dQw4w9WgXcQ": ("youtube", "dQw4w9WgXcQ"),
            "https://vimeo.com/12345": ("vimeo", "12345"),
            "https://vimeo.com/channels/staffpicks/12345": ("vimeo", "12345"),
        }
        for url, (provider, video) in videos.items():
            with self.subTest(url):
                escaped = url.replace("&", "&amp;")
                name = {"youtube": "YouTube", "vimeo": "Vimeo"}[provider]
                self.assert_renders(
                    {"type": "embed", "url": url},
                    html=(
                        f'<figure class="video"><a href="{escaped}" data-provider="{provider}"'
                        f' data-video="{video}"><span>{name}: {escaped}</span></a></figure>'
                    ),
                )

    def test_a_video_shows_its_preview_image_title_and_size(self):
        url = "https://youtu.be/dQw4w9WgXcQ"
        video = {"type": "embed", "url": url, "title": "Sea <1>", "size": "wide"}
        link = f'<a href="{url}" data-provider="youtube" data-video="dQw4w9WgXcQ">'
        text = "<span>YouTube: Sea &lt;1&gt;</span>"
        # The title follows, so the image has no text of its own.
        image = (
            '<img src="/media/b.gif" width="10" height="20" alt="" loading="lazy" decoding="async">'
        )
        self.assert_renders(
            video | {"image": 2},
            html=f'<figure class="video wide">{link}{image}{text}</a></figure>',
        )
        # Without an image, such as a deleted one.
        self.assert_renders(
            video | {"image": 9, "size": "regular"},
            html=f'<figure class="video">{link}{text}</a></figure>',
        )

    def test_a_video_of_peertube(self):
        for url, number in (
            ("https://tube.example/w/kkGMgK9Ztn?start=1m", "kkGMgK9Ztn"),
            ("https://tube.example:8443/videos/watch/9c9de5e8-0a1e", "9c9de5e8-0a1e"),
        ):
            host = url.split("/")[2]
            with self.subTest(url):
                self.assert_renders(
                    {"type": "embed", "url": url, "platform": "peertube", "title": "Sea"},
                    html=f'<figure class="video"><a href="{url}" data-provider="peertube"'
                    f' data-video="{number}" data-host="{host}"><span>PeerTube: Sea</span></a>'
                    "</figure>",
                )
                # Any site may have such an address, so the server looks at the page first.
                link = f'<p><a href="{url}">{url}</a></p>'
                self.assert_renders({"type": "embed", "url": url}, html=link)

    def test_only_a_server_can_be_the_host_of_a_player(self):
        for host in ("a;script-src", "a.example *", "ada@tube.example", "tube.example:x", "'self'"):
            url = f"https://{host}/w/abc"
            with self.subTest(url):
                html = render(document({"type": "embed", "url": url, "platform": "peertube"}), {})
                self.assertNotIn("data-provider", html)

    def test_a_frame_of_another_site(self):
        url = "https://open.music.example:8443/embed/track/1?a=1&b=2"
        frame = {"type": "embed", "url": url, "platform": "frame"}
        link = (
            '<a href="https://open.music.example:8443/embed/track/1?a=1&amp;b=2"'
            ' data-provider="frame" data-host="open.music.example:8443"'
        )
        self.assert_renders(
            frame | {"title": "Fog", "height": 352, "size": "wide"},
            html=f'<figure class="video frame wide">{link} data-height="352" data-title="Fog">'
            "<span>open.music.example: Fog</span></a></figure>",
        )
        # A frame without a height of its own gets the shape of a video.
        for height in (0, -1):
            self.assert_renders(
                frame | {"height": height},
                html=f'<figure class="video frame">{link}><span>open.music.example</span></a>'
                "</figure>",
            )

    def test_a_frame_needs_https_and_a_host(self):
        for url in ("http://a.example/x", "https://a;script-src/x", "https://a@b.example/", "/x"):
            with self.subTest(url):
                html = render(document({"type": "embed", "url": url, "platform": "frame"}), {})
                self.assertNotIn("data-provider", html)

    def test_a_playlist_is_no_video(self):
        for name in ("videoseries?list=PL1", "live_stream?channel=UC1"):
            url = f"https://www.youtube.com/embed/{name}"
            with self.subTest(url):
                self.assertNotIn("data-video", render(document({"type": "embed", "url": url}), {}))

    def test_a_video_of_tiktok_has_one_size(self):
        url = "https://www.tiktok.com/@ada.sea/video/7106594312292453675?lang=de"
        self.assert_renders(
            {"type": "embed", "url": url, "title": "@ada.sea", "size": "wide"},
            html=f'<figure class="video portrait"><a href="{url}" data-provider="tiktok"'
            ' data-video="7106594312292453675"><span>TikTok: @ada.sea</span></a></figure>',
        )

    def test_an_unlisted_video_keeps_the_key_its_player_needs(self):
        for url in ("https://vimeo.com/12345/abcdef1234", "https://vimeo.com/12345?h=abcdef1234"):
            with self.subTest(url):
                html = render(document({"type": "embed", "url": url}), {})
                self.assertIn('data-video="12345" data-key="abcdef1234"', html)

    def test_other_addresses_stay_links(self):
        for url in ("https://evil.example/watch?v=dQw4w9WgXcQ", "https://vimeo.com/about"):
            with self.subTest(url):
                self.assert_renders(
                    {"type": "embed", "url": url}, html=f'<p><a href="{url}">{url}</a></p>'
                )

    def test_an_unsafe_address_is_left_out(self):
        for url in ("", "javascript:alert(1)//https://vimeo.com/1"):
            with self.subTest(url):
                self.assert_renders({"type": "embed", "url": url}, html="")


class RefusedContentTest(SimpleTestCase):
    def test_anything_but_an_editor_state_is_refused(self):
        nested = node("list", tag="ul")
        for _ in range(100):
            nested = node("list", node("listitem", nested), tag="ul")

        lines, code = node("paragraph"), node("code")
        for _ in range(100):
            lines, code = node("paragraph", lines), node("code", code)

        wrong = {
            "no object": [],
            "no root": {"a": 1},
            "a root of another type": {"root": paragraph("x")},
            "an unknown node": document({"type": "iframe", "src": "https://a.example"}),
            "a node without a type": document({"text": "x"}),
            "a node that is no object": {"root": {"type": "root", "children": ["x"]}},
            "children that are no list": {"root": {"type": "root", "children": "x"}},
            "text that is no string": document(node("paragraph", {"type": "text", "text": 1})),
            "text that no database stores": document(paragraph("a\0b")),
            "text that no page can hold": document(paragraph("\ud800")),
            "a format that is no number": document(
                node("paragraph", {"type": "text", "text": "x", "format": "bold"})
            ),
            "an unknown heading": document(node("heading", text("x"), tag="script")),
            "an unknown list": document(node("list", tag="div")),
            "a list with text": document(node("list", text("x"), tag="ul")),
            "an image that is no number": document({"type": "image", "image": "1"}),
            "an image that is a truth value": document({"type": "image", "image": True}),
            "an image beyond every number": document({"type": "image", "image": 2**63}),
            "an unknown image size": document({"type": "image", "image": 1, "size": '"x'}),
            "a gallery without a list": document({"type": "gallery", "images": {}}),
            "a block inside a text": document(node("paragraph", {"type": "image", "image": 1})),
            "a text outside a block": document(text("x")),
            "too deep a nesting": document(nested),
            "too deep a nesting in a line": document(node("heading", lines, tag="h2")),
            "too deep a nesting in code": document(code),
        }
        for name, content in wrong.items():
            with self.subTest(name), self.assertRaises(ContentError):
                render(content, {1: PICTURE})


class WordsTest(SimpleTestCase):
    def test_a_word_with_two_formats_stays_one(self):
        block = node("paragraph", text("Zug", 1), text("fahrt"), {"type": "linebreak"}, text("ab"))
        self.assertEqual(words(document(block, paragraph("Ende"))), "Zugfahrt ab Ende")

    def test_the_texts_of_blocks_count_too(self):
        content = document(
            {"type": "image", "image": 1, "alt": "A boat", "caption": "Harbour"},
            {"type": "gallery", "images": [{"image": 1, "alt": "Left"}, {"alt": "Right"}]},
            {"type": "video", "url": "https://youtu.be/x", "title": "A film"},
            {"type": "bookmark", "title": "Pele", "description": "Draws", "site": "pele.run"},
            {"type": "diagram", "code": "pie"},
            node("list", node("listitem", text("one")), node("listitem", text("two"))),
        )
        found = "A boat Harbour Left Right A film Pele Draws pele.run pie one two"
        self.assertEqual(words(content), found)

    def test_anything_else_has_no_words(self):
        for content in (None, {}, [], {"root": 1}, document({"type": "image", "alt": 1})):
            with self.subTest(content=content):
                self.assertEqual(words(content), "")
