# SPDX-License-Identifier: AGPL-3.0-or-later
"""The panels that ask before something goes which nobody can bring back with one step."""

from django.test import override_settings
from django.urls import reverse
from ithibati.models import Passkey
from model_bakery import baker
from playwright.sync_api import expect

from chapisho.models import Domain, Membership, Site, User
from tests.browser import BrowserTestCase


@override_settings(ROOT_URLCONF="chapisho.urls")
class ConfirmationTest(BrowserTestCase):
    def setUp(self):
        super().setUp()
        self.site = Site.objects.create(name="Ada", slug="ada")
        # Only a superadmin changes domains.
        self.admin = baker.make(User, is_superuser=True)
        baker.make(Membership, user=self.admin, site=self.site, role="admin")
        self.sign_in(self.admin)
        self.panel = self.page.locator(":popover-open")

    def test_a_domain(self):
        Domain.objects.create(site=self.site, host="ada.example", is_primary=True)
        Domain.objects.create(site=self.site, host="old.example")
        self.page.goto(self.url(reverse("domain_settings", args=["ada"])))
        # The primary domain goes last.
        for host, effect in (
            ("old.example", "Links to this domain no longer lead to the blog."),
            ("ada.example", "Nobody can open the blog without a domain."),
        ):
            with self.subTest(host):
                self.page.get_by_role("button", name=f"Remove {host}").click()
                expect(self.panel).to_contain_text(effect)
                self.assertTrue(Domain.objects.filter(host=host).exists())

                self.panel.get_by_role("button", name="Remove the domain").click()
                expect(self.page.get_by_text(host)).to_have_count(0)
                self.assertFalse(Domain.objects.filter(host=host).exists())

    def test_a_passkey(self):
        for name in ("Laptop", "Phone"):
            baker.make(Passkey, user=self.admin, label=name)
        self.page.goto(self.url(reverse("ithibati:passkeys")))
        self.page.get_by_role("button", name="Delete Phone").click()
        expect(self.panel).to_contain_text("You can no longer sign in with this passkey.")
        self.assertEqual(Passkey.objects.count(), 2)

        self.panel.get_by_role("button", name="Delete the passkey").click()
        expect(self.page.get_by_role("button", name="Delete Phone")).to_have_count(0)
        self.assertEqual(Passkey.objects.get().label, "Laptop")
