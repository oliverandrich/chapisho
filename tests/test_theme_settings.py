# SPDX-License-Identifier: AGPL-3.0-or-later
"""The settings that a theme declares: in the studio, on the blog and in a preview."""

import json
import re
from base64 import b64encode
from hashlib import sha256
from html import unescape
from tempfile import TemporaryDirectory
from unittest import mock
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.core import signing
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import override_settings
from django.urls import reverse
from model_bakery import baker

from chapisho import content, theme
from chapisho.images import clean_upload
from chapisho.models import Image
from tests.test_media import showing
from tests.test_site_themes import SETTINGS, SiteThemeCase
from tests.utils import image_file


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
            self.assertGreater(response.text.index(style), response.text.index("tailwind.css"))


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
        post = self.published(draft__title="Beach")
        code = {"type": "html", "html": "<p>a</p><script>a()</script>", "images": []}
        post.draft.content = showing(code)
        post.draft.save()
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
                self.assertContains(response, "/themes/default/tailwind")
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


class ImageTest(SettingsCase):
    """A setting for an image, such as a logo. Each one stores itself, apart from the form."""

    TEMPLATE = (
        "{% if settings.logo %}<img src='{{ settings.logo.src }}' alt='{{ settings.logo.alt }}'"
        " width='{{ settings.logo.width }}'>{% else %}no logo{% endif %}|{{ settings.tone }}"
    )

    def setUp(self):
        super().setUp()
        media = self.enterContext(TemporaryDirectory())
        self.enterContext(override_settings(MEDIA_ROOT=media))
        folder = self.broken(self.TEMPLATE)
        declared = [
            {"key": "logo", "type": "image"},
            {"key": "tone", "type": "choice", "choices": ["one", "two"], "default": "one"},
        ]
        (folder / "theme.json").write_text(json.dumps({"settings": declared}))
        texts = json.loads((folder / "locales/en.json").read_text())
        texts |= {"setting_logo": "Your logo", "setting_logo_hint": "It stands at the top."}
        (folder / "locales/en.json").write_text(json.dumps(texts))
        self.choose("broken")

    def upload(self, key: str = "logo", name: str = "broken", file: object = None, **options):
        url = reverse("change_theme_image", args=["ada", name, key])
        return self.client.post(url, {f"theme-{key}": file or image_file((600, 100), **options)})

    def remove(self):
        return self.client.post(reverse("remove_theme_image", args=["ada", "broken", "logo"]))

    def stored(self) -> dict:
        self.site.refresh_from_db()
        return self.site.theme_settings

    def test_a_theme_shows_the_image(self):
        self.assertContains(self.get(), "no logo|one")
        page = self.client.get(SETTINGS)
        self.assertContains(page, "Your logo")
        self.assertContains(page, "It stands at the top.")

        self.assertRedirects(self.upload(), SETTINGS)
        image = Image.objects.get()
        Image.objects.update(alt="Sea")
        self.site.pages_version = ""
        shown = f"<img src='{image.file.url}' alt='Sea' width='600'>|one"
        self.assertIn(shown, self.get().text)
        self.assertContains(self.client.get(SETTINGS), image.file.url)

        self.assertRedirects(self.remove(), SETTINGS)
        self.assertContains(self.get(), "no logo|one")
        # It stays among the media.
        self.assertTrue(Image.objects.exists())

    def test_no_other_change_waits_while_the_image_is_prepared(self):
        depth = len(connection.savepoint_ids)
        depths = []

        def clean(upload):
            depths.append(len(connection.savepoint_ids))
            return clean_upload(upload)

        with mock.patch("chapisho.images.clean_upload", side_effect=clean):
            self.upload()
        self.assertEqual(depths, [depth])
        self.assertTrue(self.stored()["broken"]["logo"])

    def test_the_form_keeps_the_image(self):
        self.upload()
        pk = Image.objects.get().pk
        self.assertNotContains(self.client.get(SETTINGS), "Back to the defaults")
        self.store("broken", tone="two")
        self.assertEqual(self.stored(), {"broken": {"logo": pk, "tone": "two"}})
        self.upload(red=90)
        newer = Image.objects.latest("pk").pk
        self.assertEqual(self.stored(), {"broken": {"logo": newer, "tone": "two"}})

        url = reverse("change_theme_settings", args=["ada", "broken"])
        self.client.post(url, {"reset": "1"})
        self.assertEqual(self.stored(), {"broken": {"logo": newer}})
        self.remove()
        self.assertEqual(self.stored(), {})

    def test_a_preview_of_unsaved_values_shows_it_too(self):
        self.upload()
        url = reverse("link_theme_preview", args=["ada", "broken"])
        answer = self.client.post(url, {"theme-tone": "two"}).text
        path = urlsplit(unescape(answer.split('href="')[1].split('"')[0])).path
        self.assertContains(self.get(path), Image.objects.get().file.url)
        self.assertContains(self.get(path), "|two")

    def test_nobody_deletes_an_image_in_use(self):
        self.upload()
        image = Image.objects.get()
        details = self.client.get(reverse("edit_image", args=["ada", image.pk]))
        self.assertContains(details, "Settings of the theme")
        delete = reverse("trash_images", args=["ada"])
        # Also while the blog shows another theme.
        self.choose("default")
        self.client.post(delete, {"selected": image.pk})
        self.assertTrue(Image.objects.exists())

        self.remove()
        self.client.post(delete, {"selected": image.pk})
        self.assertFalse(Image.objects.all().kept().exists())

    def test_only_an_image_of_the_blog_is_shown(self):
        foreign = baker.make(Image, site=self.other, file="images/x.jpg", width=4, height=3)
        for value in (foreign.pk, 0, True, "1", None, [1]):
            with self.subTest(value):
                self.site.refresh_from_db()
                self.site.theme_settings = {"broken": {"logo": value}}
                self.site.save()
                self.assertContains(self.get(), "no logo")
                self.assertEqual(self.client.get(SETTINGS).status_code, 200)

    def test_what_is_refused(self):
        self.assertEqual(self.upload("tone").status_code, 404)
        self.assertEqual(self.upload("nothing").status_code, 404)
        self.assertEqual(self.upload(name="nothing").status_code, 404)
        text = SimpleUploadedFile("a.png", b"text")
        self.assertContains(self.upload(file=text), "This is no image")
        self.assertEqual(self.stored(), {})
        self.membership.role = "editor"
        self.membership.save()
        self.assertEqual(self.upload().status_code, 403)
        self.assertEqual(self.remove().status_code, 403)

    def test_a_blog_with_a_password_keeps_it(self):
        folder = theme.THEMES / "broken/templates"
        for name in ("entry", "password"):
            (folder / f"{name}.liquid").write_text(self.TEMPLATE)
        self.upload()
        address = Image.objects.get().file.url
        post = self.published(draft__title="Fog")
        post.set_unlisted(is_unlisted=True)
        post.save()
        self.site.refresh_from_db()
        self.site.password = make_password("sea")
        self.site.save()

        # An unlisted post stays open, but nothing around it.
        for path in ("/", f"/{post.address}/"):
            self.assertContains(self.get(path), "no logo")
        self.client.post("/", {"password": "sea"}, headers={"host": "ada.example"})
        for path in ("/", f"/{post.address}/"):
            self.assertContains(self.get(path), address)

    def test_a_default_is_a_mistake(self):
        folder = theme.THEMES / "broken"
        declared = {"settings": [{"key": "logo", "type": "image", "default": "logo.png"}]}
        (folder / "theme.json").write_text(json.dumps(declared))
        with self.assertRaises(ValueError):
            theme.load("broken")
