# SPDX-License-Identifier: AGPL-3.0-or-later
"""Writes dumps of the database below BACKUPS_ROOT, which pg_restore reads.

They lie beside the images, so a copy of that one folder holds both.
"""

import os
import subprocess
from datetime import timedelta
from uuid import uuid4

from django.conf import settings
from django.contrib.sessions.models import Session
from django.db import connection
from django.tasks import task
from django.utils import timezone

# How many dumps stay.
KEPT = 7
# A process that was killed leaves one behind.
PARTIAL = ".partial"
PARTIAL_LIFETIME = timedelta(days=1)


class BackupError(Exception):
    """pg_dump wrote no dump, for the reason that it names."""


@task
def write_backup() -> None:
    """Write a dump, then delete all but the newest. After a failure, all of them stay."""

    root = settings.BACKUPS_ROOT
    if root is None:
        return

    # The dumps hold secrets, and a proxy may read the folder around them.
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    delete_interrupted()

    dump = root / f"chapisho-{timezone.now():%Y-%m-%d-%H%M%S}.dump"
    # Two workers may start in the same second, and each deletes its own file at the end.
    partial = dump.with_name(f"{dump.name}.{uuid4().hex}{PARTIAL}")
    try:
        run_pg_dump(partial)
        partial.rename(dump)
    finally:
        partial.unlink(missing_ok=True)

    for old in sorted(root.glob("chapisho-*.dump"))[:-KEPT]:
        old.unlink(missing_ok=True)


def delete_interrupted() -> None:
    limit = (timezone.now() - PARTIAL_LIFETIME).timestamp()
    for path in settings.BACKUPS_ROOT.glob(f"chapisho-*{PARTIAL}"):
        if path.stat().st_mtime < limit:
            path.unlink(missing_ok=True)


def run_pg_dump(path: os.PathLike[str]) -> None:
    # The cache is an unlogged table, which a crash empties anyway.
    # Whoever has a dump could act as somebody whose session it holds.
    sessions = f"--exclude-table-data={Session._meta.db_table}"
    options = ["--format=custom", "--no-unlogged-table-data", sessions]
    # Those of psql, which pg_dump takes too. The password is in `env`, since everybody on a
    # computer can read the arguments of a process.
    (_psql, *arguments), env = connection.client.settings_to_cmd_args_env(
        connection.settings_dict, options
    )

    with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as file:
        done = subprocess.run(
            ["pg_dump", *arguments],
            check=False,
            stdout=file,
            stderr=subprocess.PIPE,
            env={**os.environ, **(env or {})},
        )
    if done.returncode:
        raise BackupError(done.stderr.decode(errors="replace").strip())
