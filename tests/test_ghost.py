# SPDX-License-Identifier: AGPL-3.0-or-later
"""The texts of Ghost become blocks, in the JSON as Ghost's editor saves it."""

import io
import json
import zipfile
from typing import Any

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase

from chapisho import content, ghost, importing
from chapisho.fragments import Node
from chapisho.ghost import PLACE
from chapisho.old_blogs import Problem

OLD = "https://old.example"


def words(text: str, style: int = 0) -> Node:
    return {"type": "extended-text", "text": text, "format": style, "detail": 0, "mode": "normal"}


def block(kind: str, *children: Node, **fields: Any) -> Node:
    return {"type": kind, "version": 1, **fields, **({"children": children} if children else {})}


def lexical(*blocks: Node) -> str:
    return json.dumps({"root": {"type": "root", "children": blocks}})


class FakeFiles:
    """Gives each address a number. Those with "gone" cannot be loaded."""

    def __init__(self) -> None:
        self.loaded: list[tuple[str, str]] = []
        self.previews: list[str] = []

    def image(self, address: str, alt: str) -> int:
        self.loaded.append((address, alt))
        return 0 if "gone" in address else len(self.loaded)

    def address(self, image: int) -> str:
        return f"/media/{image}.jpg"

    def preview(self, address: str) -> int:
        self.previews.append(address)
        return 70

    def embed(self, url: str) -> Node | None:
        if "youtube" not in url:
            return None
        return {"type": "embed", "url": url, "image": 71, "title": "Waves"}


class TranslatorCase(SimpleTestCase):
    def setUp(self):
        self.files = FakeFiles()

    def translate(self, *blocks: Node, html: str = "") -> list[Node]:
        translator = ghost.Translator(f"{OLD}/", self.files, {"html": html})
        state = translator.translate(lexical(*blocks))
        self.problems = translator.problems
        # Nothing may come out that the blog cannot show.
        self.html = content.render(state, {})
        return state["root"]["children"]


class TextTest(TranslatorCase):
    def check(self, expected: str, *blocks: Node):
        self.translate(*blocks)
        self.assertEqual(self.html, expected)
        self.assertEqual(self.problems, [])

    def test_lines(self):
        self.check(
            "<p>a <em><strong>b</strong></em></p><h2>Title</h2><h3>Part</h3><hr>",
            block("paragraph", words("a "), words("b", 3)),
            block("extended-heading", words("Title"), tag="h1"),
            block("heading", words("Part"), tag="h3"),
            block("horizontalrule"),
            {"type": "paragraph", "children": []},
        )

    def test_quotes(self):
        for kind in ("extended-quote", "quote", "aside"):
            with self.subTest(kind=kind):
                self.check("<blockquote><p>So</p></blockquote>", block(kind, words("So")))

    def test_lists(self):
        inner = block("list", block("listitem", words("b")), listType="bullet", tag="ul", start=1)
        outer = (block("listitem", words("a")), block("listitem", inner))
        self.check(
            '<ol start="2"><li>a<ul><li>b</li></ul></li></ol>',
            block("list", *outer, listType="number", tag="ol", start=2),
        )

    def test_links(self):
        for url, expected in (
            (f"{PLACE}/going-sovereign/", "/going-sovereign/"),
            (PLACE, "/"),
            ("https://sea.example/", "https://sea.example/"),
            # The file stays where it is.
            (f"{PLACE}/content/files/a.pdf", f"{OLD}/content/files/a.pdf"),
        ):
            with self.subTest(url=url):
                line = block("paragraph", block("link", words("x"), url=url))
                self.translate(line)
                self.assertEqual(self.html, f'<p><a href="{expected}">x</a></p>')
                kept = [(Problem.FILE, expected)] if expected.startswith(OLD) else []
                self.assertEqual(self.problems, kept)

    def test_links_inside_of_html(self):
        file, page = f"{PLACE}/content/files/a.pdf", f"{PLACE}/about/"
        html = f'<p><a href="{file}">a</a> <a href="{page}">b</a></p>'
        expected = f'<a href="{OLD}/content/files/a.pdf">a</a> <a href="/about/">b</a>'
        for node in (block("callout", calloutText=html), block("html", html=html)):
            with self.subTest(kind=node["type"]):
                [found] = self.translate(node)
                self.assertIn(expected, found.get("html") or self.html)
                self.assertEqual(self.problems, [(Problem.FILE, f"{OLD}/content/files/a.pdf")])

    def test_code(self):
        self.check(
            '<pre><code class="language-python">a = 1\n\nb</code></pre><p><em>An example</em></p>',
            block("codeblock", code="a = 1\n\nb", language="Python", caption="<b>An example</b>"),
        )
        # A name that is none for the highlighter.
        self.check("<pre><code>x</code></pre>", block("codeblock", code="x", language="Plain Text"))

    def test_boxes(self):
        self.check(
            '<aside class="infobox"><p>💡 Mind the <strong>gap</strong></p></aside>',
            block("callout", calloutText="<p>Mind the <b>gap</b></p>", calloutEmoji="💡"),
        )
        self.check(
            '<aside class="infobox"><p>a</p><p>b</p></aside>',
            block("callout", calloutText="<p>a</p><hr><p>b</p>"),
        )
        self.check(
            "<h3>More</h3><p>a</p><ul><li>b</li></ul>",
            block("toggle", heading="<span>More</span>", content="<p>a</p><ul><li>b</li></ul>"),
        )

    def test_cards_of_words(self):
        button = {"buttonText": "Go", "buttonUrl": f"{PLACE}/about/"}
        link = '<p><a href="/about/">Go</a></p>'
        self.check(link, block("button", **button))
        self.check(
            f"<h2>Hi</h2><p>there</p>{link}",
            block("header", header="Hi", subheader="there", backgroundImageSrc="", **button),
        )
        self.check(
            f'<aside class="infobox"><p>Buy</p>{link}</aside>',
            block("call-to-action", textValue="<p>Buy</p>", showButton=True, **button),
        )

    def test_what_members_get_is_dropped(self):
        for kind in ("email", "email-cta", "signup", "paywall"):
            with self.subTest(kind=kind):
                self.check("", block(kind, html="<p>Hi</p>"))

    def test_markdown_comes_from_the_html(self):
        html = (
            "<p>a</p><!--kg-card-begin: markdown--><p>One</p><!--kg-card-end: markdown-->"
            "<!--kg-card-begin: markdown--><h2>Two</h2><!--kg-card-end: markdown-->"
        )
        cards = (block("markdown", markdown="One"), block("markdown", markdown="## Two"))
        self.translate(*cards, html=html)
        self.assertEqual(self.html, "<p>One</p><h2>Two</h2>")

        self.translate(*cards)
        self.assertEqual(self.html, "<p>One</p><h2>Two</h2>")

    def test_markdown_without_its_html(self):
        source = f"[home]({PLACE}/about/) and [a file]({PLACE}/content/files/a.pdf)"
        linked = self.translate(block("markdown", markdown=source))
        expected = self.translate(
            block("markdown"),
            html="<!--kg-card-begin: markdown-->"
            f'<p><a href="{PLACE}/about/">home</a> and '
            f'<a href="{PLACE}/content/files/a.pdf">a file</a></p>'
            "<!--kg-card-end: markdown-->",
        )
        self.assertEqual(linked, expected)

        [image] = self.translate(block("markdown", markdown=f"![p]({PLACE}/content/images/x.png)"))
        self.assertEqual(image["type"], "html")
        self.assertEqual(len(image["images"]), 1)

    def test_tables(self):
        simple = (
            "<table><thead><tr><th>A</th></tr></thead><tbody><tr><td>1</td></tr></tbody></table>"
        )
        nested = "<table><tr><td>1<ul><li>2</li></ul></td></tr></table>"
        card = "<!--kg-card-begin: markdown-->{}<!--kg-card-end: markdown-->"
        for source, kinds in (
            (simple, ["table"]),
            (f"\n{simple}\n", ["table"]),
            (nested, ["html"]),
            # The rest may belong to the table, such as its CSS.
            (f"<style>td {{ color: red }}</style>{simple}", ["html"]),
        ):
            with self.subTest(source=source):
                found = self.translate(block("html", html=source))
                self.assertEqual([each["type"] for each in found], kinds)
        for source, kinds in (
            (f"<p>a</p>{simple}", ["paragraph", "table"]),
            (f"<p>a</p>{nested}", ["html"]),
        ):
            with self.subTest(markdown=source):
                found = self.translate(block("markdown"), html=card.format(source))
                self.assertEqual([each["type"] for each in found], kinds)

    def test_an_unknown_block_is_reported(self):
        self.assertEqual(self.translate(block("hologram")), [])
        self.assertEqual(self.problems, [(Problem.LEFT_OUT, "hologram")])


class FileTest(TranslatorCase):
    def test_images(self):
        [image, gallery] = self.translate(
            block(
                "image",
                src=f"{PLACE}/content/images/size/w600/2026/a.jpg",
                alt="A boat",
                caption='By <a href="https://ada.example">Ada</a>',
                cardWidth="wide",
            ),
            block("gallery", images=[{"src": f"{PLACE}/content/images/b.jpg"}], caption="Two"),
        )

        # The original instead of the smaller copy.
        self.assertEqual(
            self.files.loaded,
            [(f"{OLD}/content/images/2026/a.jpg", "A boat"), (f"{OLD}/content/images/b.jpg", "")],
        )
        self.assertEqual((image["image"], image["caption"], image["size"]), (1, "By Ada", "wide"))
        self.assertEqual((gallery["images"], gallery["caption"]), ([{"image": 2}], "Two"))

    def test_a_missing_image_is_reported(self):
        self.assertEqual(self.translate(block("image", src=f"{PLACE}/content/images/gone.jpg")), [])
        self.assertEqual(self.problems, [(Problem.IMAGE, f"{OLD}/content/images/gone.jpg")])

    def test_a_bookmark(self):
        about = {"title": "Sea", "description": "Blue", "publisher": "S", "thumbnail": "https://t"}
        [found] = self.translate(block("bookmark", url="https://sea.example/", metadata=about))
        self.assertEqual((found["url"], found["title"]), ("https://sea.example/", "Sea"))
        self.assertEqual((found["description"], found["site"]), ("Blue", "S"))
        self.assertEqual((found["image"], self.files.previews), (70, ["https://t"]))

    def test_a_video_of_a_known_site(self):
        url = "https://www.youtube.com/watch?v=x"
        [found] = self.translate(block("embed", url=url, html="<iframe src='https://y'></iframe>"))
        self.assertEqual(found["image"], 71)

    def test_a_frame_of_another_site(self):
        html = '<iframe width="720" height="450" src="https://media.example/v/oembed?a=1&amp;b=2"></iframe>'
        [found] = self.translate(
            block("embed", url="https://media.example/v", html=html, metadata={"title": "Talk"})
        )
        self.assertEqual(found["url"], "https://media.example/v/oembed?a=1&b=2")
        self.assertEqual((found["platform"], found["height"]), ("frame", 450))
        self.assertEqual(found["title"], "Talk")

    def test_an_unknown_embed_is_a_card(self):
        [found] = self.translate(block("embed", url="https://x.example/1", html="<blockquote>"))
        self.assertEqual((found["type"], found["url"]), ("bookmark", "https://x.example/1"))
        self.assertEqual(self.problems, [(Problem.EMBED, "https://x.example/1")])

    def test_html(self):
        source = (
            f'<table><tr><td><img src="{PLACE}/content/images/a.png"></td>'
            f'<td><a href="{PLACE}/about/">x</a></td></tr></table>'
        )
        [found] = self.translate(block("html", html=source))
        self.assertIn('<img src="/media/1.jpg">', found["html"])
        self.assertIn('<a href="/about/">', found["html"])
        self.assertEqual(found["images"], [{"image": 1}])

    def test_other_files_stay_on_the_old_blog(self):
        for kind, name in (("video", "fileName"), ("audio", "title"), ("file", "fileTitle")):
            with self.subTest(kind=kind):
                address = f"{OLD}/content/files/a.bin"
                self.translate(block(kind, src=f"{PLACE}/content/files/a.bin", **{name: "My file"}))
                self.assertEqual(self.html, f'<p><a href="{address}">My file</a></p>')
                self.assertEqual(self.problems, [(Problem.FILE, address)])


DATA = {
    "posts": [
        {
            "id": "2",
            "title": "New",
            "slug": "new",
            "type": "post",
            "status": "draft",
            "visibility": "public",
            "published_at": None,
            "lexical": "{}",
        },
        {
            "id": "1",
            "title": "Old",
            "slug": "old",
            "type": "page",
            "status": "published",
            "visibility": "members",
            "published_at": "2026-01-02T03:04:05.000Z",
            "custom_excerpt": "Short",
            "feature_image": f"{PLACE}/content/images/a.jpg",
            "codeinjection_head": "<style></style>",
        },
    ],
    "posts_meta": [{"post_id": "1", "feature_image_alt": "A boat", "meta_title": "Old boats"}],
    "tags": [
        {"id": "8", "name": "Sea", "slug": "sea", "visibility": "public"},
        {"id": "9", "name": "#hidden", "slug": "hash-hidden", "visibility": "internal"},
    ],
    "posts_tags": [{"post_id": "1", "tag_id": "9"}, {"post_id": "1", "tag_id": "8"}],
    "users": [{"id": "5", "email": "ada@old.example"}],
    "posts_authors": [{"post_id": "1", "author_id": "5"}],
}


def exported(data: dict[str, Any] = DATA) -> bytes:
    return json.dumps({"db": [{"meta": {"version": "6.72.0"}, "data": data}]}).encode()


class ExportTest(SimpleTestCase):
    def read(self, data: bytes) -> list[dict[str, Any]]:
        return importing.read_export(SimpleUploadedFile("export", data))

    def test_entries(self):
        old, new = self.read(exported())
        self.assertEqual((old["slug"], new["slug"]), ("old", "new"))
        self.assertEqual((old["is_page"], old["is_public"]), (True, True))
        self.assertEqual((new["is_page"], new["is_public"]), (False, False))
        self.assertEqual((old["hidden"], old["has_code"]), (Problem.MEMBERS, True))
        self.assertEqual(old["tags"], [{"name": "Sea", "slug": "sea"}])
        self.assertEqual(old["mails"], ["ada@old.example"])
        self.assertEqual((old["cover"]["alt"], old["share_title"]), ("A boat", "Old boats"))
        self.assertEqual(new["text"], "{}")

    def test_an_archive(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("themes/a/package.json", "{}")
            archive.writestr("data/export.json", exported())
        self.assertEqual(len(self.read(buffer.getvalue())), 2)

    def test_a_damaged_archive(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("export.json", exported())
        data = bytearray(buffer.getvalue())
        # Behind the header and the name.
        data[41:60] = b"\xff" * 19
        with self.assertRaises(ValidationError):
            self.read(bytes(data))

    def test_characters_that_no_database_stores(self):
        [entry] = self.read(exported(DATA | {"posts": [DATA["posts"][0] | {"title": "a\0b"}]}))
        self.assertEqual(entry["title"], "ab")

    def test_other_files(self):
        for data in (b"", b"[]", b"{}", b"PK\3\4", b'{"db": []}', b'{"data": {"posts": [1]}}'):
            with self.subTest(data=data), self.assertRaises(ValidationError):
                self.read(data)
