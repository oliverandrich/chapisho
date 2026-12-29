# SPDX-License-Identifier: AGPL-3.0-or-later
"""The block for HTML and CSS of one's own: what readers get, and who may write it."""

import json
from base64 import b64encode
from hashlib import sha256
from typing import Any

from django.conf import settings
from django.test import SimpleTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from chapisho import content, custom_html
from chapisho.models import Domain, Page, Post, Site
from tests.test_media import showing
from tests.test_writing import Role, WritingCase, written

HTML = '<div class="cards"><a href="/offer/">Strategy</a></div>'
CSS = ".cards { display: grid }"


def block(html: str = HTML, css: str = CSS, **fields: Any) -> dict[str, Any]:
    return {"type": "html", "html": html, "css": css} | fields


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

        [problem] = custom_html.problems(custom_html.Code("", "a { } }"), set())
        self.assertIn("}", problem)
        self.assertEqual(custom_html.problems(custom_html.Code("", "a { }"), set()), [])

    def test_what_the_editor_says(self):
        cases = {
            '<img src="https://cdn.example/a.jpg">': "cdn.example",
            '<iframe src="/a"></iframe>': "iframe",
            '<p onclick="a()">b</p>': "onclick",
        }
        for source, expected in cases.items():
            with self.subTest(source):
                [problem] = custom_html.problems(custom_html.Code(source), set())
                self.assertIn(expected, problem)

        scripts = (
            custom_html.Code('<script src="https://cdn.example/a.js"></script>'),
            custom_html.Code(js='import { a } from "https://cdn.example/a.js"'),
            custom_html.Code(js="await import('https://cdn.example/a.js')"),
        )
        for code in scripts:
            with self.subTest(code):
                [problem] = custom_html.problems(code, set())
                self.assertIn("cdn.example", problem)
        own = custom_html.Code('<script src="https://ada.example/a.js"></script>')
        [problem] = custom_html.problems(own, {"ada.example"})
        self.assertIn("script", problem)
        link = custom_html.Code(js='location = "https://a.example/"')
        self.assertEqual(custom_html.problems(link, set()), [])

        remote = custom_html.Code("", "a { background: url('https://cdn.example/a.png') }")
        self.assertIn("cdn.example", custom_html.problems(remote, set())[0])
        links = '<a href="https://a.example">a</a><img src="https://ada.example/media/a.jpg">'
        self.assertEqual(custom_html.problems(custom_html.Code(links), {"ada.example"}), [])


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
        script = 'a("</script><!-- b")'
        state = showing(block(js=script))
        page = content.render(state, {}, on_page=True)
        inner = r'a("\x3C/script>\x3C!-- b")'
        self.assertIn(f'{HTML}<script type="module">{inner}</script></div>', page)
        self.assertNotIn("script", content.render(state, {}))
        self.assertEqual(content.plain_text(page).strip(), "Strategy")
        [shown] = content.rendered_blocks(state, {})
        self.assertIn('<code class="language-javascript">', shown.html)

        # It may build everything that readers see.
        alone = showing(block("", "", js="a()"))
        self.assertIn("a()", content.render(alone, {}, on_page=True))
        self.assertFalse(content.is_empty(alone))

    def test_the_studio_shows_the_code_and_never_the_html(self):
        html = '<p hx-post="/delete/" hx-trigger="load">a</p>'
        [shown] = content.rendered_blocks(showing(block(html)), {})
        self.assertNotIn("<p hx", shown.html)
        self.assertIn("display", shown.html)
        self.assertFalse(shown.is_text)

        [other] = content.rendered_blocks(showing(block(html, "b {}")), {})
        self.assertNotEqual(shown.key, other.key)
        [wide] = content.rendered_blocks(showing(block(html, size="wide")), {})
        self.assertNotEqual(shown.key, wide.key)

    def test_what_is_no_block_of_the_editor(self):
        for fields in ({"html": 1}, {"css": None}, {"size": "huge"}, {"images": [1]}):
            with self.subTest(fields), self.assertRaises(content.ContentError):
                content.render(showing(block() | fields), {})
        with self.assertRaises(content.TooLongError):
            content.render(showing(block(css="a" * (custom_html.MAX_LENGTH + 1))), {})

    def test_what_other_parts_read(self):
        state = showing(block("<p>Fog</p><div>Sea</div>", images=[{"image": 7}]))
        self.assertEqual(content.image_ids(state), {7})
        self.assertEqual(content.words(state), "Fog Sea")
        self.assertEqual(content.excerpt(state), "Fog Sea")
        self.assertFalse(content.is_empty(showing(block("<svg></svg>"))))
        for nothing in ("", "<!-- a -->", '<iframe src="https://a.example"></iframe>'):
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
            for theme in ("default", "plain"):
                with self.subTest(model=model, theme=theme):
                    Site.objects.filter(pk=self.site.pk).update(theme=theme)
                    entry = self.entry(model, content=showing(block()), slug=f"a-{theme}")
                    entry.publish(timezone.now())
                    policy, page = self.policy(f"/{entry.address}/")
                    digest = b64encode(sha256(custom_html.scoped(CSS).encode()).digest())
                    self.assertIn(f"'sha256-{digest.decode()}'", policy)
                    self.assertIn("style-src-attr 'unsafe-inline'", policy)
                    self.assertNotIn("unsafe-inline", policy.replace("style-src-attr 'unsafe", ""))
                    self.assertIn(HTML, page)

        # The CSS must not hide the script from the search for both.
        tricky = '/* <script type="module"> */ b { }'
        entry = self.entry(content=showing(block(css=tricky, js="a()\r\nb()")), slug="c")
        entry.publish(timezone.now())
        policy, page = self.policy(f"/{entry.address}/")
        for code in (custom_html.scoped(tricky), "a()\nb()"):
            with self.subTest(code):
                self.assertIn(code, page)
                digest = b64encode(sha256(code.encode()).digest()).decode()
                self.assertIn(f"'sha256-{digest}'", policy)
        self.assertNotIn("unsafe-inline", policy.split("script-src")[1].split(";")[0])

        other = self.entry(content=written("a"), slug="b")
        other.publish(timezone.now())
        self.assertNotIn("sha256", self.policy(f"/{other.address}/")[0])

    def test_feeds_complete_every_address(self):
        Domain.objects.create(site=self.site, host="ada.example", is_primary=True)
        html = (
            '<img src="/media/a.png" srcset="/media/a.png, /media/b.png 2x, //c.example/d.png 3x">'
            '<video poster="/media/c.png"></video><form action="/send/"></form><p>src="/x"</p>'
        )
        self.entry(content=showing(block(html)), slug="a").publish(timezone.now())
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
        post = self.entry(author=self.sign_in(Role.AUTHOR), content=showing(block()))
        shown = self.data(self.client.get(self.url("edit", post)))["shownCode"]
        moved = [*written("a")["root"]["children"], block(size="wide")]
        for content_, expected in (
            (showing(*moved), 200),
            (showing(block(css="b {}")), 400),
            (showing(block("<p>b</p>")), 400),
            (showing(block(js="b()")), 400),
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
        code = {"html": "<div onclick='a()'>b", "css": CSS}
        answer = self.client.post(url, {"code": json.dumps(code)}).json()
        self.assertEqual(answer["html"], "<div>b</div>")
        self.assertEqual(answer["css"], custom_html.scoped(CSS))
        self.assertEqual(len(answer["problems"]), 1)
        for wrong in ("", "[]", '{"html": 1}', "{"):
            with self.subTest(wrong):
                self.assertEqual(self.client.post(url, {"code": wrong}).status_code, 400)

    def test_the_frame_has_no_rights_in_the_studio(self):
        self.sign_in(Role.AUTHOR)
        response = self.client.get(reverse("code_frame", args=["ada"]))
        policy = response["Content-Security-Policy"]
        self.assertIn("sandbox allow-scripts", policy)
        self.assertNotIn("allow-same-origin", policy)
        self.assertIn("default-src 'none'", policy)
        self.assertIn("frame-ancestors 'self'", policy)
        self.assertNotEqual(response.get("X-Frame-Options"), "DENY")
