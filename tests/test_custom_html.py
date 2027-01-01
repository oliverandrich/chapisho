# SPDX-License-Identifier: AGPL-3.0-or-later
"""The block for HTML of one's own: what readers get, and who may write it."""

import json
import re
from base64 import b64encode
from hashlib import sha256
from html import unescape
from typing import Any

from django.conf import settings
from django.test import SimpleTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from chapisho import content, custom_html
from chapisho.models import Domain, Page, Post, Site
from tests.test_media import showing
from tests.test_writing import Role, WritingCase, written
from tests.utils import SHIPPED_THEMES

HTML = '<div class="cards"><a href="/offer/">Strategy</a></div>'
CSS = ".cards { display: grid }"
CODE = f"<style>{CSS}</style>{HTML}"


def block(html: str = CODE, **fields: Any) -> dict[str, Any]:
    return {"type": "html", "html": html} | fields


class CleanTest(SimpleTestCase):
    def test_what_stays_and_what_goes(self):
        cases = {
            '<section id="a" data-x="1" aria-label="b" style="color: red">c</section>': None,
            '<svg viewBox="0 0 9 9"><path d="M0 0h9"></path></svg>': None,
            '<button type="button">a</button>': None,
            # An open element would swallow the rest of the page, and a closing one end it.
            "<div>a": "<div>a</div>",
            "a</div></article>b": "ab",
            "<script>a()</script>b": "b",
            "<style>a{}</style>b": "b",
            '<p onclick="a()">b</p>': "<p>b</p>",
            '<a href="javascript:a()">b</a>': "<a>b</a>",
            '<iframe src="https://a.example"></iframe>b': "b",
            # content.py marks its own blocks with them, and blog.py reads that.
            '<p data-host="a.example" data-provider="frame">b</p>': "<p>b</p>",
        }
        for source, expected in cases.items():
            with self.subTest(source):
                self.assertEqual(custom_html.clean(source), expected or source)

    @override_settings(SITE_URL="https://studio.example")
    def test_an_image_of_the_studio_loads_from_the_blog(self):
        html = custom_html.clean('<img src="https://studio.example/media/a.jpg">')
        self.assertEqual(html, '<img src="/media/a.jpg">')

    def test_the_page_gets_the_code_too(self):
        style = f"<style>{custom_html.scoped(CSS)}</style>"
        cases = {
            CODE: style + HTML,
            # Its rules hold for the whole block, so it must not stand deeper in there.
            f"<div>a<style>{CSS}</style></div>": f"{style}<div>a</div>",
            f'<style media="print">{CSS}</style>a': f"{style.replace('>', ' media="print">', 1)}a",
            "<style> </style>a": "a",
            '<p>a</p><script>b("<p>") && c</script><p>d</p>': None,
            "<script>\nb()\r\nc()</script>": "<script>\nb()\nc()</script>",
            '<script src="https://a.example/b.js"></script>a': "a",
            "<div><script>a()": "<div><script>a()</script></div>",
            "<!doctype html><html><head><title>T</title></head><body>a</body></html>": "a",
            # Together, both would let the script go on after its end.
            '<script>a("<!-- <script>")</script><p>b</p>': (
                r'<script>a("<!-- \u003Cscript>")</script><p>b</p>'
            ),
            # An SVG holds code as text, in which some characters are escaped.
            "<svg><style>a &gt; b { }</style><path></path></svg>": (
                f"<style>{custom_html.scoped('a > b { }')}</style><svg><path></path></svg>"
            ),
            "<svg><script><![CDATA[a(b => c && '</script>')]]></script><g></g></svg>d": (
                r"<svg><g></g></svg>d<script>a(b => c && '\u003C/script>')</script>"
            ),
            '<svg></svg><script>a("<svg>") || "&gt;"</script>': None,
            "<script><!-- <script>": r"<script><!-- \u003Cscript></script>",
        }
        for source, expected in cases.items():
            with self.subTest(source):
                self.assertEqual(custom_html.for_page(source), expected or source)

    def test_no_css_ends_its_element(self):
        for css in ("a{} </style><script>b()</script>", "<}/style><script>b()</script>"):
            with self.subTest(css):
                self.assertNotIn("</style", custom_html.scoped(css))

    def test_no_css_ends_its_scope(self):
        cases = {
            "a { } } body { }": "a { }   body { }",
            "a { b { } } }": "a { b { } }  ",
            # These braces belong to no rule.
            'a { content: "}" } /* } */ b { }': None,
            r"a { content: '\'}' } \} { }": None,
            "a { background: url(b}c) }": None,
            # Such a one opens nothing, so the next one is too many.
            '"{" } body { }': '"{"   body { }',
            "/* { */ } body { }": "/* { */   body { }",
            "url({) } body { }": "url({)   body { }",
            r"\{ } body { }": r"\{   body { }",
            # A string ends with its line.
            '"a\n} body { }': '"a\n  body { }',
            "</* { */ } b { }": r"<\/* { */ } b { }",
        }
        for css, expected in cases.items():
            with self.subTest(css):
                expected = css if expected is None else expected
                self.assertEqual(custom_html.scoped(css), "@scope {\n" + expected + "\n}")

        [problem] = custom_html.problems("<style>a { } }</style>", set())
        self.assertIn("}", problem)
        self.assertEqual(custom_html.problems("<style>a { }</style> }", set()), [])
        # Each one has a scope of its own.
        two = "<style>a {</style><style>b { } }</style>"
        self.assertEqual(custom_html.problems(two, set()), [problem])

    def test_what_the_editor_says(self):
        cases = {
            '<img src="https://cdn.example/a.jpg">': "cdn.example",
            '<iframe src="/a"></iframe>': "iframe",
            '<p onclick="a()">b</p>': "onclick",
        }
        for source, expected in cases.items():
            with self.subTest(source):
                [problem] = custom_html.problems(source, set())
                self.assertIn(expected, problem)

        scripts = (
            '<script src="https://cdn.example/a.js"></script>',
            '<script>import { a } from "https://cdn.example/a.js"</script>',
            "<script>await import('https://cdn.example/a.js')</script>",
        )
        for code in scripts:
            with self.subTest(code):
                [problem] = custom_html.problems(code, set())
                self.assertIn("cdn.example", problem)
        for address in ("https://ada.example/a.js", "/a.js"):
            with self.subTest(address):
                own = f'<script src="{address}"></script>'
                [problem] = custom_html.problems(own, {"ada.example"})
                self.assertIn("script", problem)
        link = """<script>location = "https://a.example/"; b = '<iframe>'</script>"""
        self.assertEqual(custom_html.problems(link, set()), [])

        remote = "<style>a { background: url('https://cdn.example/a.png') }</style>"
        self.assertIn("cdn.example", custom_html.problems(remote, set())[0])
        links = '<a href="https://a.example">a</a><img src="https://ada.example/media/a.jpg">'
        self.assertEqual(custom_html.problems(links, {"ada.example"}), [])


class RenderTest(SimpleTestCase):
    def test_the_page_holds_both_and_other_places_the_html_alone(self):
        state = showing(block(size="wide"))
        page = content.render(state, {}, on_page=True)
        self.assertEqual(
            page,
            f'<div class="custom-html wide"><style>{custom_html.scoped(CSS)}</style>{HTML}</div>',
        )
        self.assertEqual(content.render(state, {}), f"<div>{HTML}</div>")
        self.assertEqual(content.plain_text(page).strip(), "Strategy")

    def test_a_script_runs_on_the_page_alone(self):
        script = '<script>a("<p>")</script>'
        state = showing(block(CODE + script))
        page = content.render(state, {}, on_page=True)
        self.assertIn(f"{HTML}{script}</div>", self.framed(page))
        self.assertNotIn("script", content.render(state, {}))
        self.assertEqual(content.plain_text(page).split(), ["Strategy"])

        # It may build everything that readers see.
        alone = showing(block("<script>a()</script>"))
        self.assertIn("a()", self.framed(content.render(alone, {}, on_page=True)))
        self.assertFalse(content.is_empty(alone))

    def framed(self, page: str) -> str:
        """The document in the frame. Outside of it, the page holds no script."""

        [frame] = content.CODE_FRAME.finditer(page)
        self.assertNotIn("<script", page)
        self.assertNotIn("allow-same-origin", page)
        return unescape(frame["document"])

    def test_code_with_a_script_never_stands_in_the_page_itself(self):
        for code in (
            "<script>a()</script>",
            '<script type="application/json">{}</script>',
            "<svg><script>a()</script></svg>",
            "<SCRIPT>a()",
        ):
            with self.subTest(code):
                self.framed(content.render(showing(block(code)), {}, on_page=True))

        # Text that looks like the frame is no frame.
        text = {"type": "text", "text": '<iframe srcdoc="<script>a()</script>"></iframe>'}
        state = showing({"type": "paragraph", "children": [text]})
        page = content.render(state, {}, on_page=True)
        self.assertIsNone(content.CODE_FRAME.search(page))

    def test_a_teaser_leaves_out_the_heading_of_a_block_with_a_script(self):
        code = "<h2>Calculator</h2><p>Enter a value</p>"
        for script in ("", "<script>a()</script>"):
            with self.subTest(script):
                page = content.render(showing(block(code + script)), {}, on_page=True)
                self.assertEqual(content.teaser(page, 100).strip(), "Enter a value")

    def test_the_frame_keeps_its_place_free(self):
        code = "<script>a()</script>"
        for fields, expected in (
            ({}, []),
            ({"height": 300}, ["height: 300px"]),
            ({"height": 300, "narrowHeight": 480}, ["height: 300px", "height: 480px"]),
            ({"height": -4}, []),
            ({"height": 10**9}, ["height: 5000px"]),
        ):
            with self.subTest(fields):
                page = content.render(showing(block(code) | fields), {}, on_page=True)
                style = page.partition("<iframe")[0]
                self.assertEqual(re.findall(r"height: \d+px", style), expected)

    def test_the_studio_shows_the_code_and_never_the_html(self):
        html = '<p hx-post="/delete/" hx-trigger="load">a</p>'
        [shown] = content.rendered_blocks(showing(block(f"<style>{CSS}</style>{html}")), {})
        self.assertNotIn("<p hx", shown.html)
        self.assertIn("display", shown.html)
        self.assertIn('<code class="language-html">', shown.html)
        self.assertFalse(shown.is_text)

        [other] = content.rendered_blocks(showing(block(f"{html}b")), {})
        self.assertNotEqual(shown.key, other.key)
        [wide] = content.rendered_blocks(showing(block(html, size="wide")), {})
        self.assertNotEqual(shown.key, wide.key)

    def test_what_is_no_block_of_the_editor(self):
        for fields in ({"html": 1}, {"size": "huge"}, {"images": [1]}, {"height": "a"}):
            with self.subTest(fields), self.assertRaises(content.ContentError):
                content.render(showing(block() | fields), {})
        with self.assertRaises(content.TooLongError):
            content.render(showing(block("a" * (custom_html.MAX_LENGTH + 1))), {})

    def test_what_other_parts_read(self):
        state = showing(block("<p>Fog</p><div>Sea</div>", images=[{"image": 7}]))
        self.assertEqual(content.image_ids(state), {7})
        self.assertEqual(content.words(state), "Fog Sea")
        self.assertEqual(content.excerpt(state), "Fog Sea")
        self.assertFalse(content.is_empty(showing(block("<svg></svg>"))))
        for nothing in (
            "",
            "<!-- a -->",
            "<style>a {}</style>",
            '<iframe src="https://a.example"></iframe>',
        ):
            with self.subTest(nothing):
                self.assertTrue(content.is_empty(showing(block(nothing))))


class BlogTest(WritingCase):
    def policy(self, path: str) -> tuple[str, str]:
        with self.settings(SECURE_CSP=settings.CONTENT_SECURITY_POLICY):
            response = self.client.get(path, headers={"host": "ada.example"})
        self.assertEqual(response.status_code, 200)
        return response["Content-Security-Policy"], response.text

    def test_the_policy_admits_this_css_alone(self):
        Domain.objects.create(site=self.site, host="ada.example", is_primary=True)
        for model in (Post, Page):
            for theme in SHIPPED_THEMES:
                with self.subTest(model=model, theme=theme):
                    Site.objects.filter(pk=self.site.pk).update(theme=theme)
                    entry = self.entry(model, draft__content=showing(block()), slug=f"a-{theme}")
                    entry.publish(timezone.now())
                    policy, page = self.policy(f"/{entry.address}/")
                    digest = b64encode(sha256(custom_html.scoped(CSS).encode()).digest())
                    self.assertIn(f"'sha256-{digest.decode()}'", policy)
                    self.assertIn("style-src-attr 'unsafe-inline'", policy)
                    self.assertNotIn("unsafe-inline", policy.replace("style-src-attr 'unsafe", ""))
                    self.assertIn(HTML, page)

        # The CSS must not hide the script from the search for both.
        tricky = "/* <script> */ b { }"
        code = f'<style media="print">{tricky}</style><script type="module">a()\r\nb()</script>'
        entry = self.entry(draft__content=showing(block(code)), slug="c")
        entry.publish(timezone.now())
        policy, page = self.policy(f"/{entry.address}/")
        [frame] = content.CODE_FRAME.finditer(page)
        for shown in (custom_html.scoped(tricky), "a()\nb()"):
            with self.subTest(shown):
                self.assertIn(shown, unescape(frame["document"]))
                digest = b64encode(sha256(shown.encode()).digest()).decode()
                self.assertIn(f"'sha256-{digest}'", policy)
        self.assertNotIn("unsafe-inline", policy.split("script-src")[1].split(";")[0])

        other = self.entry(draft__content=written("a"), slug="b")
        other.publish(timezone.now())
        self.assertNotIn("sha256", self.policy(f"/{other.address}/")[0])

    def test_the_frame_has_the_stylesheets_of_the_theme(self):
        Domain.objects.create(site=self.site, host="ada.example", is_primary=True)
        entry = self.entry(draft__content=showing(block("<script>a()</script>")), slug="a")
        entry.publish(timezone.now())
        for theme, style in (("default", "tailwind.css"), ("plain", "theme.css")):
            with self.subTest(theme):
                Site.objects.filter(pk=self.site.pk).update(theme=theme)
                _policy, page = self.policy(f"/{entry.address}/")
                [frame] = content.CODE_FRAME.finditer(page)
                self.assertIn(f"themes/{theme}/{style}", unescape(frame["document"]))

    def test_feeds_complete_every_address(self):
        Domain.objects.create(site=self.site, host="ada.example", is_primary=True)
        html = (
            '<img src="/media/a.png" srcset="/media/a.png, /media/b.png 2x, //c.example/d.png 3x">'
            '<video poster="/media/c.png"></video><form action="/send/"></form><p>src="/x"</p>'
        )
        self.entry(draft__content=showing(block(html)), slug="a").publish(timezone.now())
        feed = self.client.get("/feed.json", headers={"host": "ada.example"}).json()
        shown = feed["items"][0]["content_html"]
        root = "http://ada.example"
        self.assertIn(f'srcset="{root}/media/a.png, {root}/media/b.png 2x, //c.', shown)
        self.assertIn(f'poster="{root}/media/c.png"', shown)
        self.assertIn(f'action="{root}/send/"', shown)
        self.assertIn('<p>src="/x"</p>', shown)


class RightTest(WritingCase):
    def test_only_editors_and_admins_write_code(self):
        for role, expected in {
            Role.CONTRIBUTOR: 400,
            Role.AUTHOR: 400,
            Role.EDITOR: 200,
            Role.ADMIN: 200,
        }.items():
            with self.subTest(role):
                post = self.entry(author=self.sign_in(role))
                self.assertIs(
                    self.data(self.client.get(self.url("edit", post)))["mayCode"], expected == 200
                )
                response = self.save(post, content=showing(block()))
                self.assertEqual(response.status_code, expected)

    def test_an_author_keeps_moves_and_restores_the_block_of_an_editor(self):
        post = self.entry(author=self.sign_in(Role.AUTHOR), draft__content=showing(block()))
        shown = self.data(self.client.get(self.url("edit", post)))["shownCode"]
        moved = [*written("a")["root"]["children"], block(size="wide")]
        for content_, expected in (
            (showing(*moved), 200),
            (showing(block(f"{CODE}<style>b {{}}</style>")), 400),
            (showing(block("<p>b</p>")), 400),
            (showing(block(f"{CODE}<script>b()</script>")), 400),
            # Cut, and put back with undo.
            (written("a"), 200),
            (showing(block()), 200),
        ):
            post.refresh_from_db()
            response = self.save(post, content=content_, shownCode=shown)
            self.assertEqual(response.status_code, expected, response.text)

        post.refresh_from_db()
        self.save(post, content=written("a"))
        post.refresh_from_db()
        other = self.entry(author=post.author)
        foreign = self.save(other, content=showing(block()), shownCode=shown)
        self.assertEqual(foreign.status_code, 400)


class PreviewTest(WritingCase):
    def test_the_server_cleans_the_code_for_the_preview(self):
        self.sign_in(Role.AUTHOR)
        url = reverse("check_code", args=["ada"])
        code = {"html": f"<div onclick='a()'>b<style>{CSS}</style>"}
        answer = self.client.post(url, {"code": json.dumps(code)}).json()
        style = f"<style>{custom_html.scoped(CSS)}</style>"
        self.assertEqual(answer["html"], f"{style}<div>b</div>")
        self.assertEqual(len(answer["problems"]), 1)
        for wrong in ("", "[]", '{"html": 1}', "{"):
            with self.subTest(wrong):
                self.assertEqual(self.client.post(url, {"code": wrong}).status_code, 400)

    def test_the_frame_has_no_rights_in_the_studio(self):
        self.sign_in(Role.AUTHOR)
        response = self.client.get(reverse("code_frame", args=["ada"]))
        policy = response["Content-Security-Policy"]
        self.assertIn("sandbox allow-scripts", policy)
        self.assertIn("themes/default/tailwind.css", response.text)
        self.assertNotIn("allow-same-origin", policy)
        self.assertIn("default-src 'none'", policy)
        self.assertIn("frame-ancestors 'self'", policy)
        self.assertNotEqual(response.get("X-Frame-Options"), "DENY")
