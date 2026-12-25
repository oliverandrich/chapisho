# SPDX-License-Identifier: AGPL-3.0-or-later
"""Two blogs mention each other over HTTP, and an editor decides in Chromium."""

from urllib.parse import urlsplit

from django.test import override_settings
from model_bakery import baker
from playwright.sync_api import expect

from chapisho import announcing
from chapisho.models import Domain, Membership, Mention, Post, Site, User
from tests.browser import BrowserTestCase
from tests.test_announcing import linking
from tests.test_writing import written


@override_settings(ROOT_URLCONF="chapisho.urls")
class WebmentionTest(BrowserTestCase):
    def setUp(self):
        super().setUp()
        self.ada, self.bob = (
            Site.objects.create(name=name, slug=name.lower()) for name in ("Ada", "Bob")
        )
        for site in (self.ada, self.bob):
            Domain.objects.create(site=site, host=f"{site.slug}.localhost", is_primary=True)

        self.post = Post(site=self.ada, title="Beach", content=written("Sand"))
        self.post.publish()
        port = urlsplit(self.live_server_url).port
        self.address = f"http://ada.localhost:{port}/{self.post.address}/"

    def announce(self) -> None:
        # Only a development server may reach itself.
        with override_settings(DEBUG=True):
            announcing.announce_links.call()

    def link(self, title: str) -> Post:
        post = Post(site=self.bob, title=title, content=linking(self.address))
        post.publish()
        return post

    def test_from_a_link_to_the_post_it_names(self):
        first = self.link("What I read")
        self.announce()

        page = self.page
        page.goto(self.address)
        expect(page.get_by_role("heading", name="Beach")).to_be_visible()
        expect(page.get_by_text("What I read")).to_have_count(0)

        editor = baker.make(User)
        baker.make(Membership, user=editor, site=self.ada, role="editor")
        self.sign_in(editor)
        page.goto(self.url("/sites/ada/"))
        page.get_by_role("link", name="1 webmention waits for approval").click()
        expect(page.get_by_text("What I read")).to_be_visible()
        page.get_by_role("button", name="Approve").click()
        expect(page.get_by_role("status")).to_contain_text("Readers see it now.")

        # The second one needs no approval.
        self.link("One more link")
        self.announce()
        page.goto(self.address)
        reactions = page.get_by_role("region", name="Reactions")
        expect(reactions.get_by_role("article")).to_have_count(2)
        expect(reactions).to_contain_text("What I read")
        expect(reactions).to_contain_text("One more link")

        # Bob withdraws the first post.
        first.delete()
        self.announce()
        page.reload()
        expect(reactions.get_by_role("article")).to_have_count(1)
        expect(reactions).not_to_contain_text("What I read")

        page.goto(self.url("/sites/ada/mentions/"))
        page.get_by_text("Delete", exact=True).click()
        page.get_by_role("button", name="Delete for good").click()
        expect(page.get_by_role("status")).to_have_text("Deleted.")
        self.assertFalse(Mention.objects.exists())
        page.goto(self.address)
        expect(page.get_by_role("region", name="Reactions")).to_have_count(0)
