# SPDX-License-Identifier: AGPL-3.0-or-later
"""Themes that somebody uploads as a ZIP file, for one blog alone."""

import json
import os
import re
import shutil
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
from django.test import override_settings
from django.urls import reverse

from chapisho import tasks, theme, theme_uploads
from chapisho.models import Mention, Page, Series, UploadedTheme
from chapisho.passwords import make_password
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
                    {"embeds.mjs", "frames.mjs", "html_block.js", "html_blocks.mjs"},
                )
                for source in scripts.split():
                    self.assertTrue(source.startswith("http://ada.example/static/js/"), source)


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
        post.set_series(series)
        post.save()
        Mention.objects.create(
            site=self.site, post=post, source="https://a.example/", target="https://ada.example/",
            kind=Mention.Kind.REPLY, status=Mention.Status.SHOWN,
        )  # fmt: skip
        self.published(Page, title="About", slug="about")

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
                "/series/coast/",
                "/tag/sea/",
            )
            for path in (*paths, "/nothing/"):
                self.get(path)
            type(self.site).objects.update(password=make_password("secret"))
            self.get()

        self.assertEqual(
            sorted(seen), sorted(name for name in theme_uploads.PAGES if name != "layout")
        )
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

    def test_a_blog_with_a_password_shows_its_form_in_the_theme(self):
        type(self.site).objects.update(password=make_password("secret"))
        self.assertEqual(self.asset("theme.css").status_code, 200)


class DownloadTest(UploadCase):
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
            self.assertContains(self.get(), "/themes/default/theme")
            self.assertEqual(self.client.get(SETTINGS).status_code, 200)
        # The same file again repairs it.
        self.upload(self.files())
        self.choose("sea")
        self.assertContains(self.get(), 'href="/theme/')
