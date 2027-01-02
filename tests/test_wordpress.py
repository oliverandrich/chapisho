# SPDX-License-Identifier: AGPL-3.0-or-later
"""The texts of WordPress become blocks: those of its editor, and older ones with shortcodes."""

import io
import time
import zipfile
from typing import Any
from xml.sax.saxutils import escape

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase

from chapisho import content, importing, wordpress
from chapisho.fragments import Node
from chapisho.old_blogs import Problem
from tests.test_ghost import OLD, FakeFiles

UPLOADS = f"{OLD}/wp-content/uploads/2024/05"
HEAD = """<?xml version="1.0" encoding="UTF-8" ?>
<rss version="2.0" xmlns:excerpt="http://wordpress.org/export/1.2/excerpt/"
 xmlns:content="http://purl.org/rss/1.0/modules/content/"
 xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:wp="http://wordpress.org/export/1.2/">
<channel><title>Old</title><link>https://old.example</link><wp:wxr_version>1.2</wp:wxr_version>
<wp:base_site_url>https://old.example</wp:base_site_url>
<wp:base_blog_url>https://old.example</wp:base_blog_url>
<wp:author><wp:author_login><![CDATA[ada]]></wp:author_login>
<wp:author_email><![CDATA[ada@old.example]]></wp:author_email></wp:author>"""


def item(**fields: Any) -> str:
    """One <item> of an export, a published post unless `fields` say otherwise."""

    given: dict[str, Any] = {
        "id": 7, "type": "post", "status": "publish", "title": "Going sovereign",
        "name": "going-sovereign", "text": "<!-- wp:paragraph --><p>Hello</p>",
        "excerpt": "", "password": "", "parent": 0, "date": "2025-03-04 05:06:07",
        "link": f"{OLD}/2025/03/04/going-sovereign/", "terms": (), "meta": {}, "url": "",
    } | fields  # fmt: skip
    terms = "".join(
        f'<category domain="{domain}" nicename="{slug}"><![CDATA[{name}]]></category>'
        for domain, slug, name in given["terms"]
    )
    meta = "".join(
        f"<wp:postmeta><wp:meta_key>{key}</wp:meta_key>"
        f"<wp:meta_value><![CDATA[{value}]]></wp:meta_value></wp:postmeta>"
        for key, value in given["meta"].items()
    )
    url = f"<wp:attachment_url>{given['url']}</wp:attachment_url>" if given["url"] else ""
    return f"""<item><title><![CDATA[{given["title"]}]]></title><link>{escape(given["link"])}</link>
<dc:creator><![CDATA[ada]]></dc:creator>
<guid isPermaLink="false">{OLD}/?p={given["id"]}</guid>
<content:encoded><![CDATA[{given["text"]}]]></content:encoded>
<excerpt:encoded><![CDATA[{given["excerpt"]}]]></excerpt:encoded>
<wp:post_id>{given["id"]}</wp:post_id><wp:post_date_gmt>{given["date"]}</wp:post_date_gmt>
<wp:post_modified_gmt>2025-04-01 00:00:00</wp:post_modified_gmt>
<wp:post_name>{given["name"]}</wp:post_name><wp:status>{given["status"]}</wp:status>
<wp:post_parent>{given["parent"]}</wp:post_parent><wp:menu_order>0</wp:menu_order>
<wp:post_type>{given["type"]}</wp:post_type>
<wp:post_password><![CDATA[{given["password"]}]]></wp:post_password>{url}{terms}{meta}</item>"""


def exported(*items: str) -> bytes:
    return f"{HEAD}{''.join(items)}</channel></rss>".encode()


def read(*items: str) -> list[dict[str, Any]]:
    return importing.read_export(SimpleUploadedFile("export.xml", exported(*items)))


class TranslatorCase(SimpleTestCase):
    def setUp(self):
        self.files = FakeFiles()

    def translate(self, source: str, *attachments: dict[str, Any]) -> list[Node]:
        data = {"own_hosts": ["old.example"], "attachments": [*attachments]}
        translator = wordpress.Translator(f"{OLD}/", self.files, data)
        state = translator.translate(source)
        self.problems = translator.problems
        # Nothing may come out that the blog cannot show.
        self.html = content.render(state, {})
        return state["root"]["children"]

    def check(self, source: str, expected: str, *problems: tuple[str, str]):
        self.translate(source)
        self.assertEqual(self.html, expected)
        self.assertEqual(self.problems, [*problems])

    @property
    def addresses(self) -> list[str]:
        return [address for address, _alt in self.files.loaded]


class BlockTest(TranslatorCase):
    def test_words(self):
        for source, expected in (
            (
                '<p class="has-large-font-size">a <strong>b</strong></p>',
                "<p>a <strong>b</strong></p>",
            ),
            ('<h1 class="wp-block-heading">A</h1>', "<h2>A</h2>"),
            ('<hr class="wp-block-separator"/>', "<hr>"),
            (
                '<ul class="wp-block-list"><!-- wp:list-item --><li>a</li></ul>',
                "<ul><li>a</li></ul>",
            ),
            (
                '<blockquote class="wp-block-quote"><!-- wp:paragraph --><p>a</p>'
                "<!-- /wp:paragraph --><cite>Ada</cite></blockquote>",
                "<blockquote><p>a</p><p>Ada</p></blockquote>",
            ),
            (
                '<figure class="wp-block-pullquote"><blockquote><p>a</p></blockquote></figure>',
                "<blockquote><p>a</p></blockquote>",
            ),
            (
                '<pre class="wp-block-code"><code>a &lt; 1\n\n[x y=1]</code></pre>',
                "<pre><code>a &lt; 1\n\n[x y=1]</code></pre>",
            ),
            (
                '<pre class="wp-block-preformatted">a<br>b</pre>',
                "<pre><code>a\nb</code></pre>",
            ),
            ('<pre class="wp-block-verse">a\n<em>b</em></pre>', "<p>a<br><em>b</em></p>"),
            (
                '<div class="wp-block-columns"><div class="wp-block-column"><p>a</p></div>'
                '<div class="wp-block-column"><p>b</p></div></div>',
                "<p>a</p><p>b</p>",
            ),
            (
                '<details class="wp-block-details"><summary>A</summary><p>b</p></details>',
                "<h3>A</h3><p>b</p>",
            ),
            (
                '<div class="wp-block-buttons"><div class="wp-block-button">'
                '<a class="wp-block-button__link" href="https://sea.example/">Go</a></div></div>',
                '<p><a href="https://sea.example/">Go</a></p>',
            ),
            ('<h3><span>A</span><span aria-hidden="true">+</span></h3>', "<h3>A</h3>"),
            ("<!--more-->\n<!--noteaser-->", ""),
            ("<p>&nbsp;</p>", ""),
        ):
            with self.subTest(source=source):
                self.check(f"<!-- wp:x -->\n{source}\n<!-- /wp:x -->", expected)

    def test_single_line_breaks_are_no_breaks(self):
        self.check("<!-- wp:paragraph --><p>a\nb</p><!-- /wp:paragraph -->", "<p>a b</p>")

    def test_an_image(self):
        [image] = self.translate(
            '<!-- wp:image {"id":9} --><figure class="wp-block-image alignwide size-large">'
            f'<a href="{UPLOADS}/a.jpg"><img src="{UPLOADS}/a-1024x768.jpg" alt="A boat"'
            ' class="wp-image-9"/></a><figcaption>The <b>boat</b></figcaption></figure>',
            {
                "id": 9,
                "src": f"{UPLOADS}/a-scaled.jpg",
                "alt": "",
                "caption": "",
                "is_child": False,
            },
        )
        self.assertEqual(self.files.loaded, [(f"{UPLOADS}/a-scaled.jpg", "A boat")])
        self.assertEqual((image["caption"], image["size"]), ("The boat", "wide"))
        self.assertEqual(self.problems, [])

    def test_an_image_loses_its_link(self):
        self.translate(f'<a href="https://sea.example/"><img src="{UPLOADS}/a.jpg"></a>')
        self.assertEqual(self.problems, [(Problem.LINK, "https://sea.example/")])

    def test_the_largest_copy_of_an_image(self):
        for source, expected in (
            (f"{UPLOADS}/b-300x200.jpg", [f"{UPLOADS}/b.jpg"]),
            # Its name may just look like that of a copy.
            (f"{UPLOADS}/gone-3x2.jpg", [f"{UPLOADS}/gone.jpg", f"{UPLOADS}/gone-3x2.jpg"]),
            (f"{UPLOADS}/b.jpg?w=300", [f"{UPLOADS}/b.jpg"]),
            (
                "http://www.old.example/wp-content/uploads/b.jpg",
                [f"{OLD}/wp-content/uploads/b.jpg"],
            ),
            ("/wp-content/uploads/b.jpg", [f"{OLD}/wp-content/uploads/b.jpg"]),
            ("https://i0.wp.com/old.example/b.jpg?resize=3,2&ssl=1", [f"{OLD}/b.jpg"]),
            ("https://sea.example/b.jpg?v=2", ["https://sea.example/b.jpg?v=2"]),
        ):
            with self.subTest(source=source):
                self.files = FakeFiles()
                self.translate(f'<p><img src="{source}"></p>')
                self.assertEqual(self.addresses, expected)
        self.translate(f'<p><img src="{UPLOADS}/gone.jpg"></p>')
        self.assertEqual(self.problems, [(Problem.IMAGE, f"{UPLOADS}/gone.jpg")])
        self.translate('<p><img src="data:image/png;base64,AAAA"></p>')
        self.assertEqual(self.problems, [(Problem.IMAGE, "data:image/png")])

    def test_images_between_words(self):
        found = self.translate(
            f'<!-- wp:x --><p>a <img src="{UPLOADS}/a.jpg"> b</p>'
            f'<ul><li>c <img src="{UPLOADS}/c.jpg"></li></ul>'
        )
        kinds = [node["type"] for node in found]
        self.assertEqual(kinds, ["paragraph", "image", "paragraph", "list", "image"])

    def test_a_gallery(self):
        image = '<figure class="wp-block-image"><img src="{}" alt=""/>{}</figure>'
        [gallery] = self.translate(
            '<!-- wp:gallery --><figure class="wp-block-gallery has-nested-images">'
            + image.format(f"{UPLOADS}/a.jpg", "<figcaption>One</figcaption>")
            + image.format(f"{UPLOADS}/b.jpg", "")
            + '<figcaption class="blocks-gallery-caption">Boats</figcaption></figure>'
        )
        self.assertEqual(gallery["images"], [{"image": 1}, {"image": 2}])
        self.assertEqual(gallery["caption"], "Boats")
        self.assertEqual(self.files.loaded[0], (f"{UPLOADS}/a.jpg", "One"))

    def test_embeds(self):
        block = (
            '<!-- wp:embed --><figure class="wp-block-embed"><div class="wp-embed__wrapper">\n'
            "{}\n</div><figcaption>Waves</figcaption></figure><!-- /wp:embed -->"
        )
        [video, caption] = self.translate(block.format("https://youtube.com/watch?v=1&amp;t=2"))
        self.assertEqual(video["url"], "https://youtube.com/watch?v=1&t=2")
        self.assertEqual(caption["children"][0]["text"], "Waves")
        [card, _caption] = self.translate(block.format("https://sea.example/"))
        self.assertEqual((card["type"], card["url"]), ("bookmark", "https://sea.example/"))
        self.assertEqual(self.problems, [(Problem.EMBED, "https://sea.example/")])

    def test_a_frame(self):
        [frame] = self.translate(
            '<p>\n<iframe src="https://maps.example/?a=1&amp;b=2" height="300"></iframe></p>'
        )
        self.assertEqual((frame["url"], frame["height"]), ("https://maps.example/?a=1&b=2", 300))

    def test_tables(self):
        simple = "<table><tbody><tr><td>a</td></tr></tbody></table>"
        found = self.translate(
            f'<!-- wp:table --><figure class="wp-block-table">{simple}'
            "<figcaption>Tides</figcaption></figure>"
        )
        self.assertEqual([node["type"] for node in found], ["table", "paragraph"])

        odd = f'<table><tr><td><img src="{UPLOADS}/a.jpg" alt="x &amp; y"></td></tr></table>'
        [code] = self.translate(f"<!-- wp:table -->{odd}")
        self.assertEqual(code["type"], "html")
        self.assertIn('<img alt="x &amp; y" src="/media/1.jpg">', code["html"])

    def test_custom_html(self):
        [code] = self.translate(
            f'<!-- wp:html --><div class="x"><a href="{OLD}/about/">a</a>'
            f'<img src="{UPLOADS}/a.jpg" srcset="{UPLOADS}/a-3x2.jpg 3w" sizes="3px"></div>'
            "<!-- /wp:html -->"
        )
        self.assertEqual(
            code["html"], '<div class="x"><a href="/about/">a</a><img src="/media/1.jpg"></div>'
        )
        self.assertEqual(code["images"], [{"image": 1}])

    def test_other_files_stay_on_the_old_blog(self):
        for source in (
            f'<div class="wp-block-file"><a id="x" href="{UPLOADS}/a.pdf">Plan</a>'
            f'<a href="{UPLOADS}/a.pdf" class="wp-block-file__button" download>Download</a></div>',
            f'<p><a href="{UPLOADS}/a.pdf">Plan</a></p>',
        ):
            with self.subTest(source=source):
                expected = f'<p><a href="{UPLOADS}/a.pdf">Plan</a></p>'
                self.check(f"<!-- wp:x -->{source}", expected, (Problem.FILE, f"{UPLOADS}/a.pdf"))
        self.translate(
            f'<figure class="wp-block-video"><video src="{UPLOADS}/a.mp4"></video></figure>'
        )
        self.assertEqual(self.html, f'<p><a href="{UPLOADS}/a.mp4">a.mp4</a></p>')

    def test_a_cover_and_an_image_beside_text(self):
        for source in (
            f'<div class="wp-block-cover"><img src="{UPLOADS}/a.jpg"/><span></span>'
            "<div><p>a</p></div></div>",
            '<div class="wp-block-cover"><div class="wp-block-cover__image-background"'
            f' style="background-image:url({UPLOADS}/a.jpg)"></div><div><p>a</p></div></div>',
            f'<div class="wp-block-media-text"><figure><img src="{UPLOADS}/a.jpg"/></figure>'
            "<div><p>a</p></div></div>",
        ):
            with self.subTest(source=source):
                found = self.translate(f"<!-- wp:x -->{source}")
                self.assertEqual([node["type"] for node in found], ["image", "paragraph"])

    def test_what_has_no_counterpart_is_reported(self):
        self.check(
            '<!-- wp:latest-posts {"a":"}"} /--><!-- wp:acme/map /--><!-- wp:acme/map /-->'
            "<!-- wp:more --><!--more--><!-- /wp:more --><form>x</form><script>y</script>",
            "",
            (Problem.LEFT_OUT, "latest-posts"),
            (Problem.LEFT_OUT, "acme/map"),
            (Problem.LEFT_OUT, "form"),
            (Problem.LEFT_OUT, "script"),
        )

    def test_links(self):
        for url, expected in (
            (f"{OLD}/2024/05/a/", "/2024/05/a/"),
            ("http://www.old.example", "/"),
            (f"{OLD}/?p=7#b", "/?p=7#b"),
            ("https://sea.example/", "https://sea.example/"),
        ):
            with self.subTest(url=url):
                self.check(
                    f'<!-- wp:x --><p><a href="{url}">x</a></p>',
                    f'<p><a href="{expected}">x</a></p>',
                )
        self.check('<!-- wp:x --><p><a href="#top">x</a></p>', "<p>x</p>")

    def test_a_malformed_address_stops_nothing(self):
        found = self.translate(
            '<!-- wp:x --><p><a href="http://[your-url]/">x</a></p><p><img src="http://[x]/a.jpg"></p>'
        )
        self.assertEqual(found[0]["type"], "paragraph")


class ClassicTest(TranslatorCase):
    """Texts from before the blocks, which WordPress stores without paragraphs."""

    def test_blank_lines_separate_paragraphs(self):
        for source, expected in (
            ("a\r\n\r\nb\nc", "<p>a</p><p>b<br>c</p>"),
            ("a <em>b\nc</em> d\n\n\n&nbsp;\n\ne", "<p>a <em>b</em><br><em>c</em> d</p><p>e</p>"),
            ("a<br />\nb", "<p>a<br>b</p>"),
            (
                "<h2>A</h2>\nb\n<ul>\n<li>c</li>\n\n<li>d</li>\n</ul>\ne",
                "<h2>A</h2><p>b</p><ul><li>c</li><li>d</li></ul><p>e</p>",
            ),
            ("<blockquote>a\n\nb</blockquote>", "<blockquote><p>a</p><p>b</p></blockquote>"),
            ("<pre>a\n\nb</pre>", "<pre><code>a\n\nb</code></pre>"),
            ("a\n<!--more-->\nb", "<p>a</p><p>b</p>"),
        ):
            with self.subTest(source=source):
                self.check(source, expected)

    def test_a_caption(self):
        for source in (
            f'[caption id="x" align="alignleft" width="300"]<a href="{UPLOADS}/a.jpg">'
            f'<img src="{UPLOADS}/a-300x200.jpg" alt="" /></a> The <i>boat</i>[/caption]',
            f'[caption id="x" caption="The boat"]<img src="{UPLOADS}/a.jpg">[/caption]',
        ):
            with self.subTest(source=source):
                [image] = self.translate(source)
                self.assertEqual((image["type"], image["caption"]), ("image", "The boat"))
                self.assertEqual(self.problems, [])

    def test_a_gallery(self):
        images = [
            {
                "id": number,
                "src": f"{UPLOADS}/{number}.jpg",
                "alt": "",
                "caption": "c",
                "is_child": number < 3,
            }
            for number in (1, 2, 3)
        ]
        for source, expected in (
            ('a\n\n[gallery columns="2" ids="3,1"]\n\nb', [3, 1]),
            ("[gallery]", [1, 2]),
            ("[gallery][/gallery]", [1, 2]),
            ("[gallery exclude='1' ids='1,2,3']", [2, 3]),
        ):
            with self.subTest(source=source):
                self.files = FakeFiles()
                self.translate(source, *images)
                self.assertEqual(self.addresses, [f"{UPLOADS}/{number}.jpg" for number in expected])
        self.check("[gallery ids='8']", "", (Problem.LEFT_OUT, "gallery"))

    def test_an_address_in_a_line_of_its_own(self):
        found = self.translate("a\nhttps://youtube.com/watch?v=1\nb\n\nhttps://sea.example/")
        kinds = [node["type"] for node in found]
        self.assertEqual(kinds, ["paragraph", "embed", "paragraph", "paragraph"])
        self.assertIn('<a href="https://sea.example/">https://sea.example/</a>', self.html)
        self.assertEqual(self.problems, [])

        for source in (
            "[embed width='3']https://youtube.com/x[/embed]",
            "[youtube https://youtube.com/x]",
        ):
            with self.subTest(source=source):
                [video] = self.translate(source)
                self.assertEqual(video["url"], "https://youtube.com/x")

    def test_code(self):
        self.check(
            '[code lang="python"]\nif a < 1:\n\n    b([x])\n[/code]',
            '<pre><code class="language-python">if a &lt; 1:\n\n    b([x])</code></pre>',
        )

        self.check(
            "[html]<pre>a</pre><script>b</script>[/html]",
            '<pre><code class="language-html">'
            "&lt;pre&gt;a&lt;/pre&gt;&lt;script&gt;b&lt;/script&gt;</code></pre>",
        )

    def test_shortcodes_of_plugins(self):
        for source, expected, names in (
            ('[contact-form-7 id="1" title="C"]', "", ["contact-form-7"]),
            ("a [su_note]b[/su_note] c", "<p>a b c</p>", ["su_note"]),
            ("[toc]\n\na", "<p>a</p>", ["toc"]),
            ("a [sic] b […] c [1]", "<p>a [sic] b […] c [1]</p>", []),
            ('use [[gallery ids="1"]]', '<p>use [gallery ids="1"]</p>', []),
            ("x <code>[a b='1']</code>", "<p>x <code>[a b='1']</code></p>", []),
        ):
            with self.subTest(source=source):
                self.translate(source)
                self.assertEqual(self.html.replace("&#x27;", "'").replace("&quot;", '"'), expected)
                self.assertEqual(self.problems, [(Problem.SHORTCODE, f"[{n}]") for n in names])


class ReadTest(SimpleTestCase):
    def test_an_entry(self):
        terms = [
            ("category", "uncategorized", "Uncategorized"),
            ("category", "boats", "Boats &amp; ships"),
            ("post_tag", "sea", "Sea"),
            ("category", "sea-2", "sea"),
            ("post_format", "post-format-aside", "Aside"),
        ]
        cover = item(id=9, type="attachment", status="inherit", url=f"{UPLOADS}/c.jpg",
            title="c", excerpt="By Ada", meta={"_wp_attachment_image_alt": "A boat"})  # fmt: skip
        meta = {"_thumbnail_id": 9, "_wp_old_slug": "sovereign", "_yoast_wpseo_metadesc": "For X"}
        [found] = read(
            cover, item(title="A &amp; <i>b</i>", excerpt="Short", terms=terms, meta=meta)
        )

        self.assertEqual((found["title"], found["excerpt"]), ("A & b", "Short"))
        self.assertEqual(
            found["paths"],
            ["2025/03/04/going-sovereign", "?p=7", "2025/03/04/sovereign"],
        )
        self.assertEqual([tag["name"] for tag in found["tags"]], ["Boats & ships", "Sea"])
        self.assertEqual(
            found["cover"], {"src": f"{UPLOADS}/c.jpg", "alt": "A boat", "caption": "By Ada"}
        )
        self.assertEqual(found["mails"], ["ada@old.example"])
        self.assertEqual(found["share_description"], "For X")
        self.assertEqual((found["is_public"], found["hidden"]), (True, ""))
        self.assertEqual(found["published_at"], "2025-03-04 05:06:07")

    def test_who_may_read_it(self):
        for fields, is_public, hidden in (
            ({"status": "draft", "date": "0000-00-00 00:00:00"}, False, ""),
            ({"status": "future"}, False, ""),
            ({"status": "private"}, False, Problem.PRIVATE),
            ({"password": "x"}, True, Problem.PRIVATE),
        ):
            with self.subTest(fields=fields):
                [found] = read(item(**fields))
                self.assertEqual((found["is_public"], found["hidden"]), (is_public, hidden))
        self.assertEqual(read(item(status="trash"), item(status="auto-draft")), [])

    def test_addresses_with_other_letters(self):
        [found] = read(
            item(name="%d0%bc%d0%be%d1%80%d0%b5", link=f"{OLD}/%d0%bc%d0%be%d1%80%d0%b5/")
        )
        self.assertEqual((found["slug"], found["paths"][0]), ("море", "море"))

    def test_shared_blocks_and_footnotes(self):
        shared = item(id=3, type="wp_block", text="<!-- wp:paragraph --><p>Shared</p>")
        text = '<!-- wp:block {"ref":3} /--><!-- wp:footnotes /-->'
        notes = '[{"content":"One <em>note</em>","id":"a"}]'
        [found] = read(shared, item(text=text, meta={"footnotes": notes}))
        self.assertIn("<p>Shared</p>", found["text"])
        self.assertIn("<ol><li>One <em>note</em></li></ol>", found["text"])

    def test_a_shared_block_inside_of_itself(self):
        loop = '<!-- wp:block {"ref":3} /-->'
        read(item(id=3, type="wp_block", text=loop * 3), item(text=loop))

    def test_only_the_images_of_the_text_come_along(self):
        images = [
            item(id=n, type="attachment", status="inherit", url=f"{UPLOADS}/{n}.jpg", parent=p)
            for n, p in ((20, 7), (21, 0), (22, 0), (23, 0))
        ]
        text = '<img class="wp-image-21">[gallery ids="22"] [gallery]'
        [found] = read(*images, item(text=text))
        self.assertEqual([each["id"] for each in found["attachments"]], [20, 21, 22])

    def test_entries_of_plugins_are_counted(self):
        found = read(item(type="product"), item(type="product"), item(type="nav_menu_item"))
        self.assertEqual([each["title"] for each in found], ["product"])
        self.assertEqual(found[0]["refusal"], [Problem.TYPE, "2"])

    def test_several_files_in_an_archive(self):
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w") as file:
            file.writestr("a/1.xml", exported(item(id=1, date="2025-02-02 00:00:00")))
            file.writestr("a/2.xml", exported(item(id=2, date="2025-01-01 00:00:00")))
        found = importing.read_export(SimpleUploadedFile("x.zip", archive.getvalue()))
        self.assertEqual([each["paths"][-1] for each in found], ["?p=2", "?p=1"])

    def test_the_comments_at_the_start(self):
        # WordPress explains itself there. Looking through them must not take long.
        lines = b"\n".join(b"<!-- %d. Line of the head -->" % number for number in range(3000))
        data = exported(item()).replace(b"<rss", lines + b"\n<rss", 1)
        started = time.monotonic()
        self.assertEqual(len(importing.read_export(SimpleUploadedFile("export.xml", data))), 1)
        self.assertLess(time.monotonic() - started, 2)

    def test_files_that_macos_adds_to_an_archive(self):
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w") as file:
            file.writestr("export.xml", exported(item()))
            file.writestr("__MACOSX/._export.xml", b"\0\5\x16\7")
            file.writestr("._export.xml", b"\0\5\x16\7")
        found = importing.read_export(SimpleUploadedFile("x.zip", archive.getvalue()))
        self.assertEqual(len(found), 1)

    def test_the_network_of_the_blog_is_another_site(self):
        data = exported(item()).replace(
            b"<wp:base_site_url>https://old.example", b"<wp:base_site_url>http://wordpress.com/"
        )
        [found] = importing.read_export(SimpleUploadedFile("export.xml", data))
        self.assertEqual(found["own_hosts"], ["old.example"])

    def test_a_published_post_without_its_date_in_utc(self):
        date = "<wp:post_date>2025-03-04 06:00:00</wp:post_date><wp:post_date_gmt>"
        source = item(date="0000-00-00 00:00:00").replace("<wp:post_date_gmt>", date)
        self.assertEqual(read(source)[0]["published_at"], "2025-03-04 06:00:00")

    def test_control_characters(self):
        [found] = read(item(text="a\x0bb\x00c"))
        self.assertEqual(found["text"], "abc")

    def test_other_files(self):
        entity = b'<!DOCTYPE x [<!ENTITY a "aaaa">]>'
        for data in (
            b"<rss><channel><item/></channel></rss>",
            b"<html>",
            b"<",
            exported(item()).replace(b"<rss", entity + b"<rss", 1),
        ):
            with self.subTest(data=data[:60]), self.assertRaises(ValidationError):
                importing.read_export(SimpleUploadedFile("export.xml", data))
