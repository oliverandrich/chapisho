# SPDX-License-Identifier: AGPL-3.0-or-later
"""The page for the import follows the work of the worker."""

from tempfile import TemporaryDirectory
from unittest import mock

from django.test import override_settings
from model_bakery import baker
from playwright.sync_api import FilePayload, expect

from chapisho import importing, outbound
from chapisho.models import ImportedEntry, Membership, Site, User
from chapisho.outbound import Answer
from tests.browser import BrowserTestCase
from tests.test_bookmarks import headers
from tests.test_ghost import DATA, exported, lexical


class ImportTest(BrowserTestCase):
    def setUp(self):
        super().setUp()
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        media = override_settings(MEDIA_ROOT=folder.name)
        media.enable()
        self.addCleanup(media.disable)

        self.site = Site.objects.create(name="Ada", slug="ada")
        admin = baker.make(User)
        baker.make(Membership, user=admin, site=self.site, role="admin")
        self.sign_in(admin)

    def test_the_progress_and_the_report(self):
        paragraph = {"type": "paragraph", "children": [{"type": "text", "text": "Hello"}]}
        posts = [
            post | {"visibility": "public", "lexical": lexical(paragraph)} for post in DATA["posts"]
        ]
        file: FilePayload = {
            "name": "export.json",
            "mimeType": "application/json",
            "buffer": exported(DATA | {"posts": posts}),
        }
        page = self.page
        page.goto(self.url("/studio/sites/ada/settings/import/"))
        page.get_by_label("Address of the old blog").fill("https://old.example/")
        page.get_by_label("Export").set_input_files(file)

        def answer(url: str, **_options: object) -> Answer:
            found = url == "https://old.example/"
            return Answer(url, 200 if found else 404, headers("text/html"), b"")

        # The worker has not begun.
        with (
            mock.patch.object(outbound, "request", answer),
            mock.patch.object(importing.import_entry.__class__, "enqueue"),
            # Without a task in the queue, the page would give up.
            mock.patch.object(importing, "stop_waiting"),
        ):
            page.get_by_role("button", name="Start the import").click()
            expect(page.get_by_text("0 of 2 entries are done.")).to_be_visible()
            expect(page.get_by_label("Export")).to_have_count(0)

            first, second = ImportedEntry.objects.order_by("pk")
            importing.import_entry.call(first.pk)
            expect(page.get_by_text("1 of 2 entries are done.")).to_be_visible()
            importing.import_entry.call(second.pk)

        # The page finds the end by itself, and brings the form back.
        expect(page.get_by_role("button", name="Start the import")).to_be_visible()
        expect(page.get_by_text("An image could not be loaded")).to_be_visible()
        page.get_by_role("link", name="Old").click()
        expect(page.get_by_text("Hello")).to_be_visible()
