# SPDX-License-Identifier: AGPL-3.0-or-later
from test_plus.test import TestCase


class SmokeTest(TestCase):
    def test_the_administration_leads_to_the_passkey_sign_in(self):
        response = self.get("accounts")
        self.assertRedirects(
            response,
            "/studio/login/?next=/studio/administration/accounts/",
            fetch_redirect_response=False,
        )
