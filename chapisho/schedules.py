# SPDX-License-Identifier: AGPL-3.0-or-later
"""The default schedules of the project's tasks. `migrate` creates any that are missing.

They are database schedules, so administration.py can pause them and change their times.
django-periodic-tasks enables code-defined schedules again at each start.
A deleted schedule returns with the next `migrate`; disable it instead.
"""

from django.apps import apps as global_apps
from django.apps.registry import Apps
from django.conf import settings
from django.db import router
from django.db.models import Q
from django_periodic_tasks.cron import compute_next_run_at
from django_periodic_tasks.models import ScheduledTask

from chapisho import announcing, backups, crossposting, reactions, tasks

# Each task and its cron expression, in TIME_ZONE.
DEFAULT_SCHEDULES = [
    (backups.write_backup, "30 2 * * *"),
    (tasks.prune_task_results, "0 3 * * *"),
    (tasks.fail_stale_tasks, "*/15 * * * *"),
    (tasks.update_pages, "* * * * *"),
    (tasks.prune_stream_events, "17 * * * *"),
    (tasks.prune_account_links, "41 * * * *"),
    (tasks.prune_unwritten_entries, "0 4 * * *"),
    (tasks.empty_trash, "10 4 * * *"),
    (tasks.prune_versions, "15 4 * * *"),
    (announcing.announce_links, "*/5 * * * *"),
    (crossposting.share_posts, "* * * * *"),
    (reactions.collect_reactions, "*/5 * * * *"),
    (tasks.prune_sessions, "25 4 * * *"),
    (tasks.prune_unchecked_mentions, "20 4 * * *"),
    (tasks.prune_cards, "40 4 * * *"),
    (tasks.prune_fetched_images, "45 4 * * *"),
    (tasks.prune_static_files, "50 4 * * *"),
    (tasks.prune_themes, "55 4 * * *"),
    (tasks.fingerprint_images, "29 * * * *"),
]


def create_default_schedules(
    using: str, apps: Apps = global_apps, **_signal_kwargs: object
) -> None:
    """Create each default schedule unless its task has one. A post_migrate receiver.

    `apps` holds the migrated state, so the model matches the table. A historical model
    skips ScheduledTask.save(), so next_run_at is computed here.
    """

    if not router.allow_migrate_model(using, ScheduledTask):
        return

    # `migrate django_periodic_tasks zero` leaves no model in the migrated state.
    try:
        model = apps.get_model(ScheduledTask._meta.label)
    except LookupError:
        return

    objects = model._default_manager.using(using)
    for task, cron_expression in DEFAULT_SCHEDULES:
        task_path = task.module_path

        # Any schedule of the task counts, so a renamed or a second schedule adds no default.
        # The name is unique, and a schedule of another task may hold it.
        if objects.filter(Q(task_path=task_path) | Q(name=task_path)).exists():
            continue

        objects.create(
            name=task_path,
            task_path=task_path,
            cron_expression=cron_expression,
            timezone=settings.TIME_ZONE,
            source=ScheduledTask.Source.DATABASE,
            next_run_at=compute_next_run_at(cron_expression, settings.TIME_ZONE),
        )
