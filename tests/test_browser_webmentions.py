# SPDX-License-Identifier: AGPL-3.0-or-later
"""Two blogs mention each other over HTTP, and an editor decides in Chromium."""

from urllib.parse import urlsplit

from django.test import override_settings
from model_bakery import baker
from playwright.sync_api import expect

from chapisho import announcing
from chapisho.models import Domain, Membership, Mention, Post, Site, User
from tests.entries import make_entry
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

        self.post = make_entry(
            Post, site=self.ada, draft__title="Beach", draft__content=written("Sand")
        )
        self.post.publish()
        port = urlsplit(self.live_server_url).port
        self.address = f"http://ada.localhost:{port}/{self.post.address}/"

    def announce(self) -> None:
        # After a publication the editor takes its lock again. The task skips the post meanwhile,
        # and only its next run would find it.
        self.page.goto("about:blank")
        self.wait_for_requests()

        # Only a development server may reach itself.
        with override_settings(DEBUG=True):
            announcing.announce_links.call()

    def link(self, title: str) -> Post:
        post = make_entry(
            Post, site=self.bob, draft__title=title, draft__content=linking(self.address)
        )
        post.publish()
        return post

    def test_a_reply_and_a_like_from_the_studio(self):
        author = baker.make(User)
        baker.make(Membership, user=author, site=self.bob, role="author")
        self.sign_in(author)

        page = self.page
        # The page of Ada tells its title to the server, which may reach itself for that.
        with override_settings(DEBUG=True):
            for kind, text in (("Reply", "I was there too."), ("Like", "Lovely.")):
                page.goto(self.url("/studio/sites/bob/posts/"))
                page.get_by_role("button", name="More kinds of posts").click()
                page.get_by_role("button", name="New note").click()
                page.get_by_role("textbox", name="Content").click()
                page.keyboard.type(text)
                page.get_by_role("button", name="Details").click()
                panel = page.get_by_role("complementary", name="Details")
                panel.get_by_text("Reaction to another site").click()
                panel.get_by_label("Address of the page").fill(self.address)
                panel.get_by_label("Kind").select_option(kind)
                panel.get_by_role("button", name="Publish", exact=True).click()
                expect(page.get_by_text("Published.", exact=True)).to_be_visible()
        self.announce()

        page.goto(f"http://bob.localhost:{urlsplit(self.live_server_url).port}/")
        expect(page.get_by_text("In reply to Beach")).to_be_visible()
        expect(page.get_by_text("Liked: Beach")).to_be_visible()

        self.assertEqual(set(Mention.objects.values_list("kind", flat=True)), {"reply", "like"})
        Mention.objects.update(status=Mention.Status.SHOWN)
        page.goto(self.address)
        reactions = page.get_by_role("region", name="Reactions")
        expect(reactions.get_by_text("Liked by Bob")).to_be_visible()
        expect(reactions.get_by_role("article")).to_contain_text("I was there too.")

    def test_a_link_from_the_studio(self):
        author = baker.make(User)
        baker.make(Membership, user=author, site=self.bob, role="author")
        self.sign_in(author)

        page = self.page
        with override_settings(DEBUG=True):
            page.goto(self.url("/studio/sites/bob/posts/"))
            page.get_by_role("button", name="More kinds of posts").click()
            page.get_by_role("link", name="New link").click()
            page.get_by_label("Address of the page").fill(self.address)
            page.get_by_role("button", name="Create the draft").click()
            # The page of Ada names its title.
            expect(page.get_by_label("Title")).to_have_value("Beach")
            expect(page.get_by_role("link", name=self.address)).to_be_visible()
            page.get_by_role("textbox", name="Content").click()
            page.keyboard.type("Sand between the toes.")
            page.get_by_role("banner").get_by_role("button", name="Publish").click()
            panel = page.get_by_role("complementary", name="Details")
            panel.get_by_role("button", name="Publish", exact=True).click()
            expect(page.get_by_text("Published.", exact=True)).to_be_visible()
        self.announce()

        page.goto(f"http://bob.localhost:{urlsplit(self.live_server_url).port}/")
        expect(page.get_by_text("Sand between the toes.")).to_be_visible()
        self.assertEqual(Mention.objects.get().kind, "repost")
        page.get_by_role("link", name="Beach", exact=True).click()
        page.wait_for_url(self.address)

    def test_the_title_of_a_link_starts_its_text(self):
        post = make_entry(
            Post, site=self.bob, draft__title="Beach", kind="link", reference=self.address
        )
        post.draft.reference_kind = "repost"
        post.draft.content = written("Sand between the toes. " * 20)
        post.draft.save()
        post.publish()

        blog = f"http://bob.localhost:{urlsplit(self.live_server_url).port}/"
        for path in ("", f"{post.address}/"):
            with self.subTest(path):
                self.page.goto(blog + path)
                title = self.page.get_by_role("link", name="Beach", exact=True)
                # The first line of the text stands beside the title, the next ones below it.
                script = """title => {
                    const text = document.querySelector(".e-content > p").getClientRects();
                    const own = title.getClientRects()[0];
                    return [text[0].left > own.right, Math.abs(text[0].top - own.top) < 2,
                        text[1].left === own.left];
                }"""
                self.assertEqual(title.evaluate(script), [True, True, True])
                separator = """title => getComputedStyle(title.parentElement, "::after").content"""
                self.assertEqual(title.evaluate(separator), '" – "')

    def sign_in_editor(self) -> None:
        editor = baker.make(User)
        baker.make(Membership, user=editor, site=self.ada, role="editor")
        self.sign_in(editor)

    def waiting(self, host: str, path: str = "") -> None:
        source = f"https://{host}/{path}"
        fields = {"source": source, "url": source, "host": host}
        Mention.objects.create(site=self.ada, post=self.post, status="waiting", **fields)

    def test_from_a_link_to_the_post_it_names(self):
        first = self.link("What I read")
        self.announce()

        page = self.page
        page.goto(self.address)
        expect(page.get_by_role("heading", name="Beach")).to_be_visible()
        expect(page.get_by_text("What I read")).to_have_count(0)

        self.sign_in_editor()
        page.goto(self.url("/studio/sites/ada/"))
        expect(page.locator("[data-stage=waiting]")).to_be_visible()
        expect(page.get_by_text("What I read")).to_be_visible()
        page.get_by_role("button", name="Approve").click()
        expect(page.get_by_text("Readers see it now.")).to_be_visible()
        expect(page).to_have_url(self.url("/studio/sites/ada/"))
        expect(page.locator("[data-stage=waiting]")).to_have_count(0)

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
        page.goto(self.address)
        expect(reactions.get_by_role("article")).to_have_count(1)
        expect(reactions).not_to_contain_text("What I read")

        page.goto(self.url("/studio/sites/ada/mentions/"))
        page.get_by_role("link", name="Checked", exact=True).click()
        page.get_by_role("button", name="Delete", exact=True).click()
        page.get_by_role("button", name="Delete for good").click()
        expect(page.get_by_text("Deleted.")).to_be_visible()
        self.assertFalse(Mention.objects.exists())
        page.goto(self.address)
        expect(page.get_by_role("region", name="Reactions")).to_have_count(0)

    def test_a_decision_does_not_scroll(self):
        for number in range(12):
            self.waiting(f"eve{number}.example")
        self.sign_in_editor()

        page = self.page
        page.goto(self.url("/studio/sites/ada/mentions/"))
        button = page.get_by_role("button", name="Hide").nth(8)
        button.scroll_into_view_if_needed()
        before = page.evaluate("scrollY")
        self.assertGreater(before, 200)
        button.click()
        expect(page.get_by_role("button", name="Hide")).to_have_count(11)
        # The message above the list may move the page by its own height.
        self.assertAlmostEqual(page.evaluate("scrollY"), before, delta=100)

    def test_several_mentions_are_decided_at_once(self):
        for number in range(4):
            self.waiting(f"eve{number}.example")
        self.sign_in_editor()

        page = self.page
        page.goto(self.url("/studio/sites/ada/mentions/"))
        bar = page.get_by_role("form", name="Selection")
        for number in (0, 1):
            page.get_by_role("checkbox", name=f"Select eve{number}.example").check()
        expect(bar).to_contain_text("2 selected")
        bar.get_by_role("button", name="Approve").click()
        expect(page.get_by_text("Readers see 2 reactions now.")).to_be_visible()
        expect(bar).to_be_hidden()
        self.assertEqual(Mention.objects.filter(status="shown").count(), 2)

        page.get_by_role("checkbox", name="Select eve2.example").check()
        bar.get_by_role("button", name="Select all").click()
        bar.get_by_role("button", name="Delete", exact=True).click()
        bar.get_by_role("button", name="Delete for good (2)").click()
        expect(page.get_by_text("2 reactions are deleted.")).to_be_visible()
        self.assertFalse(Mention.objects.filter(status="waiting").exists())

        page.get_by_role("link", name="Checked", exact=True).click()
        page.get_by_role("checkbox", name="Select eve0.example").check()
        page.set_viewport_size({"width": 360, "height": 800})
        expect(bar.get_by_role("button", name="Delete", exact=True)).to_be_in_viewport(ratio=1)
        bar.get_by_role("button", name="Hide").click()
        expect(page.get_by_text("1 reaction is hidden.")).to_be_visible()

    def test_a_site_is_blocked_and_let_in_again(self):
        for path in ("a/", "b/"):
            self.waiting("eve.example", path)
        self.sign_in_editor()

        page = self.page
        page.goto(self.url("/studio/sites/ada/mentions/"))
        page.get_by_role("button", name="Block the site").first.click()
        expect(page.get_by_text("This deletes 2 reactions from eve.example").first).to_be_visible()
        # Only one popover is open, and the buttons of the rows stand outside of it.
        page.locator(":popover-open").get_by_role("button", name="Block the site").click()
        expect(page.get_by_text("Blocked eve.example.")).to_be_visible()
        self.assertFalse(Mention.objects.exists())

        page.get_by_role("link", name="Blocked sites").click()
        page.get_by_role("button", name="Lift the block").click()
        expect(
            page.get_by_text("The blog accepts reactions from eve.example again.")
        ).to_be_visible()
        expect(page.get_by_text("No site is blocked.")).to_be_visible()
