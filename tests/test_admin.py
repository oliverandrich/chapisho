# SPDX-License-Identifier: AGPL-3.0-or-later
from django.conf import settings
from django.contrib import admin
from django.test import TestCase, override_settings
from django.urls import reverse
from ithibati.testing import sign_in_confirmed
from model_bakery import baker
from unfold.admin import ModelAdmin

from chapisho.models import User

ENFORCED = "Content-Security-Policy"
REPORTED = "Content-Security-Policy-Report-Only"


def directives(policy: str) -> dict[str, set[str]]:
    """The sources of each directive in a policy header."""
    parts = [part.split() for part in policy.split(";") if part.strip()]
    return {name: set(sources) for name, *sources in parts}


class AdminSiteTest(TestCase):
    def test_every_model_uses_an_unfold_admin(self):
        # Unfold leaves the forms and lists of any other ModelAdmin unstyled.
        plain = [
            model._meta.label
            for model, model_admin in admin.site._registry.items()
            if not isinstance(model_admin, ModelAdmin)
        ]
        self.assertEqual(plain, [])

    def test_a_visitor_signs_in_with_a_passkey(self):
        response = self.client.get(reverse("admin:index"), follow=True)
        self.assertEqual(response.request["PATH_INFO"], reverse("ithibati:login"))

    def test_a_session_without_confirmation_is_asked_for_one(self):
        self.client.force_login(baker.make(User, is_staff=True, is_superuser=True))
        response = self.client.get(reverse("admin:index"), follow=True)
        self.assertEqual(response.request["PATH_INFO"], reverse("ithibati:confirm"))


class AdminPolicyTest(TestCase):
    def setUp(self):
        sign_in_confirmed(self.client, baker.make(User, is_staff=True, is_superuser=True))

    @override_settings(SECURE_CSP=settings.CONTENT_SECURITY_POLICY, SECURE_CSP_REPORT_ONLY={})
    def test_only_the_admin_allows_what_unfold_needs(self):
        site = directives(self.client.get("/").headers[ENFORCED])
        self.assertEqual(site["script-src"], {"'self'"})
        self.assertEqual(site["style-src"], {"'self'"})

        response = self.client.get(reverse("admin:index"))
        relaxed = directives(response.headers[ENFORCED])
        self.assertEqual(relaxed.pop("script-src"), {"'self'", "'unsafe-eval'"})
        self.assertEqual(relaxed.pop("style-src"), {"'self'", "'unsafe-inline'"})
        # Unfold opens related objects in an <iframe> of the same origin.
        self.assertEqual(relaxed.pop("frame-ancestors"), {"'self'"})
        self.assertNotIn(REPORTED, response.headers)
        # Every other directive stays as strict as on the site.
        del site["script-src"], site["style-src"], site["frame-ancestors"]
        self.assertEqual(relaxed, site)

    @override_settings(SECURE_CSP={}, SECURE_CSP_REPORT_ONLY=settings.CONTENT_SECURITY_POLICY)
    def test_a_reported_policy_stays_reported_in_the_admin(self):
        # DEBUG only reports violations, so the admin must not start to enforce them.
        response = self.client.get(reverse("admin:index"))
        self.assertNotIn(ENFORCED, response.headers)
        self.assertIn("'unsafe-eval'", directives(response.headers[REPORTED])["script-src"])
