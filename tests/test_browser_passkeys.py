# SPDX-License-Identifier: AGPL-3.0-or-later
"""Passkey flows in Chromium with a virtual authenticator."""

import io

from django.core.management import call_command
from ithibati.models import RecoveryCode
from model_bakery import baker
from playwright.sync_api import expect

from tests.browser import PasskeyBrowserTestCase
from chapisho.models import User


class PasskeyTest(PasskeyBrowserTestCase):
    def test_claim_register_and_sign_in_again(self):
        out = io.StringIO()
        call_command("claim", stdout=out)
        self.page.goto(out.getvalue().strip())

        email = User.USERNAME_FIELD == "email"
        self.page.fill("#username", "chief@example.org" if email else "chief")
        self.page.click("[data-passkey-form] button")
        self.page.wait_for_selector("[data-registered]:not([hidden])")
        self.assertEqual(self.page.locator("[data-recovery-codes] li").count(), 12)
        # Continue stays locked until the codes are copied or saved another way.
        self.assertEqual(self.page.get_attribute("[data-continue]", "aria-disabled"), "true")

        self.page.click("[data-codes-saved] button")
        self.page.click("[data-continue]")
        self.page.wait_for_url(self.url("/studio/"))
        user = self.logged_in_user()
        self.assertTrue(user.is_superuser)

        self.context.clear_cookies()

        # Autofill offers the new passkey, and the authenticator confirms it at once.
        self.page.goto(self.url("/studio/login/"))
        self.page.wait_for_url(self.url("/studio/"))
        self.assertEqual(self.logged_in_user(), user)

    def test_a_passkey_sign_in_opens_the_administration(self):
        # A passkey sign-in counts as the confirmation the admin asks for.
        self.holds_passkey_of(baker.make(User, is_staff=True, is_superuser=True))
        self.page.goto(self.url("/studio/login/?next=/studio/administration/accounts/"))
        self.page.wait_for_url(self.url("/studio/administration/accounts/"))
        self.assertIn("Accounts", self.page.title())

    def test_the_sign_in_button_is_dimmed_until_the_autofill_options_arrive(self):
        held = []
        self.page.route("**/studio/auth/authentication/options/", held.append)
        with self.page.expect_request("**/studio/auth/authentication/options/"):
            self.page.goto(self.url("/studio/login/"))

        button = self.page.locator("[data-passkey-button]")
        expect(button).to_be_disabled()
        expect(button).to_have_css("opacity", "0.5")

        held[0].continue_()
        expect(button).to_be_enabled(timeout=2_000)
        expect(button).to_have_css("opacity", "1")

    def test_the_recovery_link_keeps_the_page_to_return_to(self):
        code = RecoveryCode.replace_for(baker.make(User))[0]
        self.page.goto(self.url("/studio/login/?next=/studio/account/passkeys/"))
        self.page.click("a[href^='/studio/recover/']")
        self.page.fill("input[name=code]", code)
        self.page.click("form button")
        self.page.wait_for_url(self.url("/studio/account/passkeys/"))
