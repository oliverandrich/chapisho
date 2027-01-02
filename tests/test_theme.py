# SPDX-License-Identifier: AGPL-3.0-or-later
"""The templates of a theme may come from anybody. They show data and cannot stop the server."""

import contextlib
import json
import time
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from django.conf import global_settings, settings
from django.contrib.staticfiles import finders
from django.test import SimpleTestCase
from django.utils import timezone, translation
from liquid.exceptions import LiquidError
from markupsafe import Markup

from chapisho.theme import Theme, load, names

LOCALES = {
    "en": {
        "more": "Read more",
        "by": "By {name}",
        "posts": {"one": "{count} post", "other": "{count} posts"},
        "only_english": "Fallback",
    },
    "de": {"more": "Weiterlesen", "posts": {"one": "{count} Beitrag", "other": "{count} Beiträge"}},
    "pl": {"posts": {"one": "{count} wpis", "few": "{count} wpisy", "many": "{count} wpisów"}},
}


class ThemeCase(SimpleTestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name, "mine")
        for name in ("templates", "locales"):
            (self.folder / name).mkdir(parents=True)
        self.write("layout", "{{ content_for_layout }}")
        for language, texts in LOCALES.items():
            (self.folder / "locales" / f"{language}.json").write_text(json.dumps(texts))

    def write(self, name: str, source: str) -> None:
        (self.folder / "templates" / f"{name}.liquid").write_text(source)

    def render(self, source: str, **data) -> str:
        self.write("page", source)
        return Theme(self.folder).render("page", data)


class RenderTest(ThemeCase):
    def test_the_layout_surrounds_the_page(self):
        self.write("layout", "<main>{{ content_for_layout }}</main>{{ name }}")
        self.assertEqual(self.render("<p>{{ name }}</p>", name="Ada"), "<main><p>Ada</p></main>Ada")

    def test_the_words_of_html_are_escaped_once(self):
        for html, words in (
            ("<p>Salt &amp; wind</p><p>Low tide</p>", "Salt &amp; wind Low tide"),
            ("One<br>two <em>three</em>.", "One two three."),
            # Such a text must not become an element.
            ("<p>The tag &lt;script&gt;</p>", "The tag &lt;script&gt;"),
            ("<style>@media (width < 40rem) { a { color: teal } }</style><p>Sea</p>", "Sea"),
            ("<p>Sea</p><script>if (a < b) run()</script><p>Salt</p>", "Sea Salt"),
        ):
            with self.subTest(html=html):
                self.assertEqual(self.render("{{ html | strip_html }}", html=Markup(html)), words)

        # Somebody wrote this text so, and it is no HTML.
        self.assertEqual(self.render("{{ t | strip_html }}", t="&amp; <b>x</b>"), "&amp;amp; x")

    def test_text_is_escaped_and_html_is_not(self):
        html = self.render("{{ text }}{{ html }}", text="<b>", html=Markup("<i>x</i>"))
        self.assertEqual(html, "&lt;b&gt;<i>x</i>")

    def test_a_template_renders_another_one(self):
        self.write("card", "[{{ post.title }}]")
        posts = [{"title": "A"}, {"title": "B"}]
        source = "{% for post in posts %}{% render 'card', post: post %}{% endfor %}"
        self.assertEqual(self.render(source, posts=posts), "[A][B]")

    def test_two_pages_do_not_share_their_data(self):
        self.write("name", "{{ name }}")
        self.write("page", "{% render 'name', name: name %}{{ secret }}")
        theme = Theme(self.folder)
        self.assertEqual(theme.render("page", {"name": "Ada", "secret": "x"}), "Adax")
        self.assertEqual(theme.render("page", {"name": "Bob"}), "Bob")

    def test_large_contents_are_shown(self):
        # A long post is no attack.
        content = Markup("<p>word</p>" * 100_000)
        source = "{% for post in posts %}{{ post.content | default: '-' }}{% endfor %}"
        html = self.render(source, posts=[{"content": content}] * 3)
        self.assertEqual(len(html), 3 * len(content))

    def test_an_asset_has_an_address(self):
        self.assertEqual(self.render("{{ 'a.css' | asset_url }}"), "/static/themes/mine/a.css")


class LanguageTest(ThemeCase):
    def test_texts_follow_the_language(self):
        for language, text in (
            ("en", "Read more"),
            ("de", "Weiterlesen"),
            ("de-at", "Weiterlesen"),
        ):
            with self.subTest(language), translation.override(language):
                self.assertEqual(self.render("{{ 'more' | t }}"), text)

    def test_a_missing_text_appears_in_english(self):
        with translation.override("de"):
            self.assertEqual(self.render("{{ 'only_english' | t }}"), "Fallback")
        with translation.override("sw"):
            self.assertEqual(self.render("{{ 'more' | t }}"), "Read more")
        self.assertEqual(self.render("{{ 'unknown' | t }}"), "unknown")

    def test_each_language_has_its_plural_forms(self):
        source = "{% for n in numbers %}{{ 'posts' | t: count: n }} {% endfor %}"
        for language, text in {
            "en": "1 post 3 posts 5 posts ",
            "de": "1 Beitrag 3 Beiträge 5 Beiträge ",
            "pl": "1 wpis 3 wpisy 5 wpisów ",
        }.items():
            with self.subTest(language), translation.override(language):
                self.assertEqual(self.render(source, numbers=[1, 3, 5]), text)

    def test_inserted_values_are_escaped(self):
        html = self.render("{{ 'by' | t: name: name }}", name="<b>")
        self.assertEqual(html, "By &lt;b&gt;")

    def test_dates_follow_the_language_and_the_time_zone(self):
        date = datetime(2026, 12, 24, 23, 30, tzinfo=UTC)
        with translation.override("de"), timezone.override("Europe/Berlin"):
            html = self.render("{{ d | date }}|{{ d | date: 'iso' }}|{{ none | date }}", d=date)
        self.assertEqual(html, "25. Dezember 2026|2026-12-25T00:30:00+01:00|")

    def test_every_language_of_a_blog_works(self):
        date = datetime(2026, 12, 24, tzinfo=UTC)
        for language, _name in global_settings.LANGUAGES:
            with self.subTest(language), translation.override(language):
                html = self.render("{{ 'posts' | t: count: 2 }} {{ d | date }}", d=date)
                self.assertIn("2", html)


class InstalledThemesTest(SimpleTestCase):
    def test_the_default_theme_comes_first(self):
        self.assertEqual(names(), ["default", "microblog", "photos", "plain"])

    def test_every_theme_is_complete(self):
        languages = {language for language, _name in settings.LANGUAGES}
        for name in names():
            # `manage.py tailwind build` writes a tailwind.css.
            style = "theme.css" if name == "plain" else "tailwind.css"
            self.assertTrue(finders.find(f"themes/{name}/{style}"))
            texts = load(name).texts
            self.assertLessEqual(languages, set(texts))
            self.assertLessEqual({"theme_name", "theme_description"}, set(texts["en"]))
            for language, own in texts.items():
                with self.subTest(theme=name, language=language):
                    self.assertEqual(own.keys(), texts["en"].keys())


class HostileThemeTest(ThemeCase):
    def test_a_theme_sees_only_its_data(self):
        for source in (
            "{{ settings.SECRET_KEY }}",
            "{{ name.__class__ }}{{ name.upper }}",
            "{{ site.__class__ }}{{ site.items }}{{ site.clear }}",
        ):
            with self.subTest(source):
                self.assertEqual(self.render(source, name="Ada", site={"a": 1}), "")

    def test_a_theme_reads_only_its_templates(self):
        (self.folder / "secret.liquid").write_text("secret")
        for name in ("../secret", "../secret.liquid", "/etc/hosts", "missing"):
            with self.subTest(name), self.assertRaises(LiquidError):
                self.render(f"{{% render '{name}' %}}")

    def test_a_theme_cannot_use_up_the_server(self):
        self.write("self", "{% render 'self' %}")
        self.write("empty", "")
        self.write("many", "{% for i in (1..5000) %}{% render 'empty' %}{% endfor %}")
        loop = "{% for i in (1..15000) %}"
        ten = "'xxxxxxxxxx'"
        grow = "{% assign s = s | append: s %}"
        # 81,920 characters, and as many items.
        text = f"{{% assign s = {ten} %}}" + grow * 13
        items = text + "{% assign l = s | split: '' %}"
        condition = " or ".join(["a == b"] * 5000)

        for name, source in {
            "nested loops": loop * 3 + "x" + "{% endfor %}" * 3,
            "endless loop": "{% for i in (1..100000000) %}{% endfor %}",
            "loops in a row": (loop + "{% endfor %}") * 2000,
            "a long loop body": loop + "{{ i }}" * 5000 + "{% endfor %}",
            "a long condition": loop + f"{{% if {condition} %}}x{{% endif %}}" + "{% endfor %}",
            "itself": "{% render 'self' %}",
            "templates in loops": loop + "{% render 'many' %}{% endfor %}",
            "a template for each": items + "{% render 'empty' for l as x %}",
            "a growing text": text + grow * 40 + "{{ s }}",
            "replacing": f"{{{{ {ten}" + f" | replace: 'x', {ten}" * 9 + " }}",
            "one large replacement": text + "{{ s | replace: 'x', s | size }}",
            "joining": items + "{{ l | join: s | size }}",
            "a growing number": "{% assign n = 9 %}" + "{% assign n = n | times: n %}" * 40,
            "a large range": "{{ (1..900000) | join: 'x' | size }}",
            "large output": loop + "x" * 3000 + "{% endfor %}",
            "a long template": "x" * 200_000,
            "deep nesting": "{% if true %}" * 3000 + "{% endif %}" * 3000,
            "searching a list": items + loop + "{% if l contains 'z' %}{% endif %}{% endfor %}",
            "comparing texts": text
            + "{% assign t = s | append: '' %}"
            + loop
            + "{% if s == t %}{% endif %}{% endfor %}",
            "assigning a list": items + loop + "{% assign m = l %}{% endfor %}",
            "showing a list": items + loop + "{% capture m %}{{ l }}{% endcapture %}{% endfor %}",
        }.items():
            with self.subTest(name):
                # Its own time, since other processes may slow it down.
                start = time.process_time()
                with self.assertRaises(LiquidError, msg=name):
                    self.render(source, a=1, b=2)
                self.assertLess(time.process_time() - start, 2)

    def test_assigning_a_list_costs_steps(self):
        # Liquid counts all items each time, in the tag `liquid` too.
        items = list(range(80_000))
        # As the years of the archive hold their posts.
        nested = [{"posts": items}]
        plain, inner = "{% assign m = l %}" * 10, "{% liquid\n" + "assign m = l\n" * 10 + "%}"
        for source, value in ((plain, items), (inner, items), (plain, nested)):
            with (
                self.subTest(source[:10], value=str(value)[:9]),
                self.assertRaisesMessage(LiquidError, "too many steps"),
            ):
                self.render(source, l=value)

        self.assertEqual(self.render("{% assign m = l %}" * 100 + "{{ m.size }}", l=[1, 2]), "2")

    def test_a_translation_cannot_grow_without_limit(self):
        texts = {"long": "{a}" * 100_000}
        (self.folder / "locales" / "en.json").write_text(json.dumps(texts))
        grow = "{% assign s = s | append: s %}"
        with self.assertRaises(LiquidError):
            self.render("{% assign s = 'xxxxxxxxxx' %}" + grow * 10 + "{{ 'long' | t: a: s }}")

    def test_no_filter_is_slow_for_its_price(self):
        # Each one runs until the budget of the page is used up.
        texts = ["<" * 80_000, "&" * 80_000, "a b " * 20_000, "\n" * 80_000, "9" * 4000]
        lists = [list(range(80_000)), [{"a": number} for number in range(80_000)]]
        arguments = {
            "join": ": ','", "split": ": 'a'", "replace": ": 'a', 'b'", "remove": ": 'a'",
            "append": ": value", "prepend": ": value", "map": ": 'a'", "where": ": 'a', 5",
            "at_least": ": 1", "at_most": ": 1", "divided_by": ": 7", "minus": ": 1",
            "modulo": ": 7", "plus": ": 1", "times": ": 7", "slice": ": 1, 70000",
            "default": ": 'a'",
        }  # fmt: skip
        self.write("page", "")
        for name in Theme(self.folder).environment.filters:
            argument = arguments.get(name, "")
            source = (
                "{% for i in (1..15000) %}{% assign x = value | "
                f"{name}{argument} %}}{{% endfor %}}"
            )
            for value in (*texts, *lists):
                with self.subTest(name, value=str(value)[:9]):
                    start = time.process_time()
                    with contextlib.suppress(LiquidError):
                        self.render(source, value=value)
                    self.assertLess(time.process_time() - start, 3)
