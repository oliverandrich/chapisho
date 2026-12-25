# SPDX-License-Identifier: AGPL-3.0-or-later
"""Each site decides how it treats AI bots."""

from django.urls import reverse
from model_bakery import baker

from chapisho.models import Membership, User
from tests.test_blog import BlogCase


class ChoiceTest(BlogCase):
    def setUp(self):
        self.admin = baker.make(User)
        self.membership = baker.make(Membership, user=self.admin, site=self.site, role="admin")
        self.client.force_login(self.admin)

    def choose(self, choice: str):
        return self.client.post(reverse("change_ai_bots", args=["ada"]), {"ai_bots": choice})

    def test_a_new_site_ignores_them(self):
        self.assertEqual(self.site.ai_bots, "ignore")
        response = self.client.get(reverse("site_settings", args=["ada"]))
        self.assertContains(response, 'value="ignore"')
        self.assertContains(response, " checked", count=1)

    def test_the_choices_speak_german(self):
        url = reverse("site_settings", args=["ada"])
        response = self.client.get(url, headers={"accept-language": "de"})
        for text in ("Ignorieren", "Blockieren", "Unterstützen"):
            self.assertContains(response, f">{text}</span>")

    def test_an_admin_chooses_for_one_site(self):
        for choice in ("block", "support", "ignore"):
            with self.subTest(choice):
                self.assertRedirects(self.choose(choice), "/sites/ada/settings/")
                self.site.refresh_from_db()
                self.assertEqual(self.site.ai_bots, choice)
        self.choose("block")
        self.other.refresh_from_db()
        self.assertEqual(self.other.ai_bots, "ignore")

    def test_nothing_else_is_accepted(self):
        for choice in ("", "eat"):
            with self.subTest(choice):
                self.assertContains(self.choose(choice), "error-message")
        self.site.refresh_from_db()
        self.assertEqual(self.site.ai_bots, "ignore")

    def test_others_may_not(self):
        self.membership.role = "editor"
        self.membership.save()
        self.assertEqual(self.choose("block").status_code, 403)
