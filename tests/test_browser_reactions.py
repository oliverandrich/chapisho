# SPDX-License-Identifier: AGPL-3.0-or-later
"""Replies from Mastodon, from their approval in the studio to the page of the post."""

from unittest import mock

from django.test import override_settings
from model_bakery import baker
from playwright.sync_api import expect

from chapisho import encryption, outbound, reactions
from chapisho.models import (
    Avatar,
    Domain,
    MastodonAccount,
    MastodonStatus,
    Membership,
    Post,
    Site,
    User,
)
from tests.browser import BrowserTestCase
from tests.test_crossposting import HOST
from tests.test_reactions import Mastodon
from tests.test_writing import written


@override_settings(ROOT_URLCONF="chapisho.urls")
class ReactionsTest(BrowserTestCase):
    def setUp(self):
        super().setUp()
        self.server = Mastodon()
        self.enterContext(mock.patch.object(outbound, "request", self.server.request))
        self.site = Site.objects.create(name="Ada", slug="ada")
        self.blog = f"http://ada.localhost:{self.live_server_url.rpartition(':')[2]}"
        Domain.objects.create(site=self.site, host="ada.localhost", is_primary=True)
        MastodonAccount.objects.create(
            site=self.site,
            server=HOST,
            username="ada",
            token=encryption.encrypt("token"),
            notified_id="0",
        )
        self.post = self.shared()
        editor = baker.make(User)
        baker.make(Membership, user=editor, site=self.site, role="editor")
        self.sign_in(editor)

    def shared(self) -> Post:
        post = Post.objects.create(
            site=self.site, title="Beach", content=written("Sand and wind."), revision=1
        )
        post.publish()
        self.server.statuses["100"] = {"status": "Beach"}
        self.server.created["100"] = "2026-01-01T00:00:00Z"
        MastodonStatus.objects.create(
            site=self.site,
            post=post,
            server=HOST,
            username="ada",
            status_id="100",
            url=f"https://{HOST}/@ada/100",
        )
        return post

    def test_a_conversation(self):
        first = self.server.reply("eve", "What a nice place!")
        answer = self.server.reply("ada", "Come and see it.", to=first)
        self.server.reply("bob", "Next week.", to=answer)
        self.server.reply("cleo", "The butler did it.", spoiler_text="The end of a film")
        self.server.react("favourite", "dan")
        reactions.collect_reactions.func()
        self.assertEqual(Avatar.objects.count(), 4)

        page = self.page
        page.goto(self.url("/sites/ada/"))
        page.get_by_role("link", name="Reactions").first.click()
        expect(page.get_by_role("heading", name="Reactions to check")).to_be_visible()
        row = page.get_by_role("listitem").filter(has_text="What a nice place!")
        expect(row).to_contain_text("@eve@other.example")
        expect(row).to_contain_text("Mastodon")
        row.get_by_role("button", name="Approve").click()
        expect(page.get_by_text("New reactions from @eve@other.example")).to_be_visible()
        for text in ("Next week.", "The butler did it."):
            row = page.get_by_role("listitem").filter(has_text=text)
            row.get_by_role("button", name="Approve").click()
            expect(row).to_have_count(0)

        page.goto(f"{self.blog}/{self.post.address}/")
        found = page.get_by_role("region", name="Reactions")
        replies = found.get_by_role("article")
        expect(replies).to_have_count(4)
        expect(replies.nth(1)).to_contain_text("in reply to Eve")
        expect(replies.nth(1)).to_contain_text("on Mastodon")
        expect(found).to_contain_text("1 like on Mastodon")
        link = found.get_by_role("link", name="Reply on Mastodon")
        expect(link).to_have_attribute("href", f"https://{HOST}/@ada/100")

        covered = found.get_by_text("The butler did it.")
        expect(covered).to_be_hidden()
        found.get_by_text("The end of a film").click()
        expect(covered).to_be_visible()

        # The copies come from the blog itself.
        pictures = found.locator("img")
        expect(pictures).to_have_count(4)
        for each in pictures.all():
            self.assertTrue(str(each.evaluate("image => image.src")).startswith(self.blog))
