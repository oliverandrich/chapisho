# SPDX-License-Identifier: AGPL-3.0-or-later
"""From the choice in the studio to what a reader and an AI bot get, in Chromium."""

from urllib.parse import urlsplit

from django.test import override_settings
from django.urls import reverse
from model_bakery import baker
from playwright.sync_api import expect

from chapisho.models import Domain, Membership, Post, Site, User
from tests.browser import BrowserTestCase
from tests.test_bots import CHATGPT_USER, GPTBOT
from tests.test_writing import written


@override_settings(ROOT_URLCONF="chapisho.urls")
class AIBotsTest(BrowserTestCase):
    def test_one_site_per_choice(self):
        admin = baker.make(User)
        self.sign_in(admin)
        port = urlsplit(self.live_server_url).port

        # The answer to a bot: its status, the type of its text, and a part of it.
        for name, choice, answer in (
            ("ada", "Ignore", (200, "text/html", "<p>Salt and wind</p>")),
            ("bob", "Block", (403, "text/plain", "does not serve AI bots")),
            ("eve", "Support", (200, "text/markdown", "\n\nSalt and wind\n")),
        ):
            site = Site.objects.create(name=name, slug=name)
            Domain.objects.create(site=site, host=f"{name}.localhost", is_primary=True)
            baker.make(Membership, user=admin, site=site, role="admin")
            post = Post(site=site, title="Sea", content=written("Salt and wind"))
            post.publish()
            address = f"http://{name}.localhost:{port}/{post.address}/"

            with self.subTest(choice):
                self.page.goto(self.url(f"/studio/sites/{name}/settings/ai-bots/"))
                section = self.page.get_by_role("main")
                expect(section.get_by_role("radio", name="Ignore")).to_be_checked()
                # A new site ignores them, so there is nothing to save.
                if choice != "Ignore":
                    section.get_by_role("radio", name=choice).check()
                    expect(self.page.get_by_role("status")).to_have_text("Saved.")
                expect(section.get_by_role("radio", name=choice)).to_be_checked()

                bot = self.context.request.get(address, headers={"User-Agent": GPTBOT})
                status, kind, text = answer
                self.assertEqual(bot.status, status)
                self.assertTrue(bot.headers["content-type"].startswith(kind))
                self.assertIn(text, bot.text())

                # People read the same page on every site.
                self.page.goto(address)
                expect(self.page.get_by_role("article")).to_contain_text("Salt and wind")

    def test_a_blocking_site_admits_assistants(self):
        admin = baker.make(User)
        self.sign_in(admin)
        site = Site.objects.create(name="ada", slug="ada")
        Domain.objects.create(site=site, host="ada.localhost", is_primary=True)
        baker.make(Membership, user=admin, site=site, role="admin")
        blog = f"http://ada.localhost:{urlsplit(self.live_server_url).port}/"

        def status(name: str) -> int:
            return self.context.request.get(blog, headers={"User-Agent": name}).status

        self.page.goto(self.url("/studio/sites/ada/settings/ai-bots/"))
        section = self.page.get_by_role("main")
        exception = section.get_by_role("checkbox", name="Let AI assistants read a page")
        # It belongs to one choice alone.
        expect(exception).to_be_hidden()
        section.get_by_role("radio", name="Block").check()
        expect(self.page.get_by_role("status")).to_have_text("Saved.")
        self.assertEqual((status(CHATGPT_USER), status(GPTBOT)), (403, 403))

        expect(exception).not_to_be_checked()
        with self.page.expect_response(f"**{reverse('ai_settings', args=['ada'])}"):
            exception.check()
        self.page.reload()
        expect(exception).to_be_checked()
        self.assertEqual((status(CHATGPT_USER), status(GPTBOT)), (200, 403))

    def test_the_arrow_keys_move_through_the_choices(self):
        admin = baker.make(User)
        self.sign_in(admin)
        site = Site.objects.create(name="ada", slug="ada")
        baker.make(Membership, user=admin, site=site, role="admin")
        self.page.goto(self.url("/studio/sites/ada/settings/ai-bots/"))
        self.page.get_by_role("radio", name="Ignore").focus()

        # Each answer replaces the form, and the next key needs the focus again.
        for choice in ("Block", "Support"):
            with self.page.expect_response("**/ai-bots/"):
                self.page.keyboard.press("ArrowDown")
            expect(self.page.get_by_role("status")).to_have_text("Saved.")
            expect(self.page.get_by_role("radio", name=choice)).to_be_checked()
            expect(self.page.get_by_role("radio", name=choice)).to_be_focused()
