# SPDX-License-Identifier: AGPL-3.0-or-later
"""The global administration, in Chromium."""

from django.utils import timezone
from django_periodic_tasks.models import ScheduledTask
from django_tasks_db.models import DBTaskResult
from model_bakery import baker
from playwright.sync_api import expect

from chapisho.models import Installation, Site, User
from chapisho.schedules import create_default_schedules
from tests.browser import PasskeyBrowserTestCase


class AdministrationTest(PasskeyBrowserTestCase):
    def setUp(self):
        super().setUp()
        Site.objects.create(name="Sea", slug="sea")
        self.person = baker.make(User, name="Bob")
        self.boss = baker.make(User, name="Ada", is_superuser=True, is_staff=True)

    def test_a_superadmin_blocks_and_deletes_an_account(self):
        page = self.page
        self.sign_in(self.boss)
        page.goto(self.url("/studio/sites/sea/"))
        page.get_by_role("link", name="Accounts").click()
        expect(page.get_by_role("heading", name="Accounts")).to_be_visible()

        page.get_by_role("button", name="Change the account of Bob").click()
        page.get_by_role("button", name="Block the account").click()
        expect(page.get_by_role("listitem").filter(has_text="Bob")).to_contain_text("Blocked")
        expect(page.get_by_role("link", name="Accounts")).to_have_attribute("aria-current", "page")

        page.get_by_role("button", name="Delete the account of Bob").click()
        page.get_by_role("button", name="Delete the account", exact=True).click()
        expect(page.get_by_text("is deleted")).to_be_visible()
        self.assertFalse(User.objects.filter(pk=self.person.pk).exists())

    def test_a_superadmin_pauses_and_runs_a_task(self):
        # The flush after the former test took the rows that `migrate` created.
        create_default_schedules("default")
        page = self.page
        self.sign_in(self.boss)
        page.goto(self.url("/studio/administration/tasks/"))

        page.get_by_role("button", name="Pause “Empty the trash”").click()
        expect(page.get_by_role("button", name="Continue “Empty the trash”")).to_be_visible()
        task = ScheduledTask.objects.get(task_path="chapisho.tasks.empty_trash")
        self.assertFalse(task.enabled)

        page.get_by_role("button", name="Change the times of “Empty the trash”").click()
        page.get_by_label("Rhythm").locator("visible=true").select_option("weekly")
        expect(page.get_by_label("Minute of the hour").locator("visible=true")).to_have_count(0)
        page.get_by_label("Day", exact=True).locator("visible=true").select_option("Sunday")
        page.get_by_label("Time", exact=True).locator("visible=true").fill("05:30")
        page.get_by_role("button", name="Save the times").click()
        expect(page.get_by_text("Weekly on Sunday at 05:30")).to_be_visible()
        # The form covers no button of the row.
        page.get_by_role("button", name="Run “Empty the trash” now").click()
        expect(page.get_by_text("starts in a moment")).to_be_visible()

    def test_a_superadmin_admits_plugins_of_themes(self):
        page = self.page
        self.sign_in(self.boss)
        page.goto(self.url("/studio/administration/accounts/"))
        page.get_by_role("link", name="Themes").click()

        switch = page.get_by_role("checkbox", name="Themes may bring plugins")
        for is_on in (True, False):
            with page.expect_response(lambda found: found.request.method == "POST"):
                switch.set_checked(is_on)
            page.reload()
            expect(switch).to_be_checked(checked=is_on)
            self.assertEqual(Installation.present().allows_theme_plugins, is_on)

    def test_a_superadmin_reads_and_deletes_failures(self):
        for error in ("ValueError: sea", "KeyError: 'fog'"):
            baker.make(
                DBTaskResult,
                task_path="chapisho.tasks.empty_trash",
                status="FAILED",
                finished_at=timezone.now(),
                args_kwargs={"args": [], "kwargs": {}},
                traceback=f"Traceback\n  line 1\n{error}\n",
            )
        page = self.page
        self.sign_in(self.boss)
        page.goto(self.url("/studio/sites/sea/"))
        tasks = page.get_by_role("link", name="Background tasks")
        expect(tasks).to_contain_text("2")
        tasks.click()
        page.get_by_role("link", name="Failures", exact=True).click()

        row = page.get_by_role("listitem").filter(has_text="ValueError").last
        row.locator("summary").click()
        expect(row.get_by_text("line 1")).to_be_visible()
        row.get_by_role("button", name="Delete the failure").click()
        expect(page.get_by_text("ValueError")).to_have_count(0)
        expect(tasks).to_contain_text("1")

        page.get_by_role("button", name="Delete all").click()
        page.get_by_role("button", name="Delete all failures").click()
        expect(page.get_by_text("No task has failed")).to_be_visible()
        expect(tasks).to_have_text("Background tasks")
