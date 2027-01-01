# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tasks of the project. schedules.py holds their default schedules."""

from datetime import timedelta

import structlog
from django.conf import settings
from django.core.management import call_command
from django.db import transaction
from django.tasks import DEFAULT_TASK_BACKEND_ALIAS, TaskResultStatus, task, task_backends
from django.utils import timezone
from django_tasks_db import DatabaseBackend
from django_tasks_db.models import DBTaskResult
from ithibati.models import AddressRequest, Invitation
from reversion.models import Revision

from chapisho import cards, images, media, page_files, site_themes
from chapisho.mentions import check_mention
from chapisho.models import (
    EntryVersion,
    HourlyCount,
    Image,
    Mention,
    Page,
    Post,
    Site,
    Trashable,
)

logger = structlog.get_logger(__name__)


class StaleTaskError(Exception):
    """A task stayed RUNNING longer than TASKS_STALE_AFTER_MINUTES."""


def uses_database_backend() -> bool:
    """django-tasks-db's commands and models serve only its own backend."""

    return isinstance(task_backends[DEFAULT_TASK_BACKEND_ALIAS], DatabaseBackend)


@task
def prune_task_results() -> None:
    """Delete finished task results older than two weeks from every queue."""

    if uses_database_backend():
        call_command("prune_db_task_results", queue_name="*", min_age_days=14, verbosity=0)


@task
def fail_stale_tasks() -> None:
    """Mark tasks FAILED that are RUNNING longer than settings.TASKS_STALE_AFTER_MINUTES.

    A worker killed during a task leaves its row RUNNING. django-tasks-db never resumes it.
    This task does not requeue it either.
    A task that is still alive overwrites FAILED when it ends.
    """

    if not uses_database_backend():
        return

    limit = settings.TASKS_STALE_AFTER_MINUTES
    stale = DBTaskResult.objects.filter(
        backend_name=DEFAULT_TASK_BACKEND_ALIAS,
        status=TaskResultStatus.RUNNING,
        started_at__lt=timezone.now() - timedelta(minutes=limit),
    )

    # The row locks keep a worker from saving its result between the read and set_failed().
    with transaction.atomic():
        rows = list(stale.select_for_update(skip_locked=True))
        for row in rows:
            row.set_failed(StaleTaskError(f"RUNNING for more than {limit} minutes"))

    for row in rows:
        logger.warning("stale_task_failed", task_id=str(row.id), task_path=row.task_path)


@task
def update_pages() -> None:
    """Bring the files of the finished pages up to date, such as for a post that is due."""

    if settings.PAGES_ROOT:
        page_files.update_all()


@task
def prune_static_files() -> None:
    """Delete the static files of former releases, which no page names any more."""

    if settings.PAGES_ROOT:
        page_files.prune_static()


@task
def prune_stream_events() -> None:
    """Delete server-sent events older than PG_SSE["RETENTION_HOURS"], the reach of replay."""

    call_command("prune_stream_events", verbosity=0)


@task
def prune_sessions() -> None:
    """Delete expired sessions. Each visit of the login page adds one."""

    call_command("clearsessions", verbosity=0)


@task
def prune_account_links() -> None:
    """Delete invitations nobody accepted in time and address requests nobody confirmed."""

    Invitation.objects.all().expired().delete()
    AddressRequest.objects.all().expired().delete()


@task
def prune_unwritten_entries() -> None:
    """Delete posts and pages that somebody opened in the editor and left empty.

    An open tab may still hold the first text of one, so they stay for a month.
    """

    limit = timezone.now() - timedelta(days=30)
    for model in (Post, Page):
        model.objects.filter(draft__revision=0, created_at__lt=limit).delete()


@task
def empty_trash() -> None:
    """Delete what lay in the trash for Trashable.TRASH_DAYS."""

    limit = timezone.now() - timedelta(days=Trashable.TRASH_DAYS)
    for model in (Post, Page):
        model.everything.filter(trashed_at__lt=limit).delete()

    for site in Site.objects.filter(images__trashed_at__lt=limit).distinct():
        media.delete_trashed(site, limit)


@task
def prune_versions() -> None:
    """Delete the versions from writing after EntryVersion.EXPIRY_DAYS. Published ones stay."""

    limit = timezone.now() - timedelta(days=EntryVersion.EXPIRY_DAYS)
    reason = EntryVersion.Reason.WRITING
    Revision.objects.filter(
        entry_version__reason=reason, entry_version__recorded_at__lt=limit
    ).delete()


@task
def prune_unchecked_mentions() -> None:
    """Delete webmentions whose first check never ended, such as after a crash of the worker.

    Checked ones whose later check was lost get another one, since their page may be gone.
    """

    limit = timezone.now() - timedelta(days=1)
    Mention.objects.filter(status=Mention.Status.NEW, received_at__lt=limit).delete()
    HourlyCount.objects.filter(hour__lt=limit).delete()

    limit = timezone.now() - timedelta(hours=6)
    lost = Mention.objects.all().outside_trash().filter(requested_at__lt=limit)
    for pk in lost.values_list("pk", flat=True):
        check_mention.enqueue(pk)


@task
def prune_cards() -> None:
    """Delete images for shared links after a month. A request for one draws it again."""

    cards.delete_older(limit=timezone.now() - timedelta(days=30))


@task
def prune_fetched_images() -> None:
    """Delete images from other sites that no block shows any more. Nobody else could."""

    for site in Site.objects.filter(images__is_fetched=True).distinct():
        media.prune_fetched(site)


@task
def prune_themes() -> None:
    """Delete the versions of uploaded themes that no site has any more."""

    site_themes.prune()


@task
def fingerprint_images() -> None:
    """Give older images the fingerprint that new ones get at once, a part of them each time."""

    for image in Image.objects.filter(fingerprint="").order_by("pk")[:500]:
        try:
            with image.file.open() as file:
                found = images.fingerprint(file)
        except FileNotFoundError:
            found = "-"
        Image.objects.filter(pk=image.pk).update(fingerprint=found)
