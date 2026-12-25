# SPDX-License-Identifier: AGPL-3.0-or-later
import re
import time
from pathlib import Path
from unittest import mock
from xml.etree import ElementTree

from django.conf import settings
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from model_bakery import baker

from chapisho import content, diagrams
from chapisho.markdown import markdown
from chapisho.models import Membership, Site, User
from tests.test_content import document, paragraph

FLOW = "flowchart TD\n  A[Write] --> B{Done?}\n  B -- Yes --> C([Publish])"
# One of every kind that people know from Mermaid.
KINDS = {
    "flowchart": FLOW,
    "sequence": "sequenceDiagram\n  autonumber\n  actor A\n  A->>B: Hello\n  Note right of B: Hm",
    "pie": 'pie title Pets\n "Cats" : 40\n "Dogs" : 60',
    "gantt": "gantt\n title Plan\n section A\n One :crit, a1, 2026-01-01, 30d",
    "class": "classDiagram\n class Post{\n +String title\n }\n Post <|-- Note",
    "state": "stateDiagram-v2\n [*] --> Draft\n Draft --> [*]",
    "er": "erDiagram\n SITE ||--o{ POST : has",
    "git": "gitGraph\n commit\n branch dev\n commit",
    "mindmap": "mindmap\n root((Blog))\n  Text",
    "timeline": "timeline\n title T\n 2025 : A\n 2026 : B",
    "journey": "journey\n title J\n section S\n One: 5: Me",
    "quadrant": "quadrantChart\n x-axis L --> H\n A: [0.3, 0.6]",
    "xychart": "xychart-beta\n x-axis [a, b]\n bar [3, 7]",
    "sankey": "sankey-beta\n a,b,10\n b,c,5",
    "kanban": "kanban\n todo[Todo]\n  a[A]",
    "block": "block-beta\n columns 2\n a b",
    "packet": 'packet-beta\n 0-15: "A"',
    "architecture": "architecture-beta\n service a(database)[A]",
}


def diagram(code: str = FLOW, **fields) -> dict:
    return {"type": "diagram", "version": 1, "code": code} | fields


def page(*blocks: dict) -> str:
    return content.render(document(*blocks), {}, on_page=True)


class DrawingTest(SimpleTestCase):
    def test_every_kind_becomes_an_svg(self):
        for name, code in KINDS.items():
            with self.subTest(name):
                drawing = diagrams.draw(code)
                self.assertEqual(drawing.error, "")
                root = ElementTree.fromstring(drawing.svg)
                self.assertTrue(root.tag.endswith("}svg"))
                self.assertGreater(float(root.get("width", "0")), 0)

    def test_nothing_in_it_needs_an_exception_from_the_security_policy(self):
        for name, code in KINDS.items():
            with self.subTest(name):
                self.assertNotRegex(diagrams.draw(code).svg, r"\sstyle=|<style|<script|\son\w+=")

    def test_the_colors_of_the_author_survive(self):
        svg = diagrams.draw(f"{FLOW}\n  style A fill:#abcdef,stroke-width:3px").svg
        self.assertIn('fill="#abcdef"', svg)
        self.assertIn('stroke-width="3px"', svg)

    def test_hostile_text_stays_text(self):
        code = (
            'flowchart TD\n A["<script>alert(1)</script><img src=x onerror=alert(1)>"] --> B\n'
            ' B["</title></svg><b onclick=x>"]\n'
            ' click A "javascript:alert(1)"\n click B "https://evil.example/"\n'
            ' I@{ img: "https://evil.example/x.png", label: "I" }\n class A h-card\n'
        )
        svg = diagrams.draw(code).svg
        names = {element.tag.rpartition("}")[2] for element in ElementTree.fromstring(svg).iter()}
        self.assertLessEqual(names, diagrams.ELEMENTS)
        self.assertNotIn("evil.example", svg)
        self.assertNotIn("javascript:", svg)
        # Programs would read the author of the page from it.
        self.assertNotIn("h-card", svg)

    def test_an_svg_with_unknown_parts_is_refused(self):
        start = '<svg xmlns="http://www.w3.org/2000/svg">'
        for inside in (
            "<script>x</script>",
            "<foreignObject/>",
            "<image href='https://evil.example/'/>",
            '<x xmlns="http://www.w3.org/1999/xhtml"/>',
            "<g",
        ):
            with self.subTest(inside), self.assertRaises(ValueError):
                diagrams.safe(f"{start}{inside}</svg>")

    def test_unknown_attributes_are_dropped(self):
        svg = diagrams.safe(
            '<svg xmlns="http://www.w3.org/2000/svg"><rect onclick="x" width="1" fill="url(//x)" '
            'style="stroke:url(https://evil.example/);fill:#fff;position:fixed"/>'
            '<path fill="url(#d1-a)" class="wide pele-edge"/></svg>'
        )
        self.assertIn('<rect width="1" fill="#fff" />', svg)
        self.assertIn('<path fill="url(#d1-a)" class="pele-edge" />', svg)

    def test_a_mistake_is_explained(self):
        for code in ("flowchart TD\n A[[ -->", "hello"):
            with self.subTest(code):
                drawing = diagrams.draw(code)
                self.assertEqual(drawing.svg, "")
                self.assertTrue(drawing.error)

    def test_the_shape_and_the_font_of_the_author_survive(self):
        style = "rx:20px,ry:20px,stroke-linecap:round,letter-spacing:2px"
        svg = diagrams.draw(f"flowchart TD\n A[Write]\n style A {style}").svg
        for attribute in ('rx="20px"', 'ry="20px"', 'stroke-linecap="round"'):
            with self.subTest(attribute):
                self.assertIn(attribute, svg)
        self.assertNotIn("pele-round", svg)

    def test_a_power_stands_above_the_line(self):
        svg = diagrams.draw('flowchart TD\n A["x<sup>2</sup>"]').svg
        self.assertIn('baseline-shift="super"', svg)

    def test_the_style_sheet_defines_every_variable(self):
        styles = Path(settings.BASE_DIR, "assets/css/diagrams.css").read_text()
        used = set(re.findall(r"var\((--_[a-z]+)", diagrams.PELE.read_text()))
        self.assertTrue(used)
        self.assertLessEqual(used, set(re.findall(r"(--_[a-z]+):", styles)))

    def test_a_long_text_is_refused(self):
        self.assertTrue(diagrams.draw(f"{FLOW}\n%% {'x' * diagrams.MAX_CODE}").error)

    def interrupt(self, code: str) -> diagrams.Drawing:
        """Try to draw while the engine has no time."""

        diagrams.engine.cache_clear()
        with mock.patch.object(diagrams, "MAX_SECONDS", 0):
            return diagrams.draw(code)

    def test_an_interrupted_diagram_gets_another_chance_later(self):
        code = f"{FLOW}\n  C --> Later"
        self.addCleanup(diagrams.interrupted.clear)
        self.assertTrue(self.interrupt(code).error)

        # Others are not affected.
        self.assertTrue(diagrams.draw(f"{FLOW}\n  C --> Other").svg)
        # Not at once, since each attempt may cost a second.
        self.assertTrue(diagrams.draw(code).error)
        later = time.monotonic() + diagrams.RETRY_SECONDS + 1
        with mock.patch.object(diagrams.time, "monotonic", return_value=later):
            self.assertTrue(diagrams.draw(code).svg)

    def test_a_page_stops_drawing_after_a_while(self):
        blocks = [diagram(f"{FLOW}\n  C --> S{number}") for number in range(5)]
        diagrams.draw(FLOW)
        with mock.patch.object(diagrams, "MAX_SECONDS", 0):
            html = page(*blocks)
        self.assertEqual(html.count("<svg"), 1)
        self.assertEqual(html.count("language-mermaid"), 4)
        # The next view goes on.
        self.assertEqual(page(*blocks).count("<svg"), 5)

    def test_two_diagrams_on_a_page_share_no_ids(self):
        first, second = (
            set(re.findall(r'\sid="([^"]+)"', diagrams.draw(f"{KINDS['sankey']}\n c,d,{n}").svg))
            for n in (1, 2)
        )
        self.assertTrue(first and second)
        self.assertFalse(first & second)


class DiagramBlockTest(SimpleTestCase):
    def test_a_page_shows_the_drawing(self):
        html = page(diagram(caption="How <it> works", size="wide"))
        self.assertTrue(html.startswith('<figure class="diagram wide"><svg '))
        self.assertTrue(html.endswith("<figcaption>How &lt;it&gt; works</figcaption></figure>"))
        self.assertNotIn("flowchart TD", html)

    def test_a_description_stands_for_the_drawing(self):
        html = page(diagram(alt='From "draft" to post'))
        self.assertIn('<div role="img" aria-label="From &quot;draft&quot; to post"><svg ', html)

    def test_a_mistake_shows_the_text(self):
        html = page(diagram("flowchart TD\n A[[ -->"))
        self.assertEqual(
            html,
            '<figure class="diagram"><pre><code class="language-mermaid">'
            "flowchart TD\n A[[ --&gt;</code></pre></figure>",
        )

    def test_elsewhere_the_text_stands_as_code(self):
        html = content.render(document(diagram(caption="How")), {})
        self.assertIn('<code class="language-mermaid">flowchart TD', html)
        self.assertIn("<figcaption>How</figcaption>", html)
        self.assertNotIn("<svg", html)

    def test_an_empty_one_shows_nothing(self):
        for code in ("", " \n "):
            with self.subTest(code):
                state = document(diagram(code))
                self.assertEqual(content.render(state, {}, on_page=True), "")
                self.assertTrue(content.is_empty(state))
        self.assertFalse(content.is_empty(document(diagram())))

    def test_its_words_are_no_part_of_the_text(self):
        blocks = document(diagram(caption="How"), paragraph("Words here"))
        self.assertEqual(content.excerpt(blocks), "Words here")
        self.assertEqual(content.teaser(page(diagram(), paragraph("Words")), 99), "Words")
        self.assertEqual(content.plain_text(page(diagram())).strip(), "")

    def test_wrong_fields_are_refused(self):
        for fields in ({"code": 1}, {"size": "huge"}, {"caption": []}, {"alt": 1}):
            with self.subTest(fields), self.assertRaises(content.ContentError):
                content.render(document(diagram() | fields), {})

    def test_a_page_draws_within_a_limit(self):
        with mock.patch.object(diagrams, "MAX_SVG", 1000):
            html = page(diagram(), diagram(f"{FLOW}\n  C --> D"))
        self.assertEqual(html.count("<svg"), 1)
        self.assertEqual(html.count("language-mermaid"), 1)

    def test_markdown_gets_a_fence(self):
        text = markdown(document(diagram(caption="How *it* works")), {}, "https://a.example/")
        self.assertEqual(text, f"```mermaid\n{FLOW}\n```\n\nHow \\*it\\* works")
        self.assertEqual(markdown(document(diagram("")), {}, "https://a.example/"), "")


class PreviewTest(TestCase):
    def setUp(self):
        self.site = Site.objects.create(name="Ada", slug="ada")
        user = baker.make(User)
        baker.make(Membership, user=user, site=self.site, role="contributor")
        self.client.force_login(user)

    def draw(self, code: str) -> dict:
        response = self.client.post(reverse("draw_diagram", args=["ada"]), {"code": code})
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_the_editor_gets_the_drawing(self):
        answer = self.draw(f"\n{FLOW}\n")
        self.assertEqual(answer, {"svg": diagrams.draw(FLOW).svg, "error": ""})

    def test_the_editor_gets_the_reason_for_none(self):
        for code, error in (
            ("flowchart TD\n A[[ -->", "Line 2 is incomplete or wrong."),
            ("\n\nflowchart TD\n A[[ -->", "Line 4 is incomplete or wrong."),
            ("quadrantChart\n A: [3,4]", "Line 2 is incomplete or wrong."),
            ("flow", "Begin with the kind of the diagram, such as flowchart, pie or gantt."),
            ("x" * (diagrams.MAX_CODE + 1), "This diagram is too long."),
        ):
            with self.subTest(code[:20]):
                self.assertEqual(self.draw(code), {"svg": "", "error": error})

    def test_the_line_breaks_of_a_form_count_once(self):
        lines = "\n".join(["  A --> B"] * 400)
        code = f"flowchart TD\n{lines}\n%% {'x' * 5_900}"
        self.assertLess(len(code), diagrams.MAX_CODE)
        self.assertEqual(self.draw(code.replace("\n", "\r\n"))["error"], "")

    def test_the_reason_is_translated(self):
        self.client.cookies["django_language"] = "de"
        answer = self.draw("flowchart TD\n A[[ -->")
        self.assertEqual(answer["error"], "Zeile 2 ist unvollständig oder falsch.")
