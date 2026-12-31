# SPDX-License-Identifier: AGPL-3.0-or-later
"""The global administration in the studio: accounts and background tasks."""

import re
from unittest import mock
from uuid import uuid4
from zoneinfo import ZoneInfo

from django.db import connection
from django.tasks import TaskResultStatus
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from django_periodic_tasks.models import ScheduledTask
from django_tasks_db.models import DBTaskResult
from ithibati.confirmation import KEY
from ithibati.models import Invitation
from ithibati.testing import sign_in_confirmed
from model_bakery import baker

from chapisho.administration import TASK_TITLES, error_line
from chapisho.invitations import invite, open_invitations
from chapisho.models import Installation, Membership, Post, Site, User
from chapisho.schedules import DEFAULT_SCHEDULES, create_default_schedules
from chapisho.tasks import StaleTaskError
from tests.entries import make_entry
from tests.utils import tasks_of_the_project

ACCOUNTS = "/studio/administration/accounts/"
TASKS = "/studio/administration/tasks/"
FAILURES = "/studio/administration/failures/"
THEMES = "/studio/administration/themes/"


class AdministrationCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.boss = baker.make(User, name="Ada", is_superuser=True, is_staff=True)
        cls.person = baker.make(User, name="Bob")
        cls.site = Site.objects.create(name="Sea", slug="sea")
        Membership.objects.create(user=cls.person, site=cls.site, role=Membership.Role.EDITOR)

    def setUp(self):
        sign_in_confirmed(self.client, self.boss)


class ThemesTest(AdministrationCase):
    def test_the_switch_for_plugins(self):
        self.assertFalse(Installation.present().allows_theme_plugins)
        self.assertNotContains(self.client.get(THEMES), " checked")

        self.assertRedirects(self.client.post(THEMES, {"allows_theme_plugins": "on"}), THEMES)
        self.assertTrue(Installation.present().allows_theme_plugins)
        self.assertContains(self.client.get(THEMES), " checked")

        self.client.post(THEMES)
        self.assertFalse(Installation.present().allows_theme_plugins)
        self.assertEqual(Installation.objects.count(), 1)


class AccessTest(AdministrationCase):
    def pages(self) -> list[tuple[str, str]]:
        schedule = ScheduledTask.objects.earliest("pk")
        account, task = f"{ACCOUNTS}{self.person.pk}/", f"{TASKS}{schedule.pk}/"
        changes = [account, f"{account}delete/", f"{task}run/", f"{task}pause/", f"{task}times/"]
        failures = [
            ("get", FAILURES),
            ("post", f"{FAILURES}delete/"),
            ("post", f"{FAILURES}{uuid4()}/delete/"),
        ]
        themes = [("get", THEMES), ("post", THEMES)]
        pages = [("get", ACCOUNTS), ("get", TASKS), *themes, *failures]
        return [*pages, *(("post", url) for url in changes)]

    def test_only_superadmins_get_in(self):
        sign_in_confirmed(self.client, self.person)
        for method, url in self.pages():
            with self.subTest(url=url):
                self.assertEqual(getattr(self.client, method)(url).status_code, 403)

    def test_it_asks_for_the_passkey(self):
        # A sign-in counts as a confirmation, which ends after some minutes.
        session = self.client.session
        del session[KEY]
        session.save()

        for method, url in self.pages():
            with self.subTest(url=url):
                # The way back has to be a page, which a form is not.
                pages = (ACCOUNTS, TASKS, FAILURES, THEMES)
                page = next(each for each in pages if url.startswith(each))
                self.assertRedirects(
                    getattr(self.client, method)(url),
                    f"/studio/account/confirm/?next={page}",
                    fetch_redirect_response=False,
                )
        self.assertTrue(User.objects.filter(pk=self.person.pk, is_active=True).exists())

    def test_the_sidebar_names_it_for_superadmins_alone(self):
        self.assertContains(self.client.get("/studio/sites/sea/"), "Global administration")
        self.assertContains(self.client.get(ACCOUNTS), "Global administration")
        self.client.force_login(self.person)
        self.assertNotContains(self.client.get("/studio/sites/sea/"), "Global administration")

    def test_it_needs_no_site(self):
        Site.objects.all().delete()
        for url in (ACCOUNTS, TASKS):
            with self.subTest(url=url):
                self.assertContains(self.client.get(url), "Global administration")


class AccountsTest(AdministrationCase):
    def change(self, action: str, user: User | None = None):
        user = user or self.person
        response = self.client.post(f"{ACCOUNTS}{user.pk}/", {"action": action})
        user.refresh_from_db()
        return response

    def test_the_list_names_sites_and_roles(self):
        page = self.client.get(ACCOUNTS)
        for text in ("Ada", "Superadmin", "Bob", "Sea (Editor)", "Never signed in"):
            with self.subTest(text=text):
                self.assertContains(page, text)

    def test_more_accounts_need_no_more_queries(self):
        with CaptureQueriesContext(connection) as few:
            self.client.get(ACCOUNTS)
        for _number in range(3):
            baker.make(Membership, user=baker.make(User), site=self.site, role="author")

        with self.assertNumQueries(len(few)):
            self.client.get(ACCOUNTS)

    def test_a_blocked_account_is_signed_out_and_returns_later(self):
        other = self.client_class()
        other.force_login(self.person)
        with mock.patch("chapisho.administration.close_streams") as close_streams:
            self.assertRedirects(self.change("block"), ACCOUNTS)
        close_streams.assert_called_once_with(user=self.person)
        self.assertFalse(self.person.is_active)
        self.assertEqual(other.get("/studio/sites/sea/").status_code, 302)
        self.assertContains(self.client.get(ACCOUNTS), "Blocked")

        self.change("unblock")
        self.assertTrue(self.person.is_active)
        # The former sessions stay over, such as one on a stolen device.
        self.assertEqual(other.get("/studio/sites/sea/").status_code, 302)
        other.force_login(self.person)
        self.assertEqual(other.get("/studio/sites/sea/").status_code, 200)

    def test_an_account_becomes_a_superadmin_and_loses_it_again(self):
        self.change("promote")
        self.assertTrue(self.person.is_superuser)
        self.change("demote")
        self.assertFalse(self.person.is_superuser)

    def test_who_loses_the_right_to_invite_loses_the_invitations(self):
        other = Site.objects.create(name="Fog", slug="fog")
        for action, prepare in (("block", "unblock"), ("demote", "promote")):
            with self.subTest(action=action):
                self.change(prepare)
                self.change("promote")
                planned, _token = invite(site=other, role="author", invited_by=self.person)
                self.assertIn(planned, open_invitations(other))
                self.change(action)
                self.change("unblock")
                self.change("promote")
                self.assertNotIn(planned, open_invitations(other))

    def test_posts_outlive_their_author(self):
        post = make_entry(Post, site=self.site, author=self.person)
        self.assertRedirects(self.client.post(f"{ACCOUNTS}{self.person.pk}/delete/"), ACCOUNTS)
        self.assertFalse(User.objects.filter(pk=self.person.pk).exists())
        post.refresh_from_db()
        self.assertIsNone(post.author)

    def test_the_invitations_of_a_deleted_account_end(self):
        # A superadmin invites to sites without a role there.
        self.change("promote")
        other = Site.objects.create(name="Fog", slug="fog")
        planned, _token = invite(site=other, role="author", invited_by=self.person)
        self.client.post(f"{ACCOUNTS}{self.person.pk}/delete/")
        self.assertFalse(
            Invitation.objects.all().usable().filter(pk=planned.invitation_id).exists()
        )

    def test_nobody_changes_their_own_account(self):
        # One superadmin remains this way.
        for action in ("block", "demote"):
            with self.subTest(action=action):
                self.assertEqual(self.change(action, self.boss).status_code, 404)
        response = self.client.post(f"{ACCOUNTS}{self.boss.pk}/delete/")
        self.assertEqual(response.status_code, 404)
        self.assertTrue(User.objects.get(pk=self.boss.pk).is_superuser)

    def test_an_unknown_action_changes_nothing(self):
        self.assertEqual(self.change("x").status_code, 400)

    def test_a_change_of_the_rights_renews_the_pages_of_the_blogs(self):
        # The start page links to the accounts of its authors, but not to that of a blocked one.
        make_entry(Post, site=self.site, author=self.person)
        for action in ("block", "unblock", "promote", "demote"):
            with self.subTest(action):
                version = Site.objects.get().pages_version
                self.change(action)
                self.assertNotEqual(Site.objects.get().pages_version, version)


class TasksTest(AdministrationCase):
    def setUp(self):
        super().setUp()
        self.path = "chapisho.tasks.empty_trash"
        self.task = ScheduledTask.objects.get(task_path=self.path)

    def test_every_task_has_a_title(self):
        paths = {task.module_path for task in tasks_of_the_project()}
        self.assertLessEqual({task.module_path for task, _cron in DEFAULT_SCHEDULES}, paths)
        self.assertEqual(paths, {path for path in TASK_TITLES if path.startswith("chapisho.")})

    def test_the_page_names_the_tasks(self):
        page = self.client.get(TASKS)
        self.assertContains(page, "Empty the trash")
        self.assertNotContains(page, self.path)

    def test_a_schedule_without_a_title_shows_its_name(self):
        ScheduledTask.objects.filter(pk=self.task.pk).update(task_path="gone.task", name="Mine")
        self.assertContains(self.client.get(TASKS), "Mine")

    def test_a_paused_task_waits_until_somebody_continues_it(self):
        url = f"{TASKS}{self.task.pk}/pause/"
        self.assertRedirects(self.client.post(url, {"pause": "on"}), TASKS)
        self.task.refresh_from_db()
        self.assertEqual((self.task.enabled, self.task.next_run_at), (False, None))
        self.assertContains(self.client.get(TASKS), "Paused")

        self.client.post(url)
        self.task.refresh_from_db()
        self.assertTrue(self.task.enabled)
        assert self.task.next_run_at is not None
        self.assertGreater(self.task.next_run_at, timezone.now())

    @override_settings(
        TASKS={"default": {"BACKEND": "django_tasks_db.DatabaseBackend", "QUEUES": []}}
    )
    def test_a_task_runs_on_request(self):
        self.assertRedirects(self.client.post(f"{TASKS}{self.task.pk}/run/"), TASKS)
        self.assertEqual(DBTaskResult.objects.get().task_path, self.path)

    def test_a_task_whose_code_is_gone_does_not_break_the_page(self):
        ScheduledTask.objects.filter(pk=self.task.pk).update(task_path="gone.task")
        response = self.client.post(f"{TASKS}{self.task.pk}/run/", follow=True)
        self.assertContains(response, "could not be started")

    def set_times(self, **data):
        response = self.client.post(f"{TASKS}{self.task.pk}/times/", data, follow=True)
        self.task.refresh_from_db()
        return response

    def test_a_task_gets_other_times(self):
        self.assertContains(self.client.get(TASKS), "Daily at 04:10")
        page = self.set_times(rhythm="weekly", weekday="1", time="05:30")
        self.assertEqual(self.task.cron_expression, "30 5 * * 1")
        self.assertContains(page, "Weekly on Monday at 05:30")

        # The former date would bring one more run at the old time.
        zone = ZoneInfo(self.task.timezone)
        assert self.task.next_run_at is not None
        following = self.task.next_run_at.astimezone(zone)
        self.assertEqual((following.weekday(), following.hour, following.minute), (0, 5, 30))

    def test_the_default_times_come_back(self):
        self.assertNotContains(self.client.get(TASKS), 'name="reset"')
        page = self.set_times(rhythm="hourly", minute="5")
        self.assertContains(page, 'name="reset"', count=1)
        self.set_times(reset="on")
        self.assertEqual(self.task.cron_expression, "10 4 * * *")

    def test_unusable_times_change_nothing(self):
        page = self.set_times(rhythm="custom", expression="0 0 31 2 *")
        self.assertContains(page, "no usable cron expression")
        self.assertEqual(self.task.cron_expression, "10 4 * * *")

    def test_a_paused_task_stays_paused_with_other_times(self):
        self.client.post(f"{TASKS}{self.task.pk}/pause/", {"pause": "on"})
        self.set_times(rhythm="hourly", minute="5")
        self.assertEqual((self.task.enabled, self.task.next_run_at), (False, None))

    def test_a_deployment_keeps_the_times(self):
        self.set_times(rhythm="hourly", minute="5")
        create_default_schedules("default")
        self.task.refresh_from_db()
        self.assertEqual(self.task.cron_expression, "5 * * * *")
        self.assertEqual(ScheduledTask.objects.filter(task_path=self.path).count(), 1)


class FailuresTest(AdministrationCase):
    def setUp(self):
        super().setUp()
        self.failure = self.add("ValueError: <sea>")

    def add(self, error: str, status: str = "FAILED") -> DBTaskResult:
        return baker.make(
            DBTaskResult,
            task_path="chapisho.tasks.empty_trash",
            status=TaskResultStatus[status],
            finished_at=timezone.now(),
            args_kwargs={"args": [], "kwargs": {}},
            traceback=f"Traceback\n  line 1\n{error}\n",
        )

    def test_the_page_shows_each_error(self):
        self.add("fine", "SUCCESSFUL")
        page = self.client.get(FAILURES)
        self.assertContains(page, "Empty the trash")
        # Once as a summary, and once in the whole text.
        self.assertContains(page, "ValueError: &lt;sea&gt;", count=2)
        self.assertNotContains(page, "fine")

    def test_many_failures_have_several_pages(self):
        with mock.patch("chapisho.administration.PER_PAGE", 1):
            self.add("KeyError: 1")
            self.assertNotContains(self.client.get(FAILURES), "ValueError")
            self.assertContains(self.client.get(f"{FAILURES}?page=2"), "ValueError")

    def test_the_sidebar_counts_them_for_superadmins(self):
        count = '1<span class="sr-only"> failures</span>'
        for url in ("/studio/sites/sea/", ACCOUNTS, TASKS, FAILURES):
            with self.subTest(url=url):
                self.assertContains(self.client.get(url), count, count=1)

        self.client.force_login(self.person)
        self.assertNotContains(self.client.get("/studio/sites/sea/"), "failures</span>")

    def test_a_deleted_failure_no_longer_counts(self):
        done = self.add("fine", "SUCCESSFUL")
        for result in (self.failure, done):
            url = f"{FAILURES}{result.pk}/delete/"
            self.assertRedirects(self.client.post(url), FAILURES)
        # Only failures go, and a second click on the button does no harm.
        self.assertRedirects(self.client.post(f"{FAILURES}{self.failure.pk}/delete/"), FAILURES)
        self.assertEqual(DBTaskResult.objects.get(), done)
        self.assertContains(self.client.get(FAILURES), "No task has failed")

    def test_all_go_except_those_that_nobody_has_seen(self):
        self.add("KeyError: 1")
        page = self.client.get(FAILURES).content.decode()
        found = re.search(r'name="until" value="([^"]+)"', page)
        assert found is not None
        later = self.add("OSError: 2")

        response = self.client.post(f"{FAILURES}delete/", {"until": found[1]})
        self.assertRedirects(response, FAILURES)
        self.assertEqual(DBTaskResult.objects.get(), later)
        for until in ("", "x"):
            with self.subTest(until=until):
                response = self.client.post(f"{FAILURES}delete/", {"until": until})
                self.assertEqual(response.status_code, 400)

    def test_an_interrupted_task_is_explained(self):
        def interrupted(path: str) -> None:
            DBTaskResult.objects.all().delete()
            result = self.add("", "RUNNING")
            result.task_path = path
            result.save()
            result.set_failed(StaleTaskError("RUNNING for more than 60 minutes"))

        interrupted("chapisho.reactions.read_notifications")
        page = self.client.get(FAILURES)
        text = "Interrupted, probably by a restart. The task runs again by itself."
        self.assertContains(page, text)
        # The whole text keeps the error.
        self.assertContains(page, "StaleTaskError", count=1)

        # Nothing starts this one again.
        interrupted("chapisho.references.load_title")
        page = self.client.get(FAILURES)
        self.assertContains(page, "Interrupted, probably by a restart.")
        self.assertNotContains(page, "runs again")

    def test_the_summary_is_the_line_that_names_the_error(self):
        for path, traceback, expected in (
            # PostgreSQL adds the place in the query below.
            (
                "django.db.utils.DataError",
                "Trace\ndjango.db.utils.DataError: x\nLINE 1\n  ^\n",
                "x",
            ),
            ("builtins.KeyError", "KeyError: 1\n\nThe above\n\nKeyError: 2\n", "2"),
            ("a.StaleTaskError", "The task stayed RUNNING\n", "The task stayed RUNNING"),
            ("", "", ""),
        ):
            with self.subTest(path=path):
                result = DBTaskResult(exception_class_path=path, traceback=traceback)
                self.assertTrue(error_line(result).endswith(expected))
                self.assertNotIn("\n", error_line(result))
