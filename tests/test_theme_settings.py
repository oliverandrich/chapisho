# SPDX-License-Identifier: AGPL-3.0-or-later
"""The settings that a theme declares: in the studio, on the blog and in a preview."""

import json
import re
from base64 import b64encode
from hashlib import sha256
from html import unescape
from urllib.parse import urlsplit

from django.conf import settings
from django.core import signing
from django.urls import reverse

from chapisho import content, theme
from tests.test_media import showing
from tests.test_site_themes import SETTINGS, SiteThemeCase


class SettingsCase(SiteThemeCase):
    def store(self, name: str = "default", **values: str):
        url = reverse("change_theme_settings", args=["ada", name])
        return self.client.post(url, {f"theme-{key}": value for key, value in values.items()})

    def assert_color(self, color: str, *, path: str = "/", host: str = "ada.example") -> None:
        """Whether the page has the variables of this color, or none for an empty one."""

        with self.settings(SECURE_CSP=settings.CONTENT_SECURITY_POLICY):
            response = self.get(path, host=host)
        found = re.findall(r'<style id="theme-settings">(.*?)</style>', response.text)
        colors = re.findall(r"--setting-accent: (#\w+);", "".join(found))
        self.assertEqual(colors, [color] if color else [])
        for style in found:
            digest = b64encode(sha256(style.encode()).digest()).decode()
            self.assertIn(f"'sha256-{digest}'", response["Content-Security-Policy"])
            self.assertGreater(response.text.index(style), response.text.index("theme.css"))


class ThemeSettingsTest(SettingsCase):
    def test_a_blog_gets_a_color_and_goes_back(self):
        self.assert_color("")
        self.assertRedirects(self.store(accent="#0f766e"), SETTINGS)
        self.assert_color("#0f766e")
        self.assert_color("", host="bob.example")

        url = reverse("change_theme_settings", args=["ada", "default"])
        self.client.post(url, {"theme-accent": "#0f766e", "reset": "1"})
        self.site.refresh_from_db()
        self.assertEqual(self.site.theme_settings, {})
        self.assert_color("")

        # The theme has tones of its own for its default.
        self.store(accent="#be185d")
        self.assert_color("")
        self.assertNotContains(self.client.get(SETTINGS), "Back to the defaults")

    def test_every_page_and_every_frame_has_the_color(self):
        post = self.published(title="Beach")
        code = {"type": "html", "html": "<p>a</p><script>a()</script>", "images": []}
        post.content = showing(code)
        post.publish(post.published_at)
        self.store(accent="#0f766e")
        for path in ("/archive/", "/nothing/", f"/{post.address}/"):
            with self.subTest(path):
                self.assertIn("--setting-accent: #0f766e", self.get(path).text)

        [frame] = content.CODE_FRAME.finditer(self.get(f"/{post.address}/").text)
        self.assertIn("--setting-accent: #0f766e", unescape(frame["document"]))
        preview = self.client.get(reverse("code_frame", args=["ada"]))
        self.assertIn("--setting-accent: #0f766e", preview.text)

    def test_each_theme_keeps_its_values(self):
        self.store(accent="#0f766e")
        self.choose("plain")
        self.assertNotContains(self.client.get(SETTINGS), "theme-accent")
        self.assert_color("")
        self.choose("default")
        self.assert_color("#0f766e")

    def test_nothing_else_is_stored(self):
        for color in ("red", "#fff", "#0f766e; } body { display: none", "a #0f766e", ""):
            with self.subTest(color):
                self.assertEqual(self.store(accent=color).status_code, 200)
        self.assertEqual(self.store("nothing", accent="#0f766e").status_code, 404)
        self.store(accent="#0f766e", other="1")
        self.site.refresh_from_db()
        self.assertEqual(self.site.theme_settings, {"default": {"accent": "#0f766e"}})

    def test_others_may_not(self):
        self.membership.role = "editor"
        self.membership.save()
        self.assertEqual(self.store(accent="#0f766e").status_code, 403)

    def test_the_page_names_the_settings_in_the_language_of_the_studio(self):
        response = self.client.get(SETTINGS, headers={"accept-language": "de"})
        self.assertContains(response, "Einstellungen des aktiven Themes")
        self.assertContains(response, "Akzentfarbe")

    def test_a_preview_shows_values_that_nobody_saved(self):
        url = reverse("link_theme_preview", args=["ada", "default"])
        answer = self.client.post(url, {"theme-accent": "#0f766e"}).text
        address = unescape(answer.split('href="')[1].split('"')[0])
        self.assert_color("#0f766e", path=urlsplit(address).path)
        self.assert_color("")

        # The preview from the list shows what is stored.
        self.store(accent="#0f766e")
        self.choose("plain")
        self.assert_color("#0f766e", path=self.preview("default"))

    def test_a_blog_without_a_domain_has_an_answer_without_a_link(self):
        self.site.domains.all().delete()
        url = reverse("link_theme_preview", args=["ada", "default"])
        response = self.client.post(url, {"theme-accent": "#0f766e"})
        # select.js loads the page anew if the element is missing.
        self.assertContains(response, "<span></span>", html=True)


class DeclarationTest(SettingsCase):
    def declare(self, declaration: object) -> None:
        folder = self.broken("{{ settings.a }}|{{ settings.b }}|{{ settings.unknown }}|")
        (folder / "theme.json").write_text(json.dumps(declaration))
        self.choose("broken")

    def test_a_template_gets_values_that_fit(self):
        self.declare(
            {
                "settings": [
                    {"key": "a", "type": "choice", "choices": ["one", "two"], "default": "one"},
                    {"key": "b", "type": "switch", "default": True},
                ]
            }
        )
        for stored, expected in (
            ({}, "one|true||"),
            ({"a": "two", "b": False}, "two|false||"),
            # Such as from an earlier version of the theme.
            ({"a": "three", "b": "no", "unknown": 1}, "one|true||"),
            ([1], "one|true||"),
        ):
            with self.subTest(stored):
                self.site.refresh_from_db()
                self.site.theme_settings = {"broken": stored}
                self.site.save()
                self.assertContains(self.get(), expected)

        # A box without a mark is missing in the form.
        url = reverse("change_theme_settings", args=["ada", "broken"])
        self.client.post(url, {"theme-a": "two"})
        self.assertContains(self.get(), "two|false||")

    def test_a_faulty_declaration_is_a_failure_of_the_theme(self):
        choice = {"key": "a", "type": "choice", "choices": ["one"], "default": "one"}
        color = {"key": "a", "type": "color", "default": "#0f766e"}
        for declaration in (
            [],
            {"settings": {}},
            {"settings": ["a"]},
            {"settings": [choice | {"type": "nonsense"}]},
            {"settings": [choice | {"key": "a b"}]},
            {"settings": [choice | {"default": "two"}]},
            {"settings": [choice | {"choices": "one"}]},
            {"settings": [choice, choice]},
            {"settings": [{"key": "b", "type": "switch", "default": 1}]},
            {"settings": [{"key": "b", "type": "color", "default": "red"}]},
            # Both would write the same variable of the CSS.
            {"settings": [color, color | {"key": "a-dark"}]},
        ):
            with self.subTest(declaration):
                self.declare(declaration)
                with self.assertLogs("chapisho", "ERROR"):
                    response = self.get()
                self.assertContains(response, "/themes/default/theme")
                with self.assertLogs("chapisho", "ERROR"):
                    self.assertEqual(self.client.get(SETTINGS).status_code, 200)

    def test_a_setting_may_have_the_name_of_a_button(self):
        self.declare({"settings": [{"key": "reset", "type": "switch", "default": False}]})
        self.store("broken", reset="on")
        self.site.refresh_from_db()
        self.assertEqual(self.site.theme_settings, {"broken": {"reset": True}})

    def test_a_failure_in_a_preview_says_nothing_about_the_blog(self):
        self.declare({"settings": [{"key": "a", "type": "switch", "default": False}]})
        folder = theme.THEMES / "broken"
        (folder / "templates/timeline.liquid").write_text(
            "{% if settings.a %}{{ 1 | divided_by: 0 }}{% endif %}"
        )
        url = reverse("link_theme_preview", args=["ada", "broken"])
        answer = self.client.post(url, {"theme-a": "on"}).text
        address = unescape(answer.split('href="')[1].split('"')[0])
        with self.assertLogs("chapisho.blog", "ERROR"):
            response = self.get(urlsplit(address).path)
        self.assertContains(response, "This theme does not work")
        self.site.refresh_from_db()
        self.assertEqual(self.site.theme_error, "")

    def test_a_link_from_before_the_settings_leads_nowhere(self):
        token = signing.dumps([self.site.pk, "plain", self.admin.pk], salt="chapisho.preview.theme")
        path = reverse("theme_preview", args=[token], urlconf="chapisho.blog_urls")
        self.assertEqual(self.get(path).status_code, 404)

    def test_every_setting_has_its_names_in_each_language(self):
        for name in theme.names():
            found = theme.load(name)
            keys = [key for setting in found.settings for key in setting.text_keys]
            for language, texts in found.texts.items():
                with self.subTest(theme=name, language=language):
                    self.assertEqual([key for key in keys if key not in texts], [])
