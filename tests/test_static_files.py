# SPDX-License-Identifier: AGPL-3.0-or-later
import json
from collections.abc import AsyncIterable
from pathlib import Path
from tempfile import TemporaryDirectory

from django.contrib.staticfiles.finders import find
from django.http import StreamingHttpResponse
from django.test import AsyncClient, SimpleTestCase, TestCase, override_settings
from django_static_bundle.storage import HashedStaticFilesStorage


class DebugStaticFilesTest(TestCase):
    @override_settings(DEBUG=True)
    async def test_debug_serves_app_static_files_without_collectstatic(self):
        # Outside DEBUG, asgi.py serves STATIC_ROOT. In DEBUG, Django serves the app
        # directories.
        response = await AsyncClient().get("/static/vendor/htmx/htmx.min.js")
        assert isinstance(response, StreamingHttpResponse)
        content = response.streaming_content

        # Django's ASGI handler warns about every response that streams a synchronous iterator.
        assert isinstance(content, AsyncIterable)
        body = b"".join([chunk async for chunk in content])

        self.assertIn(b"htmx", body)

    @override_settings(DEBUG=True)
    async def test_debug_static_files_revalidate(self):
        # Last-Modified alone lets a browser reuse an old tailwind.css after a rebuild.
        response = await AsyncClient().get("/static/vendor/htmx/htmx.min.js")
        self.assertEqual(response.headers["Cache-Control"], "no-cache")
        # The frame of a block for HTML has no origin, and shows the font of the theme.
        self.assertEqual(response.headers["Access-Control-Allow-Origin"], "*")

    def test_outside_debug_django_serves_no_static_files(self):
        self.assertEqual(self.client.get("/static/vendor/htmx/htmx.min.js").status_code, 404)


class VendoredLexicalTest(SimpleTestCase):
    def test_the_hashed_storage_leaves_the_module_unchanged(self):
        # The storage rewrites imports. The minified code holds strings that look like some.
        name = "vendor/lexical/lexical.mjs"
        source = find(name)
        assert isinstance(source, str)

        with TemporaryDirectory() as directory:
            storage = HashedStaticFilesStorage(location=directory, base_url="/static/")
            with open(source, "rb") as file:
                storage.save(name, file)
            errors = [
                error
                for *_, error in storage.post_process({name: (storage, name)})
                if isinstance(error, Exception)
            ]
            hashed = json.loads(Path(directory, "staticfiles.json").read_text())["paths"][name]

            self.assertEqual(errors, [])
            self.assertEqual(Path(directory, hashed).read_bytes(), Path(source).read_bytes())
