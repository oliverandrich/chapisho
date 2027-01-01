# SPDX-License-Identifier: AGPL-3.0-or-later
"""The nightly dump of the database, which pg_restore has to be able to read."""

import os
import re
import subprocess
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

import psycopg
from django.conf import settings
from django.contrib.sessions.backends.db import SessionStore
from django.db import connection
from django.db.backends.postgresql.client import DatabaseClient
from django.test import SimpleTestCase, TransactionTestCase, override_settings
from django.utils import timezone
from psycopg.conninfo import make_conninfo

from chapisho import backups
from chapisho.models import Post, Site
from tests.entries import make_entry


class BackupCase(SimpleTestCase):
    databases = {"default"}  # noqa: RUF012

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name) / "backups"
        self.enterContext(override_settings(BACKUPS_ROOT=self.root))

    def names(self) -> list[str]:
        return sorted(path.name for path in self.root.iterdir())


class WriteTest(BackupCase):
    def test_nothing_happens_without_a_folder(self):
        with (
            override_settings(BACKUPS_ROOT=None),
            mock.patch.object(backups.subprocess, "run") as run,
        ):
            backups.write_backup.call()

        run.assert_not_called()

    def test_only_the_user_of_the_app_can_read_a_dump(self):
        backups.write_backup.call()

        (dump,) = self.root.iterdir()
        self.assertEqual(dump.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.root.stat().st_mode & 0o777, 0o700)

    def test_the_last_seven_stay(self):
        self.root.mkdir()
        former = [f"chapisho-2026-01-{day:02}-023000.dump" for day in range(1, 10)]
        for name in ("notes.txt", *former):
            (self.root / name).touch()

        backups.write_backup.call()

        names = self.names()
        self.assertEqual(names[:-2], former[-6:])
        # Somebody else put it there.
        self.assertEqual(names[-1], "notes.txt")

    def test_a_failure_deletes_no_dump_and_names_the_reason(self):
        self.root.mkdir()
        former = [f"chapisho-2026-01-{day:02}-023000.dump" for day in range(1, 10)]
        for name in former:
            (self.root / name).touch()

        missing = {**connection.settings_dict, "NAME": "chapisho_missing"}
        with (
            mock.patch.object(connection, "settings_dict", missing),
            self.assertRaisesMessage(backups.BackupError, 'database "chapisho_missing" does not'),
        ):
            backups.write_backup.call()

        self.assertEqual(self.names(), former)

    def test_the_rest_of_an_interrupted_dump_goes_after_a_day(self):
        self.root.mkdir()
        old, new = (self.root / f"chapisho-{name}.dump.partial" for name in ("old", "new"))
        for path in (old, new):
            path.touch()
        before = (timezone.now() - timedelta(days=2)).timestamp()
        os.utime(old, (before, before))

        backups.write_backup.call()

        self.assertFalse(old.exists())
        self.assertTrue(new.exists())

    def test_two_dumps_in_one_second_do_not_disturb_each_other(self):
        run_pg_dump = backups.run_pg_dump

        def start_another(path: Path) -> None:
            run_pg_dump(path)
            with mock.patch.object(backups, "run_pg_dump", run_pg_dump):
                backups.write_backup.call()

        now = timezone.now()
        with (
            mock.patch.object(backups.timezone, "now", return_value=now),
            mock.patch.object(backups, "run_pg_dump", start_another),
        ):
            backups.write_backup.call()

        self.assertEqual(self.names(), [f"chapisho-{now:%Y-%m-%d-%H%M%S}.dump"])

    def test_the_password_is_no_argument(self):
        known = {**connection.settings_dict, "PASSWORD": "harbour", "HOST": "db.example"}
        done = subprocess.CompletedProcess([], 0, stderr=b"")
        with (
            mock.patch.object(connection, "settings_dict", known),
            mock.patch.object(backups.subprocess, "run", return_value=done) as run,
        ):
            backups.write_backup.call()

        self.assertNotIn("harbour", " ".join(run.call_args.args[0]))
        self.assertEqual(run.call_args.kwargs["env"]["PGPASSWORD"], "harbour")


class RestoreTest(BackupCase, TransactionTestCase):
    def setUp(self):
        super().setUp()
        self.restored = f"{connection.settings_dict['NAME']}_restored"
        self.execute(f'DROP DATABASE IF EXISTS "{self.restored}"')
        self.execute(f'CREATE DATABASE "{self.restored}"')
        self.addCleanup(self.execute, f'DROP DATABASE "{self.restored}"')

    def execute(self, statement: str) -> None:
        with connection.cursor() as cursor:
            cursor.execute(statement)

    def test_a_restored_dump_holds_everything(self):
        site = Site.objects.create(name="Ada", slug="ada")
        post = make_entry(Post, site=site, title="Grüße vom Meer")
        SessionStore().create()

        backups.write_backup.call()
        (dump,) = self.root.iterdir()
        target = {**connection.settings_dict, "NAME": self.restored}
        (_psql, *arguments), env = DatabaseClient.settings_to_cmd_args_env(target, ["-d"])
        command = ["pg_restore", "--no-owner", "--exit-on-error", *arguments, str(dump)]
        subprocess.run(command, check=True, env={**os.environ, **(env or {})})

        parameters = connection.get_connection_params()
        names = ("user", "password", "host", "port")
        known = {name: parameters[name] for name in names if name in parameters}
        with psycopg.connect(make_conninfo(dbname=self.restored, **known)) as restored:
            title = restored.execute("SELECT title FROM chapisho_post WHERE id = %s", [post.pk])
            self.assertEqual(title.fetchall(), [("Grüße vom Meer",)])

            # The next row must not get a number that exists.
            number = "SELECT nextval(pg_get_serial_sequence('chapisho_site', 'id')) > %s"
            self.assertEqual(restored.execute(number, [site.pk]).fetchall(), [(True,)])

            extension = restored.execute("SELECT 1 FROM pg_extension WHERE extname = 'pg_trgm'")
            self.assertEqual(extension.fetchall(), [(1,)])

            # Whoever has the dump could use them to act as somebody who is signed in.
            sessions = restored.execute("SELECT count(*) FROM django_session")
            self.assertEqual(sessions.fetchall(), [(0,)])

            count = "SELECT count(*) FROM django_migrations"
            applied = restored.execute(count).fetchall()
        with connection.cursor() as cursor:
            cursor.execute(count)
            self.assertEqual(applied, cursor.fetchall())


class ImageTest(SimpleTestCase):
    def test_the_image_writes_dumps_beside_the_files_that_caddy_serves(self):
        dockerfile = (settings.BASE_DIR / "docker/Dockerfile").read_text()
        self.assertIn("BACKUPS_ROOT=/data/backups", dockerfile)

    def test_caddy_serves_nothing_but_images_from_the_folder_around_them(self):
        labels = (settings.BASE_DIR / "docker/compose-complete.yaml").read_text()
        whole = re.findall(r'^ +caddy_1\.(\S+): "?(?:\* )?/chapisho"?$', labels, re.MULTILINE)

        self.assertEqual(whole, ["@media.file.root", "6_handle.root"])
        self.assertIn("caddy_1.@media.path: /media/*\n", labels)
