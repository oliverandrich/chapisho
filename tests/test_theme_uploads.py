# SPDX-License-Identifier: AGPL-3.0-or-later
"""Themes that somebody uploads as a ZIP file, for one blog alone."""

import json
import os
import re
import shutil
import subprocess
import time
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from collections.abc import Mapping
from typing import Any
from unittest import mock
from zipfile import ZIP_DEFLATED, ZIP_LZMA, ZipFile

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, override_settings
from django.urls import reverse
from django_tailwind_cli.config import get_config
from model_bakery import baker

from chapisho import tasks, theme, theme_styles, theme_uploads
from chapisho.models import (
    Image,
    Installation,
    Mention,
    Page,
    Post,
    Series,
    Site,
    UploadedTheme,
    User,
)
from chapisho.passwords import make_password
from tests.entries import make_entry
from tests.test_media import single
from tests.test_site_themes import SETTINGS, SiteThemeCase


def files_of(folder: Path) -> dict[str, bytes]:
    return {
        str(path.relative_to(folder)): path.read_bytes()
        for path in folder.rglob("*")
        if path.is_file()
    }


def zipped(files: Mapping[str, bytes | str], method: int = ZIP_DEFLATED) -> SimpleUploadedFile:
    buffer = BytesIO()
    with ZipFile(buffer, "w", method) as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return SimpleUploadedFile("theme.zip", buffer.getvalue(), "application/zip")


class UploadCase(SiteThemeCase):
    def setUp(self):
        super().setUp()
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name) / "themes"
        self.enterContext(override_settings(THEMES_ROOT=self.root))

    def files(self, name: str = "sea", mark: str = "", **changes: Any) -> dict[str, bytes | str]:
        """The theme "plain" under another name, with `mark` in its timeline."""

        files: dict[str, bytes | str] = {**files_of(theme.THEMES / "plain")}
        files["theme.json"] = json.dumps({"name": name})
        files["templates/timeline.liquid"] = f"<b>{mark}</b>{{{{ 'theme_name' | t }}}}"
        return files | changes

    def upload(self, files: Mapping[str, bytes | str] | SimpleUploadedFile):
        file = files if isinstance(files, SimpleUploadedFile) else zipped(files)
        return self.client.post(reverse("upload_theme", args=["ada"]), {"theme_file": file})

    def act(self, action: str, name: str = "sea"):
        return self.client.post(reverse(action, args=["ada", name]))

    def assert_refused(self, files: dict[str, bytes | str] | SimpleUploadedFile, text: str):
        response = self.upload(files)
        self.assertContains(response, text)
        self.assertFalse(UploadedTheme.objects.exists())
        self.assertEqual(list(self.root.glob("*")) + list(self.root.glob(".*")), [])


class UploadTest(UploadCase):
    def test_a_theme_belongs_to_one_blog(self):
        self.assertRedirects(self.upload(self.files(mark="one")), SETTINGS)
        self.assertNotContains(self.get(), "<b>one</b>")
        self.assertContains(self.client.get(SETTINGS), reverse("choose_theme", args=["ada", "sea"]))

        self.choose("sea")
        self.assertContains(self.get(), "<b>one</b>")
        self.assertNotContains(self.get(host="bob.example"), "<b>one</b>")
        self.membership.site = self.other
        self.membership.save()
        self.assertNotContains(self.client.get("/studio/sites/bob/settings/look/"), "/sea/")
        url = reverse("choose_theme", args=["bob", "sea"])
        self.assertEqual(self.client.post(url).status_code, 404)

    def test_a_theme_without_texts_shows_its_name(self):
        files = self.files(name="salty-sea")
        self.upload({name: each for name, each in files.items() if not name.startswith("locales/")})

        response = self.client.get(SETTINGS)
        self.assertContains(response, 'aria-label="Use salty-sea"')
        self.assertNotContains(response, ">theme_name")
        self.assertNotContains(response, "theme_description")
        # Not once more as the name beside the title.
        self.assertContains(response, ">salty-sea<", count=1)

    def test_a_folder_around_the_files_does_not_matter(self):
        files = {f"sea-1.0/{name}": data for name, data in self.files(mark="one").items()}
        noise = {"__MACOSX/sea-1.0/._theme.json": "x", "sea-1.0/.DS_Store": "x"}
        self.upload(files | noise)
        self.choose("sea")
        self.assertContains(self.get(), "<b>one</b>")

    def test_a_new_version_waits_while_the_blog_uses_the_theme(self):
        self.upload(self.files(mark="one"))
        # Nobody sees this one, so it needs no confirmation.
        self.upload(self.files(mark="two"))
        self.choose("sea")
        self.assertContains(self.get(), "<b>two</b>")

        self.site.refresh_from_db()
        self.site.theme_settings = {"sea": {"accent": "#0f766e"}}
        self.site.save()
        self.upload(self.files(mark="three"))
        self.assertContains(self.get(), "<b>two</b>")
        response = self.client.get(reverse("preview_waiting_theme", args=["ada", "sea"]))
        path = "/" + response["Location"].split("/", 3)[3]
        self.assertContains(self.get(path), "<b>three</b>")

        self.assertRedirects(self.act("take_over_theme"), SETTINGS)
        self.assertContains(self.get(), "<b>three</b>")
        self.site.refresh_from_db()
        self.assertEqual(self.site.theme_settings, {"sea": {"accent": "#0f766e"}})
        self.assertEqual(self.act("take_over_theme").status_code, 404)

    def test_a_waiting_version_can_be_discarded(self):
        self.upload(self.files(mark="one"))
        self.choose("sea")
        for forget in (
            lambda: self.act("discard_theme"),
            # The present version once more.
            lambda: self.upload(self.files(mark="one")),
        ):
            self.upload(self.files(mark="two"))
            self.assertContains(self.client.get(SETTINGS), "/take-over/")
            forget()
            self.assertNotContains(self.client.get(SETTINGS), "/take-over/")
            self.assertContains(self.get(), "<b>one</b>")

    def test_a_theme_in_use_cannot_be_deleted(self):
        self.upload(self.files())
        self.choose("sea")
        self.assertNotContains(self.client.get(SETTINGS), "/delete/")
        self.assertEqual(self.act("delete_theme").status_code, 404)

        self.choose("default")
        self.assertRedirects(self.act("delete_theme"), SETTINGS)
        self.assertFalse(UploadedTheme.objects.exists())
        self.assertEqual(self.act("delete_theme", "plain").status_code, 404)

    def test_others_may_not(self):
        self.upload(self.files())
        self.membership.role = "editor"
        self.membership.save()
        self.assertEqual(self.upload(self.files()).status_code, 403)
        for action in ("take_over_theme", "discard_theme", "delete_theme"):
            self.assertEqual(self.act(action).status_code, 403)
        for name in ("sea", "default"):
            response = self.client.get(reverse("download_theme", args=["ada", name]))
            self.assertEqual(response.status_code, 403)

    def test_a_theme_can_load_no_script_of_the_studio(self):
        # A blog may share its host with the studio. With htmx, a theme could send requests there
        # in the name of a reader who is signed in.
        self.upload(self.files())
        self.choose("sea")
        with self.settings(SECURE_CSP=settings.CONTENT_SECURITY_POLICY):
            for path in ("/", "/nothing/"):
                policy = self.get(path)["Content-Security-Policy"]
                [scripts] = re.findall(r"script-src ([^;]*)", policy)
                self.assertNotIn("'self'", scripts)
                self.assertEqual(
                    {source.rpartition("/")[2] for source in scripts.split()},
                    {
                        "embeds.mjs",
                        "frames.mjs",
                        "copy_code.mjs",
                        "html_block.js",
                        "html_blocks.mjs",
                        "lightbox.mjs",
                    },
                )
                for source in scripts.split():
                    self.assertTrue(source.startswith("http://ada.example/static/js/"), source)


class ScriptTest(UploadCase):
    """JavaScript in a theme can act in the studio for whoever is signed in."""

    LINK = '<script type="module" src="{{ \'js/sea.mjs\' | asset_url }}"></script>'

    def setUp(self):
        super().setUp()
        Installation.objects.update_or_create(pk=1, defaults={"allows_theme_code": True})
        User.objects.filter(pk=self.admin.pk).update(is_superuser=True)

    def with_script(self, mark: str = "") -> dict[str, bytes | str]:
        files = self.files(mark=mark)
        files["templates/timeline.liquid"] = f"<b>{mark}</b>{self.LINK}"
        return files | {"assets/js/sea.mjs": "import './wave.js';", "assets/js/wave.js": ""}

    def scripts(self, path: str = "/") -> set[str]:
        """The sources that the policy of a page admits, without the scripts of Chapisho."""

        with self.settings(SECURE_CSP=settings.CONTENT_SECURITY_POLICY):
            policy = self.get(path)["Content-Security-Policy"]
        [sources] = re.findall(r"script-src ([^;]*)", policy)
        return {each for each in sources.split() if "/static/js/" not in each}

    def test_a_page_admits_the_scripts_of_its_theme_alone(self):
        self.assertRedirects(self.upload(self.with_script()), SETTINGS)
        self.choose("sea")

        version = UploadedTheme.objects.get().version
        self.assertContains(self.get(), f'src="/theme/{version}/js/sea.mjs"')
        for path in ("/", "/archive/", "/nothing/"):
            with self.subTest(path=path):
                self.assertEqual(self.scripts(path), {f"http://ada.example/theme/{version}/"})

        for name in ("sea.mjs", "wave.js"):
            response = self.get(f"/theme/{version}/js/{name}")
            self.assertEqual(response["Content-Type"], "text/javascript; charset=utf-8")

    def test_a_folder_with_the_name_of_a_script_is_none(self):
        User.objects.filter(pk=self.admin.pk).update(is_superuser=False)
        styles = {"tailwind.css": '@import "tailwindcss";'}
        self.assertRedirects(
            self.upload(self.files() | styles | {"assets/x.js/a.txt": ""}), SETTINGS
        )

        self.choose("sea")
        self.assertEqual(self.scripts(), set())
        self.assertNotContains(self.client.get(SETTINGS), "Contains JavaScript")

    def test_a_theme_that_fails_loads_none(self):
        self.upload(self.with_script())
        self.choose("sea")
        version = UploadedTheme.objects.get().version
        (self.root / version / "templates/timeline.liquid").write_text("{{ 1 | divided_by: 0 }}")

        self.assertEqual(self.scripts(), set())

    def test_nobody_else_and_not_without_the_switch(self):
        text = "Only superadmins may upload such a theme"
        User.objects.filter(pk=self.admin.pk).update(is_superuser=False)
        self.assert_refused(self.with_script(), text)

        User.objects.filter(pk=self.admin.pk).update(is_superuser=True)
        Installation.objects.update(allows_theme_code=False)
        self.assert_refused(self.with_script(), text)
        Installation.objects.all().delete()
        self.assert_refused(self.with_script(), text)

    def test_a_script_in_another_place(self):
        for name in ("sea.js", "templates/sea.js", "assets/sea.ts", "assets/sea.cjs"):
            with self.subTest(name):
                self.assert_refused(self.files() | {name: ""}, "belongs into the folder assets")

    def test_the_studio_names_themes_with_scripts(self):
        text = "Contains JavaScript"
        self.upload(self.files())
        self.choose("sea")
        self.assertNotContains(self.client.get(SETTINGS), text)

        # Once for the version that waits, before anybody takes it over.
        self.upload(self.with_script())
        self.assertContains(self.client.get(SETTINGS), text, count=1)
        self.act("take_over_theme")
        self.assertContains(self.client.get(SETTINGS), text, count=1)

        self.upload(self.with_script(mark="two"))
        self.assertContains(self.client.get(SETTINGS), text, count=2)


class RefusalTest(UploadCase):
    def test_what_is_no_theme(self):
        self.assert_refused(SimpleUploadedFile("theme.zip", b"no zip"), "no ZIP file")
        self.assert_refused(zipped(self.files(), ZIP_LZMA), "cannot be read")
        self.assert_refused({}, "theme.json")
        named = zipped(self.files() | {"assets/ä.css": "x"}).read()
        named = named.replace("ä".encode(), b"\xff\xff")
        self.assert_refused(SimpleUploadedFile("theme.zip", named), "cannot be read")
        damaged = zipped(self.files()).read()
        damaged = damaged[:60] + b"\0" * 40 + damaged[100:]
        self.assert_refused(SimpleUploadedFile("theme.zip", damaged), "cannot be read")

    def test_files_that_do_not_belong_into_a_theme(self):
        for name in (
            "assets/page.html",
            "templates/layout.html",
            "locales/deep/en.json",
            "other/file.css",
            "../escape.css",
            "assets/../../escape.css",
            "/assets/absolute.css",
            "assets/a\\b.css",
            "assets/a b.css",
            f"assets/{'a' * 300}.css",
        ):
            with self.subTest(name):
                self.assert_refused(self.files() | {name: "x"}, "theme.json")
        self.assertFalse((self.root.parent / "escape.css").exists())

    def test_javascript_is_named(self):
        for name in ("assets/theme.js", "assets/theme.MJS", "theme.ts"):
            with self.subTest(name):
                self.assert_refused(self.files() | {name: "x"}, "JavaScript")

    def test_a_file_that_is_also_a_folder(self):
        files = self.files() | {"assets/a.css": "x", "assets/a.css/b.css": "x"}
        self.assert_refused(files, "assets/a.css")

    def test_limits(self):
        with mock.patch.object(theme_uploads, "MAX_FILES", 5):
            self.assert_refused(self.files(), "5 files")
        # A small archive may hold a lot.
        with mock.patch.object(theme_uploads, "MAX_UNPACKED", 1024 * 1024):
            self.assert_refused(self.files() | {"assets/a.css": b" " * 1024 * 1024}, "1.0\u00a0MB")
        with mock.patch.object(theme_uploads, "MAX_ZIP", 1000):
            self.assert_refused(self.files(), "1000\u00a0bytes")

    def test_the_name(self):
        for declaration in ("{}", '{"name": 1}', '{"name": "My Theme"}', '{"name": "x/y"}', "[]"):
            with self.subTest(declaration):
                self.assert_refused(self.files() | {"theme.json": declaration}, "theme.json")
        self.assert_refused(self.files("default"), "belongs to a theme of Chapisho")

    def test_a_missing_asset_names_the_place_that_asks_for_it(self):
        layout = (theme.THEMES / "plain/templates/layout.liquid").read_text()
        files = self.files()
        files["templates/layout.liquid"] = f"{layout}\n{{{{ 'gone.css' | asset_url }}}}"
        line = len(files["templates/layout.liquid"].splitlines())
        text = f"templates/layout.liquid, line {line}: The file assets/gone.css is missing."
        self.assert_refused(files, text)

    def test_an_error_names_the_file_and_the_line(self):
        for name, source, place in (
            ("templates/timeline.liquid", "a\n{% nonsense %}", "templates/timeline.liquid, line 2"),
            (
                "templates/timeline.liquid",
                "\n\n{{ 'x' | foo }}",
                "templates/timeline.liquid, line 3",
            ),
            ("templates/entry.liquid", "{% render 'gone' %}", "templates/entry.liquid, line 1"),
            # No page of the test uses it.
            ("templates/spare.liquid", "\n{% if %}", "templates/spare.liquid, line 2"),
            ("templates/404.liquid", "{{ 'gone.css' | asset_url }}", "assets/gone.css"),
            ("locales/en.json", '{\n"a": }', "locales/en.json"),
            ("locales/en.json", "[]", "locales/en.json"),
            ("locales/en.json", '{"a": 1}', "locales/en.json"),
            # No page can be sent with half of a character pair.
            ("locales/en.json", '{"theme_name": "\\ud800"}', "locales/en.json"),
            ("locales/en.json", '{"a": {"one": "\\ud800"}}', "locales/en.json"),
            (
                "theme.json",
                '{"name": "sea", "settings": [{"key": "a", "type": "choice",'
                ' "choices": ["\\ud800"], "default": "\\ud800"}]}',
                "theme.json",
            ),
            ("templates/entry.liquid", b"\xff", "templates/entry.liquid"),
            ("theme.json", '{"name": "sea", "settings": 1}', "theme.json"),
            ("theme.json", '{"name": "sea", "posts_per_page": 99}', "theme.json: &quot;posts_per"),
        ):
            with self.subTest(name=name, source=source):
                self.assert_refused(self.files() | {name: source}, place)

    def test_every_kind_of_page_is_tested(self):
        files = self.files()
        for name in theme_uploads.PAGES:
            with self.subTest(name):
                missing = {key: files[key] for key in files if key != f"templates/{name}.liquid"}
                self.assert_refused(missing, f"templates/{name}.liquid")
                fault = {f"templates/{name}.liquid": "{{ 1 | divided_by: 0 }}"}
                self.assert_refused(files | fault, f"templates/{name}.liquid, line 1")

    def test_an_endless_page(self):
        endless = "{% for a in (1..9999999) %}x{% endfor %}"
        self.assert_refused(self.files() | {"templates/entry.liquid": endless}, "error-message")


class TailwindCase(UploadCase):
    START = '@import "tailwindcss";\n'

    def with_styles(self, css: str | bytes, **changes: Any) -> dict[str, bytes | str]:
        layout = (theme.THEMES / "plain/templates/layout.liquid").read_text()
        link = '<link rel="stylesheet" href="{{ \'tailwind.css\' | asset_url }}"></head>'
        files = self.files(mark="<i class='mt-[5px] prose'></i>")
        files["templates/layout.liquid"] = layout.replace("</head>", link)
        return files | {"tailwind.css": css} | changes

    def styles(self) -> str:
        [theme_] = UploadedTheme.objects.all()
        return (self.root / theme_.version / "assets/tailwind.css").read_text()


class TailwindTest(TailwindCase):
    """The CLI runs JavaScript and reads any file, unless check() refuses the rule."""

    def test_the_upload_compiles_the_classes_of_the_templates(self):
        css = self.START + ".own { @apply pt-[7px]; }"
        self.assertRedirects(self.upload(self.with_styles(css)), SETTINGS)
        self.choose("sea")
        [address] = re.findall(r'href="(/theme/[^"]+/tailwind\.css)"', self.get().text)
        self.assertEqual(self.get(address).text, self.styles())
        for part in ("margin-top:5px", ".own{padding-top:7px}"):
            self.assertIn(part, self.styles())
        self.assertNotIn("@import", self.styles())

    def test_the_plugins_of_the_cli(self):
        uses = {
            "typography": ("prose", "--tw-prose-body"),
            "forms": ("form-input", ".form-input"),
            "aspect-ratio": ("aspect-w-4 aspect-h-3", "--tw-aspect-w"),
        }
        for name, (classes, part) in uses.items():
            for end in (";", " { }") if name != "aspect-ratio" else (";",):
                with self.subTest(name=name, end=end):
                    css = f"{self.START}@plugin '@tailwindcss/{name}'{end}"
                    files = self.with_styles(css)
                    files["templates/spare.liquid"] = f'<i class="{classes}"></i>'
                    self.assertRedirects(self.upload(files), SETTINGS)
                    self.assertIn(part, self.styles())
                    UploadedTheme.objects.all().delete()

    def test_the_usual_rules_are_admitted(self):
        css = """
            @layer theme, base, components, utilities;
            @import "tailwindcss/theme.css" layer(theme) theme(static);
            @import 'tailwindcss/utilities' layer(utilities) source(none);
            @source "./templates";
            @tailwind utilities;
            @theme { --color-sea: #0f766e; }
            @custom-variant dark (&:where(.dark, .dark *));
            @utility wide { width: 90rem; }
            @media (min-width: 40rem) { a { @apply text-sea; } }
            @media screen and (min-aspect-ratio: 16/9) { a { color: red; } }
            /* Written by ada@example.org */
            @font-face { font-family: "Sea"; src: url("sea.woff2"); }
        """
        self.assertRedirects(self.upload(self.with_styles(css)), SETTINGS)

    def test_the_default_theme_is_a_start_for_ones_own(self):
        response = self.client.get(reverse("download_theme", args=["ada", "default"]))
        with ZipFile(BytesIO(response.content)) as archive:
            files = {
                name.removeprefix("default/"): archive.read(name) for name in archive.namelist()
            }
        self.assertIn("tailwind.css", files)
        self.assertNotIn("assets/tailwind.css", files)
        self.assertRedirects(self.upload(files), SETTINGS)
        built = (theme.THEMES / "default/assets/tailwind.css").read_text()
        self.assertEqual(self.styles(), built)

    def test_what_loads_code_or_files(self):
        for rule in (
            '@plugin "./evil.js";',
            '@plugin "@tailwindcss/typography/../../evil.js";',
            '@plugin "daisyui";',
            '@plu/* x */gin "./evil.js";',
            '@/**/plugin "./evil.js";',
            '@plugin/**/"./evil.js";',
            '@plugin\n"./evil.js";',
            '@plugin "@tailwindcss/forms" "./evil.js";',
            'a { content: "/*"; } @plugin "./evil.js"; b { content: "*/"; }',
            '@plu\\\ngin "./evil.js";',
            '@config "./evil.js";',
            '@source "/etc";',
            '@source not "/etc";',
            '@source "./templates/../../..";',
            '@source "./templates" "/etc";',
            '@source not "./templates";',
            '@source inline("{1..99999999}");',
            '@reference "/etc/passwd";',
            '@import "/etc/passwd";',
            '@import url("/etc/passwd");',
            '@import "tailwindcss" source("/etc");',
            '@import "tailwindcss" layer(a) source("/etc");',
            '@import "tailwindcss/../../secret.css";',
            '@import "https://example.org/a.css";',
            '@tailwind utilities source("/etc");',
            '@media source("/etc") { @tailwind utilities; }',
            "@media print source('/etc') { @tailwind utilities; }",
            '@media\nsource("/etc") { @tailwind utilities; }',
            '@media sou/**/rce("/etc") { @tailwind utilities; }',
            '@media /*{*/ source("/etc") { @tailwind utilities; }',
            '@media "{" source("/etc") { @tailwind utilities; }',
            '@layer a { @media source("/etc") { @tailwind utilities; } }',
        ):
            with self.subTest(rule), mock.patch.object(theme_styles, "run") as run:
                self.assert_refused(self.with_styles(self.START + rule), "tailwind.css, line")
                run.assert_not_called()

    def test_no_new_rule_of_the_cli_loads_anything(self):
        # Those that it names in its own code. After an update of the CLI, look at the new ones.
        known = {
            "apply", "charset", "config", "custom", "import", "keyframes", "layer", "media",
            "plugin", "reference", "slot", "source", "supports", "tailwind", "theme",
            "utility", "variant",
        }  # fmt: skip
        code = get_config().cli_path.read_bytes()
        found = {each.decode() for each in re.findall(rb"`@([a-z]{4,})[` -]", code)}
        self.assertIn("plugin", found)
        self.assertEqual(found - known, set())

    def test_the_ends_of_lines_hide_nothing(self):
        for end in ("\r", "\r\n", "\n"):
            with self.subTest(end), TemporaryDirectory() as folder:
                found = Path(folder) / "found"
                script = f"require('fs').writeFileSync('{found}', ''); module.exports = () => {{}}"
                (Path(folder) / "evil.js").write_text(script)
                css = f'{self.START}@plu{end}gin "{folder}/evil.js";'
                self.assertRedirects(self.upload(self.with_styles(css)), SETTINGS)
                self.assertFalse(found.exists())

    def test_the_cli_knows_nothing_about_the_server(self):
        real = subprocess.run
        with mock.patch.object(subprocess, "run", side_effect=real) as run:
            self.upload(self.with_styles(self.START))
        options = run.call_args.kwargs
        self.assertEqual(set(options["env"]), {"HOME", "TMPDIR", "NO_COLOR"})
        self.assertFalse(options["cwd"].exists())
        self.assertFalse(options["cwd"].is_relative_to(settings.BASE_DIR))

    def test_errors(self):
        for css, text in (
            ("a { color: red;", "tailwind.css, line 1: Missing closing }"),
            (f"{self.START}a {{ @apply nonsense; }}", "tailwind.css: Cannot apply unknown"),
            (b"\xff", "tailwind.css: "),
            ("a" * 200_001, "200000"),
        ):
            with self.subTest(css[:30]):
                self.assert_refused(self.with_styles(css), text)
        with mock.patch.object(theme_styles, "SECONDS", 0.001):
            self.assert_refused(self.with_styles(self.START), "takes too long")
        with mock.patch.object(theme_styles, "MAX_RESULT", 10):
            self.assert_refused(self.with_styles(self.START), "too large")
        with self.settings(TAILWIND_CLI_VERSION="4.0.1"):
            self.assert_refused(self.with_styles(self.START), "CLI is missing")

    def test_the_classes_in_a_script_get_their_rules(self):
        Installation.objects.update_or_create(pk=1, defaults={"allows_theme_code": True})
        User.objects.filter(pk=self.admin.pk).update(is_superuser=True)
        files = self.with_styles(self.START)
        files["assets/js/sea.js"] = 'document.body.classList.add("pt-[17px]")'

        self.assertRedirects(self.upload(files), SETTINGS)
        self.assertIn("padding-top:17px", self.styles())

    def test_the_download_holds_the_source_alone(self):
        self.upload(self.with_styles(self.START))
        response = self.client.get(reverse("download_theme", args=["ada", "sea"]))
        with ZipFile(BytesIO(response.content)) as archive:
            names = archive.namelist()
        self.assertIn("sea/tailwind.css", names)
        self.assertNotIn("sea/assets/tailwind.css", names)


class PluginTest(TailwindCase):
    """A plugin of the theme's own is code that runs on the server."""

    CODE = "module.exports = ({ addUtilities }) => addUtilities({ '.wave': { color: 'teal' } })"
    RULE = '@plugin "./plugins/wave.js";'

    def setUp(self):
        super().setUp()
        self.allow()
        User.objects.filter(pk=self.admin.pk).update(is_superuser=True)

    def allow(self, *, allows: bool = True) -> None:
        Installation.objects.update_or_create(pk=1, defaults={"allows_theme_code": allows})

    def with_plugin(self, code: str = CODE, rule: str = RULE, name: str = "wave.js"):
        files = self.with_styles(self.START + rule)
        files["templates/spare.liquid"] = '<i class="wave"></i>'
        return files | {f"plugins/{name}": code}

    def test_a_superadmin_uploads_one(self):
        for name in ("wave.js", "wave.cjs"):
            with self.subTest(name):
                files = self.with_plugin(rule=f"@plugin './plugins/{name}' {{ a: b; }}", name=name)
                files[f"plugins/{name}"] = (
                    "const plugin = require('tailwindcss/plugin');"
                    f"{self.CODE.replace('= (', '= plugin.withOptions(() => (')})"
                )
                self.assertRedirects(self.upload(files), SETTINGS)
                self.assertIn(".wave{color:teal}", self.styles())
                UploadedTheme.objects.all().delete()

    def test_nobody_else_and_not_without_the_switch(self):
        text = "Only superadmins may upload such a theme"
        with mock.patch.object(theme_styles, "run") as run:
            User.objects.filter(pk=self.admin.pk).update(is_superuser=False)
            self.assert_refused(self.with_plugin(), text)

            User.objects.filter(pk=self.admin.pk).update(is_superuser=True)
            self.allow(allows=False)
            self.assert_refused(self.with_plugin(), text)
            Installation.objects.all().delete()
            self.assert_refused(self.with_plugin(), text)
            run.assert_not_called()

    def test_only_files_of_the_folder(self):
        for rule in (
            '@plugin "./plugins/other.js";',
            '@plugin "./plugins/../plugins/wave.js";',
            '@plugin "plugins/wave.js";',
            '@plugin "/etc/wave.js";',
            '@plugin "daisyui";',
            '@config "./plugins/wave.js";',
        ):
            with self.subTest(rule), mock.patch.object(theme_styles, "run") as run:
                self.assert_refused(self.with_plugin(rule=rule), "tailwind.css, line")
                run.assert_not_called()
        for name in ("wave.ts", "deep/wave.js", "wave.json"):
            with self.subTest(name):
                self.assert_refused(self.with_plugin(name=name), name)

    def test_errors(self):
        for code, text in (
            ("module.exports = () => { throw new Error('Boom') }", "tailwind.css: Boom"),
            ("module.exports = (", "A plugin cannot be loaded"),
            ("import x from 'lodash'; export default x", "A plugin cannot be loaded"),
        ):
            with self.subTest(code):
                self.assert_refused(self.with_plugin(code), text)

    def test_nobody_reads_the_plugin_from_the_blog(self):
        self.upload(self.with_plugin())
        self.choose("sea")
        [theme_] = UploadedTheme.objects.all()
        for path in ("plugins/wave.js", "../plugins/wave.js"):
            self.assertEqual(self.get(f"/theme/{theme_.version}/{path}").status_code, 404)
        response = self.client.get(reverse("download_theme", args=["ada", "sea"]))
        with ZipFile(BytesIO(response.content)) as archive:
            self.assertEqual(archive.read("sea/plugins/wave.js").decode(), self.CODE)

    def test_a_theme_stays_after_the_switch_is_off(self):
        self.upload(self.with_plugin())
        self.choose("sea")
        self.allow(allows=False)
        self.assertContains(self.get(), "tailwind.css")


class ImageSettingTest(UploadCase):
    def test_a_version_without_the_setting_forgets_the_image(self):
        def declaring(*keys: str) -> dict[str, bytes | str]:
            found: list[dict[str, Any]] = [{"key": key, "type": "image"} for key in keys]
            found.append({"key": "wide", "type": "switch", "default": False})
            return self.files() | {"theme.json": json.dumps({"name": "sea", "settings": found})}

        for in_use in (True, False):
            with self.subTest(in_use=in_use):
                self.upload(declaring("logo", "header"))
                self.choose("sea" if in_use else "default")
                values = {"logo": 1, "header": 2, "wide": True}
                Site.objects.filter(pk=self.site.pk).update(theme_settings={"sea": values})

                self.upload(declaring("header"))
                if in_use:
                    self.site.refresh_from_db()
                    self.assertEqual(self.site.theme_settings, {"sea": values})
                    self.act("take_over_theme")
                self.site.refresh_from_db()
                self.assertEqual(self.site.theme_settings, {"sea": {"header": 2, "wide": True}})

    def test_the_upload_tries_a_setting_with_and_without_an_image(self):
        declared = {"name": "sea", "settings": [{"key": "logo", "type": "image"}]}
        for condition in ("if", "unless"):
            with self.subTest(condition):
                start = f"{{% {condition} settings.logo %}}"
                source = f"{start}{{{{ 1 | divided_by: 0 }}}}{{% end{condition} %}}"
                files = self.files() | {"theme.json": json.dumps(declared)}
                files["templates/timeline.liquid"] = source
                self.assert_refused(files, "templates/timeline.liquid, line 1")


class SampleTest(UploadCase):
    """The pages for the test of a theme hold what real pages hold."""

    def shape(self, value: Any) -> Any:
        if isinstance(value, dict):
            return {key: self.shape(each) for key, each in value.items()}
        if isinstance(value, list):
            return [self.shape(value[0])] if value else []
        return None

    def assert_covers(self, sample: Any, real: Any, place: str) -> None:
        if isinstance(real, dict) and sample is not None:
            self.assertEqual(sorted(sample), sorted(real), place)
            for key in real:
                self.assert_covers(sample[key], real[key], f"{place}.{key}")
        elif isinstance(real, list) and real:
            self.assertTrue(sample, place)
            self.assert_covers(sample[0], real[0], place)

    def test_the_samples_have_the_shape_of_real_pages(self):
        series = Series.objects.create(site=self.site, name="Coast", slug="coast")
        post = self.published(reference="https://sea.example/", reference_kind="reply")
        post.set_tags(["Sea"])
        post.author = baker.make(User, name="Ada", slug="ada")
        type(self.site).objects.update(shows_authors=True)
        post.set_series(series)
        post.save()
        Mention.objects.create(
            site=self.site, post=post, source="https://a.example/", target="https://ada.example/",
            kind=Mention.Kind.REPLY, status=Mention.Status.SHOWN,
        )  # fmt: skip
        self.published(Page, draft__title="About", slug="about")
        image = Image.objects.create(site=self.site, file="images/x.jpg", width=4, height=3)
        make_entry(Post, site=self.site, kind="photo", draft__content=single(image)).publish()

        seen: dict[str, Any] = {}
        real = theme.Theme.render

        def render(found, template, data):
            seen.setdefault(template, []).append(data)
            return real(found, template, data)

        with mock.patch.object(theme.Theme, "render", render):
            paths = (
                "/",
                f"/{post.address}/",
                "/about/",
                "/archive/",
                "/photos/",
                "/search/?q=text",
                "/series/coast/",
                "/tag/sea/",
                "/author/ada/",
            )
            for path in (*paths, "/nothing/"):
                self.get(path)
            type(self.site).objects.update(password=make_password("secret"))
            self.get()

        self.assertEqual(sorted(seen), sorted({*theme_uploads.PAGES, "search"} - {"layout"}))
        samples: dict[str, list] = {}
        for template, data in theme_uploads.sample_pages(self.site):
            samples.setdefault(template, []).append(data)
        for template, pages in seen.items():
            for page in pages:
                known = [
                    each for each in samples[template] if set(page) - {"settings"} <= set(each)
                ]
                self.assertTrue(known, f"{template}: {sorted(page)}")
                shown = {key: page[key] for key in page if key != "settings"}
                sample = {key: known[0][key] for key in shown}
                self.assert_covers(sample, shown, template)


class AssetTest(UploadCase):
    def setUp(self):
        super().setUp()
        self.upload(self.files() | {"assets/art/logo.svg": "<svg/>", "assets/a@2x.png": "x"})
        self.choose("sea")
        self.version = UploadedTheme.objects.get().version

    def asset(self, file: str, version: str = "", host: str = "ada.example"):
        return self.get(f"/theme/{version or self.version}/{file}", host=host)

    def test_a_page_names_its_assets(self):
        [address] = set(re.findall(r'href="(/theme/[^"]+\.css)"', self.get().text))
        response = self.get(address)
        self.assertEqual(response.content, (theme.THEMES / "plain/assets/theme.css").read_bytes())
        self.assertEqual(response["Content-Type"], "text/css; charset=utf-8")
        self.assertIn("immutable", response["Cache-Control"])
        # The frames of blocks for HTML have no origin.
        self.assertEqual(response["Access-Control-Allow-Origin"], "*")

    def test_the_studio_shows_them_too(self):
        # For the preview of blocks in the editor.
        self.assertEqual(self.client.get(f"/theme/{self.version}/theme.css").status_code, 200)

    def test_an_image_cannot_run_a_script(self):
        response = self.asset("art/logo.svg")
        self.assertEqual(response["Content-Type"], "image/svg+xml")
        self.assertIn("sandbox", response["Content-Security-Policy"])
        self.assertIn("default-src 'none'", response["Content-Security-Policy"])
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")

    def test_nothing_else_is_public(self):
        for file in (
            "../theme.json",
            "../templates/layout.liquid",
            "%2e%2e/theme.json",
            "nothing.css",
        ):
            self.assertEqual(self.asset(file).status_code, 404, file)
        for version in ("..", "x", "0" * 32):
            self.assertEqual(self.asset("theme.css", version).status_code, 404, version)

    def test_a_template_learns_nothing_about_other_files(self):
        found = theme.Theme(self.root / self.version, "/theme/x/")
        messages = set()
        for file in ("../theme.json", "../nothing.json", "/etc/passwd", "/etc/nothing"):
            with self.subTest(file), self.assertRaises(LookupError) as caught:
                found.asset_url(mock.Mock(), file)
            messages.add(str(caught.exception).replace(file, ""))
        self.assertEqual(messages, {"The file assets/ is missing."})
        self.assertEqual(found.asset_url(mock.Mock(), "theme.css"), "/theme/x/theme.css")

    def test_a_blog_with_a_password_shows_its_form_in_the_theme(self):
        type(self.site).objects.update(password=make_password("secret"))
        self.assertEqual(self.asset("theme.css").status_code, 200)


class ShippedThemesTest(SimpleTestCase):
    """Each theme holds all of its files, so that a download is complete. Most of them are alike."""

    OWN = {
        "microblog": {"entry", "layout", "timeline"},
        "photos": {"entry", "layout", "mentions", "photos", "profile", "tile", "timeline"},
    }

    def test_a_change_of_a_shared_template_reaches_every_theme(self):
        default = self.templates("default")
        for name, own in self.OWN.items():
            with self.subTest(name):
                found = self.templates(name)
                self.assertEqual({each for each in found if found[each] != default.get(each)}, own)
                self.assertEqual(set(default) - set(found), set())

    def test_a_change_of_a_block_reaches_every_theme(self):
        def styles(name: str) -> str:
            return (theme.THEMES / name / "tailwind.css").read_text("utf-8")

        _, marker, blocks = styles("default").partition("/* The blocks of the editor. */")
        self.assertTrue(marker)
        for name in self.OWN:
            with self.subTest(name):
                # A theme may have rules of its own after them.
                self.assertTrue(blocks.strip() in styles(name))

    def templates(self, name: str) -> dict[str, str]:
        folder = theme.THEMES / name / "templates"
        return {path.stem: path.read_text("utf-8") for path in folder.glob("*.liquid")}


class DownloadTest(UploadCase):
    def test_a_theme_of_chapisho_brings_its_license(self):
        for name in theme.names():
            with self.subTest(name):
                files = self.download(name)
                self.assertIn(b"MIT License", files[f"{name}/LICENSE"])
                for path, data in files.items():
                    self.assertNotIn(b"AGPL", data, path)

    def download(self, name: str) -> dict[str, bytes]:
        response = self.client.get(reverse("download_theme", args=["ada", name]))
        self.assertEqual(response["Content-Disposition"], f'attachment; filename="{name}.zip"')
        content = b"".join(response) if response.streaming else response.content
        with ZipFile(BytesIO(content)) as archive:
            return {each: archive.read(each) for each in archive.namelist()}

    def test_a_theme_of_chapisho_is_a_start_for_ones_own(self):
        for name in theme.names():
            with self.subTest(name):
                files = self.download(name)
                self.assertRedirects(self.upload(files), SETTINGS)
                self.choose(f"{name}-copy")
                self.assertContains(self.get(), "/theme/")
                self.site.refresh_from_db()
                self.assertEqual(self.site.theme_error, "")

        declared = json.loads(self.download("default")["default/theme.json"])
        self.assertEqual(declared["settings"][0]["key"], "accent")

    def test_an_uploaded_theme_comes_back_as_it_was(self):
        files = self.files()
        self.upload(files)
        found = self.download("sea")
        self.assertEqual(sorted(found), sorted(f"sea/{name}" for name in files))
        self.assertEqual(found["sea/theme.json"].decode(), files["theme.json"])
        response = self.client.get(reverse("download_theme", args=["ada", "nothing"]))
        self.assertEqual(response.status_code, 404)


class PruneTest(UploadCase):
    def test_versions_that_nobody_uses_go_after_some_days(self):
        self.upload(self.files(mark="one"))
        self.choose("sea")
        old = UploadedTheme.objects.get().version
        self.upload(self.files(mark="two"))
        waiting = UploadedTheme.objects.get().waiting

        def age():
            for folder in self.root.iterdir():
                os.utime(folder, (0, time.time() - 10 * 24 * 3600))

        age()
        (self.root / ".new-x").mkdir()
        os.utime(self.root / ".new-x", (0, 0))
        tasks.prune_themes.call()
        self.assertEqual({each.name for each in self.root.iterdir()}, {old, waiting})

        # Browsers and finished pages still name the former version for a while.
        self.act("take_over_theme")
        tasks.prune_themes.call()
        self.assertTrue((self.root / old).exists())
        age()
        tasks.prune_themes.call()
        self.assertEqual([each.name for each in self.root.iterdir()], [waiting])

    def test_a_theme_without_its_files_does_not_take_the_blog_down(self):
        self.upload(self.files())
        self.choose("sea")
        shutil.rmtree(self.root)
        with self.assertLogs("chapisho", "ERROR"):
            self.assertContains(self.get(), "/themes/default/tailwind")
            self.assertEqual(self.client.get(SETTINGS).status_code, 200)
        # The same file again repairs it.
        self.upload(self.files())
        self.choose("sea")
        self.assertContains(self.get(), 'href="/theme/')
