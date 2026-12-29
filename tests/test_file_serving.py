# SPDX-License-Identifier: AGPL-3.0-or-later
import importlib
import json
import re
import tempfile
from pathlib import Path

from asgiref.testing import ApplicationCommunicator
from django.core.management import call_command
from django.core.signals import request_started
from django.test import SimpleTestCase, override_settings

from chapisho import asgi
from tests.utils import evaluate_settings


def load_application():
    """The application of asgi.py under the current settings."""

    # reload: another test may have imported the module under other settings.
    return importlib.reload(asgi).application


async def request(application, path: str, headers=(), extensions=None, client=None) -> dict:
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": [(name.encode(), value.encode()) for name, value in headers],
        "extensions": extensions or {},
        "client": client,
    }

    communicator = ApplicationCommunicator(application, scope)
    await communicator.send_input({"type": "http.request", "body": b""})
    start = await communicator.receive_output()
    body = await communicator.receive_output()
    await communicator.wait()

    return {
        "status": start["status"],
        "headers": {name.decode(): value.decode() for name, value in start["headers"]},
        "body": body,
    }


class StaticFilesTest(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.static_root = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))

        # The project's storage. The test runner replaces it with one that needs no manifest.
        storages = evaluate_settings()["STORAGES"]
        cls.enterClassContext(
            override_settings(DEBUG=False, STATIC_ROOT=cls.static_root, STORAGES=storages)
        )

        call_command("collectstatic", interactive=False, verbosity=0)
        manifest = json.loads((cls.static_root / "staticfiles.json").read_text())
        cls.htmx = "/static/" + manifest["paths"]["vendor/htmx/htmx.min.js"]
        cls.editor = cls.static_root / manifest["paths"]["js/editor/page.mjs"]
        cls.application = load_application()

    def test_the_editor_is_one_file(self):
        script = self.editor.read_text()
        self.assertNotRegex(script, r"""(\bfrom|\bimport)\s*["'][./]""")
        self.assertIn("Meta Platforms", script[:300])

    async def test_hashed_file_is_immutable(self):
        response = await request(self.application, self.htmx)
        self.assertEqual(response["status"], 200)
        self.assertIn("immutable", response["headers"]["cache-control"])

    async def test_browser_gets_brotli(self):
        response = await request(
            self.application, self.htmx, headers=[("accept-encoding", "gzip, deflate, br, zstd")]
        )
        self.assertEqual(response["headers"]["content-encoding"], "br")
        self.assertEqual(response["headers"]["vary"], "Accept-Encoding")

    async def test_server_sends_the_file_when_it_offers_pathsend(self):
        # granian offers pathsend, so no worker thread reads the file.
        response = await request(
            self.application, self.htmx, extensions={"http.response.pathsend": {}}
        )
        self.assertEqual(response["body"]["type"], "http.response.pathsend")

    def test_collectstatic_keeps_only_hashed_files_and_their_compressed_copies(self):
        names = sorted(path.name for path in (self.static_root / "vendor/htmx").glob("htmx.min*"))
        self.assertEqual(len(names), 4, names)
        self.assertRegex(names[0], r"^htmx\.min\.[0-9a-f]{12}\.js$")
        self.assertEqual(names[1:], [names[0] + suffix for suffix in (".br", ".gz", ".zstd")])

    def test_modules_import_files_that_exist(self):
        # Only hashed names remain, so an import of an unhashed name would get a 404.
        for module in self.static_root.rglob("*.mjs"):
            for name in re.findall(r"""from\s*["'](\.{1,2}/[^"']+)["']""", module.read_text()):
                self.assertTrue((module.parent / name).is_file(), f"{module.name}: {name}")


class ClientAddressTest(SimpleTestCase):
    async def address(self, client: str, forwarded: str) -> str:
        """The address that Django takes for that of the reader."""

        seen = []

        def note(scope: dict, **_options: object) -> None:
            seen.append(scope["client"][0])

        request_started.connect(note)
        self.addCleanup(request_started.disconnect, note)
        headers = [("x-forwarded-for", forwarded)]
        await request(load_application(), "/health", headers, client=(client, 1))
        return seen[0]

    async def test_the_proxy_names_the_reader(self):
        reader = "203.0.113.9"
        for proxy in ("127.0.0.1", "172.18.0.1", "::1"):
            with self.subTest(proxy):
                self.assertEqual(await self.address(proxy, reader), reader)
                # A reader can send the header too. The proxy adds the true address at the end.
                self.assertEqual(await self.address(proxy, f"198.51.100.1, {reader}"), reader)

    async def test_nobody_else_may_name_one(self):
        self.assertEqual(await self.address("203.0.113.9", "198.51.100.1"), "203.0.113.9")

    async def test_a_proxy_with_a_public_address_needs_the_setting(self):
        with override_settings(TRUSTED_PROXIES=["127.0.0.1", "198.51.100.0/24"]):
            address = await self.address("127.0.0.1", "203.0.113.9, 198.51.100.1")
        self.assertEqual(address, "203.0.113.9")


class MediaTest(SimpleTestCase):
    async def test_media_is_served_and_runs_no_script(self):
        media_root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        static_root = self.enterContext(tempfile.TemporaryDirectory())
        (media_root / "photo.svg").write_bytes(b"<svg/>")
        with override_settings(DEBUG=False, MEDIA_ROOT=media_root, STATIC_ROOT=static_root):
            response = await request(load_application(), "/media/photo.svg")

        self.assertEqual(response["status"], 200)
        self.assertEqual(response["headers"]["cache-control"], "no-cache")
        # Media skips Django's middleware, so its CSP does not apply; an SVG could carry script.
        self.assertEqual(
            response["headers"]["content-security-policy"], "default-src 'none'; sandbox"
        )
        self.assertEqual(response["headers"]["x-content-type-options"], "nosniff")
        # Other sites could otherwise read media through a signed-in user's browser.
        self.assertNotIn("access-control-allow-origin", response["headers"])
