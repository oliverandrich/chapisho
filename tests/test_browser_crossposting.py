# SPDX-License-Identifier: AGPL-3.0-or-later
"""The part for Mastodon in the details panel, in Chromium."""

from unittest import mock

from django.test import override_settings
from django.urls import reverse
from model_bakery import baker
from playwright.sync_api import expect

from chapisho import encryption, outbound
from chapisho.models import Domain, MastodonAccount, Membership, Post, Site, User
from tests.entries import make_entry
from tests.browser import BrowserTestCase
from tests.test_crossposting import HOST, Server


@override_settings(ROOT_URLCONF="chapisho.urls")
class ShareTest(BrowserTestCase):
    def setUp(self):
        super().setUp()
        self.server = Server()
        self.enterContext(mock.patch.object(outbound, "request", self.server.request))
        self.site = Site.objects.create(name="Ada", slug="ada")
        Domain.objects.create(site=self.site, host="ada.example", is_primary=True)
        MastodonAccount.objects.create(
            site=self.site, server=HOST, username="ada", token=encryption.encrypt("token")
        )
        editor = baker.make(User)
        baker.make(Membership, user=editor, site=self.site, role="editor")
        self.sign_in(editor)
        self.post = make_entry(Post, site=self.site, author=editor, kind="article")
        self.page.goto(self.url(reverse("edit_post", args=["ada", self.post.pk])))

    def write(self) -> None:
        self.page.locator("[data-title]").fill("Fog")
        text = self.page.locator("#text")
        expect(text).to_have_attribute("contenteditable", "true")
        text.click()
        self.page.keyboard.type("It was grey.")

    def test_the_preview_follows_the_panel(self):
        self.write()
        self.page.get_by_role("button", name="Details").click()
        part = self.page.locator("#mastodon")
        shown = part.locator("[data-preview]")
        expect(shown).to_contain_text("Fog It was grey. http")

        part.get_by_text("Change the text").click()
        part.get_by_label("Text of your own").fill("Read this")
        expect(shown).to_contain_text("Read this")
        expect(shown).not_to_contain_text("grey")

        switch = part.get_by_label("Share on Mastodon")
        expect(switch).to_be_checked()
        switch.uncheck()
        expect(shown).to_be_hidden()
        switch.check()
        expect(shown).to_be_visible()

        visibility = self.page.locator("[name=visibility]")
        self.page.locator("details", has=visibility).locator("summary").click()
        visibility.select_option("unlisted")
        expect(part).to_be_hidden()
        visibility.select_option("public")
        expect(part).to_be_visible()

    def test_the_hint_follows_the_address_and_the_switch(self):
        self.write()
        self.page.get_by_role("button", name="Details").click()
        self.page.get_by_text("Reaction to another site").click()
        address = self.page.get_by_label("Address of the page")
        hint = self.page.locator("#id_reference_helptext")
        expect(hint).to_have_text("The other site learns about your post.")

        address.fill("https://web.other.example/@eve/123")
        self.page.get_by_label("Kind").select_option("reply")
        expect(hint).to_have_text("Appears on Mastodon as a reply to this post.")
        shown = self.page.locator("#mastodon [data-preview]")
        expect(shown).to_contain_text("@eve@web.other.example Fog")
        expect(shown).not_to_contain_text("Appears")

        switch = self.page.get_by_label("Share on Mastodon")
        switch.uncheck()
        expect(hint).to_contain_text("Turn on “Share on Mastodon”")
        switch.check()
        address.fill("https://other.example/fog")
        address.blur()
        expect(hint).to_have_text("The other site learns about your post.")

    def test_publish_and_find_the_status(self):
        self.write()
        self.page.get_by_role("button", name="Details").click()
        self.page.locator("#details").get_by_role("button", name="Publish", exact=True).click()
        expect(self.page.get_by_text("Published.", exact=True)).to_be_visible()

        self.page.reload()
        self.open_details()
        link = self.page.get_by_role("link", name="Open on Mastodon")
        expect(link).to_have_attribute("href", f"https://{HOST}/@ada/100")
        self.assertIn("It was grey.", self.server.texts[0])
