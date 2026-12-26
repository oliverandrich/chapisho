# SPDX-License-Identifier: AGPL-3.0-or-later
"""Posts go into the trash and come back, in Chromium."""

from urllib.parse import urlsplit

from django.test import override_settings
from model_bakery import baker
from playwright.sync_api import Locator, expect

from chapisho.models import Domain, Membership, Post, Site, User
from tests.browser import BrowserTestCase
from tests.test_writing import written


@override_settings(ROOT_URLCONF="chapisho.urls")
class TrashTest(BrowserTestCase):
    def setUp(self):
        super().setUp()
        self.site = Site.objects.create(name="Ada", slug="ada")
        Domain.objects.create(site=self.site, host="ada.localhost", is_primary=True)
        editor = baker.make(User)
        baker.make(Membership, user=editor, site=self.site, role="editor")
        for title in ("Sea", "Sun", "Tea"):
            post = Post(site=self.site, title=title, revision=1, content=written("Text"))
            post.publish()
            post.take_address("")
        port = urlsplit(self.live_server_url).port
        self.address = f"http://ada.localhost:{port}/{post.address}/"
        self.sign_in(editor)
        self.page.goto(self.url("/sites/ada/posts/"))
        self.bar = self.page.get_by_role("form", name="Selection")

    def button(self, name: str) -> Locator:
        return self.page.get_by_role("button", name=name, exact=True)

    def choose(self, *names: str) -> None:
        for name in names:
            self.page.get_by_role("checkbox", name=f"Select {name}").check()

    def test_a_post_comes_back_from_the_trash(self):
        page = self.page
        self.button("Move Tea to the trash").click()
        expect(page.get_by_text("1 entry is in the trash.")).to_be_visible()
        expect(page.get_by_role("link", name="Tea", exact=False)).to_have_count(0)
        page.goto(self.address)
        expect(page.get_by_role("heading", name="Tea")).to_have_count(0)

        page.goto(self.url("/sites/ada/posts/"))
        page.get_by_role("combobox", name="Status").select_option("Trash")
        expect(page.get_by_text("In the trash since")).to_be_visible()
        # Nobody shall believe that readers still see it.
        expect(page.get_by_text("Before: Published")).to_be_visible()
        self.button("Restore Tea").click()
        expect(page.get_by_text("1 entry is back.")).to_be_visible()
        expect(page.get_by_text("No entry matches")).to_be_visible()

        page.get_by_role("link", name="Reset the filters").click()
        page.get_by_role("link", name="View Tea on the blog").click()
        page.wait_for_url(self.address)
        expect(page.get_by_role("heading", name="Tea")).to_be_visible()

    def test_several_posts_are_deleted_for_good(self):
        page = self.page
        page.set_viewport_size({"width": 360, "height": 800})
        self.choose("Sea", "Sun")
        self.bar.get_by_role("button", name="Move to the trash").click()
        expect(page.get_by_text("2 entries are in the trash.")).to_be_visible()

        page.get_by_role("combobox", name="Status").select_option("Trash")
        expect(self.button("Restore Sea")).to_be_visible()
        self.choose("Sea", "Sun")
        self.bar.get_by_role("button", name="Delete", exact=True).click()
        self.button("Delete for good (2)").click()
        expect(page.get_by_text("2 entries are deleted.")).to_be_visible()
        self.assertEqual([post.title for post in Post.everything.all()], ["Tea"])

    def test_the_rest_of_the_row_opens_the_editor(self):
        # The link of the title lies above this text.
        self.page.get_by_text("Published on").first.click(force=True)
        expect(self.page.get_by_role("button", name="Details")).to_be_visible()
