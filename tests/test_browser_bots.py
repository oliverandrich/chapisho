# SPDX-License-Identifier: AGPL-3.0-or-later
"""From the choice in the studio to what a reader and an AI bot get, in Chromium."""

from urllib.parse import urlsplit

from django.test import override_settings
from model_bakery import baker
from playwright.sync_api import expect

from chapisho.models import Domain, Membership, Post, Site, User
from tests.browser import BrowserTestCase
from tests.test_bots import GPTBOT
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
                self.page.goto(self.url(f"/sites/{name}/settings/"))
                section = self.page.get_by_role("region", name="AI bots")
                expect(section.get_by_role("radio", name="Ignore")).to_be_checked()
                section.get_by_role("radio", name=choice).check()
                section.get_by_role("button", name="Save the choice").click()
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
