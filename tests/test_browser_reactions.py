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
from tests.entries import make_entry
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
        post = make_entry(
            Post,
            site=self.site,
            draft__title="Beach",
            draft__content=written("Sand and wind."),
            draft__revision=1,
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
        page.goto(self.url("/studio/sites/ada/"))
        page.get_by_role("link", name="Reactions").first.click()
        expect(page.get_by_role("heading", name="Reactions to check")).to_be_visible()
        row = page.get_by_role("listitem").filter(has_text="Next week.")
        expect(row).to_contain_text("@bob@other.example")
        expect(row).to_contain_text("Mastodon")
        # The blog answered this one, which approved it.
        expect(page.get_by_text("What a nice place!")).to_have_count(0)
        row.get_by_role("button", name="Approve").click()
        expect(page.get_by_text("New reactions from @bob@other.example")).to_be_visible()
        row = page.get_by_role("listitem").filter(has_text="The butler did it.")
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

    def test_an_answer_from_the_studio(self):
        self.server.reply("eve", "What a nice place!")
        reactions.collect_reactions.func()
        page = self.page
        page.goto(self.url("/studio/sites/ada/mentions/"))
        page.get_by_role("button", name="Answer", exact=True).click()
        field = page.get_by_label("Answer @eve@other.example")
        expect(field).to_be_focused()
        field.press_sequentially("Come and see it.")
        expect(page.get_by_text("35 / 500")).to_be_visible()

        # The text stays, and so does the panel.
        self.server.failures = {"POST /api/v1/statuses": 503}
        send = page.get_by_role("button", name="Approve and answer")
        send.click()
        expect(page.get_by_role("alert")).to_contain_text("Mastodon did not answer")
        expect(field).to_have_value("Come and see it.")

        self.server.failures = {}
        send.click()
        expect(page.get_by_text("Your answer is on Mastodon and on the blog.")).to_be_visible()
        expect(page.get_by_text("What a nice place!")).to_have_count(0)
        self.assertEqual(self.server.sent[0]["status"], "@eve@other.example Come and see it.")

        page.goto(f"{self.blog}/{self.post.address}/")
        replies = page.get_by_role("region", name="Reactions").get_by_role("article")
        expect(replies).to_have_count(2)
        expect(replies.nth(1)).to_contain_text("Come and see it.")

        page.goto(self.url("/studio/sites/ada/mentions/checked/"))
        row = page.get_by_role("listitem").filter(has_text="Come and see it.")
        row.get_by_role("button", name="Delete", exact=True).click()
        expect(row.get_by_text("It disappears from Mastodon too.")).to_be_visible()
        row.get_by_role("button", name="Delete for good").click()
        expect(row).to_have_count(0)
        self.assertEqual(len(self.server.replies), 1)
