# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Unfold admin in Chromium, under the policy production enforces."""

from django.conf import settings
from django.contrib.auth.models import Group
from django.test import override_settings
from django.urls import reverse
from django_periodic_tasks.models import ScheduledTask
from ithibati.testing import sign_in_confirmed
from model_bakery import baker
from playwright.sync_api import expect

from chapisho.models import User
from tests.browser import BrowserTestCase


@override_settings(SECURE_CSP=settings.CONTENT_SECURITY_POLICY, SECURE_CSP_REPORT_ONLY={})
class AdminTest(BrowserTestCase):
    def setUp(self):
        super().setUp()
        self.user = baker.make(User, is_staff=True, is_superuser=True)
        sign_in_confirmed(self.client, self.user)
        session = self.client.cookies[settings.SESSION_COOKIE_NAME].value
        self.context.add_cookies(
            [
                {
                    "name": settings.SESSION_COOKIE_NAME,
                    "value": session,
                    "url": self.live_server_url,
                }
            ]
        )

    def test_the_pages_open_without_policy_violations(self):
        # BrowserTestCase fails the test on a violation or an uncaught error of any page here.
        schedule = baker.make(ScheduledTask, cron_expression="0 3 * * *", timezone="UTC")
        paths = [
            reverse("admin:index"),
            reverse("admin:chapisho_user_changelist"),
            reverse("admin:chapisho_user_change", args=[self.user.pk]),
            reverse("admin:auth_group_change", args=[baker.make(Group).pk]),
            reverse("admin:django_periodic_tasks_scheduledtask_changelist"),
            reverse("admin:django_periodic_tasks_scheduledtask_change", args=[schedule.pk]),
            reverse("admin:django_tasks_database_dbtaskresult_changelist"),
        ]
        for path in paths:
            with self.subTest(path=path):
                response = self.page.goto(self.url(path))
                self.assertTrue(response and response.ok)
                expect(self.page.locator("#unfold-theme-colors")).to_have_count(1)
                # Alpine removes x-cloak once it has evaluated the page's expressions.
                expect(self.page.locator("html")).not_to_have_attribute("x-cloak", "")

    def test_a_change_is_saved(self):
        self.page.goto(self.url(reverse("admin:chapisho_user_change", args=[self.user.pk])))
        self.page.fill("input[name=first_name]", "Ada")
        self.page.click("[name=_save]")
        self.page.wait_for_url(self.url(reverse("admin:chapisho_user_changelist")))
        self.user.refresh_from_db()
        self.assertEqual(self.user.first_name, "Ada")

    def test_a_related_object_opens_in_a_dialog(self):
        # Unfold loads the form of the related object into an <iframe> on the same page.
        self.page.goto(self.url(reverse("admin:chapisho_user_change", args=[self.user.pk])))
        # The link sits in a menu that opens on hover or click; the menu is not under test.
        self.page.evaluate("document.querySelector('#add_id_groups').click()")
        dialog = self.page.frame_locator("iframe")
        dialog.locator("input[name=name]").fill("Editors")
        dialog.locator("[name=_save]").click()
        # The dialog closes and hands the new group to the form below it.
        expect(self.page.locator("select option", has_text="Editors")).to_have_count(1)
        expect(self.page.locator("#modal-content")).to_be_hidden()
