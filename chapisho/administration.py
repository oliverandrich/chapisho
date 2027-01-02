# SPDX-License-Identifier: AGPL-3.0-or-later
"""The global administration: accounts, background tasks and themes of the whole installation."""

from collections.abc import Callable
from functools import wraps
from typing import cast
from uuid import UUID

import structlog
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Prefetch, Value
from django.db.models.functions import Coalesce, Lower, NullIf
from django.http import HttpRequest, HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.dateparse import parse_datetime
from django.utils.timezone import is_naive
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST
from django_periodic_tasks.models import ScheduledTask
from django_pg_sse import close_streams
from django_tasks_db.models import DBTaskResult
from ithibati.confirmation import confirm, confirm_url, is_recent

from chapisho.forms import InstallationForm
from chapisho.invitations import withdraw_of_sender
from chapisho.models import Installation, Membership, User
from chapisho.rhythms import RhythmForm, describe
from chapisho.schedules import DEFAULT_SCHEDULES
from chapisho.tasks import StaleTaskError

logger = structlog.get_logger(__name__)

PER_PAGE = 50

# What the page calls each task, by its path. A test compares them with the tasks of the project.
TASK_TITLES = {
    "chapisho.announcing.announce_links": gettext_lazy("Find links to announce to other sites"),
    "chapisho.announcing.send_mention": gettext_lazy("Send a webmention"),
    "chapisho.avatars.fetch_avatar": gettext_lazy("Load the picture of a person"),
    "chapisho.backups.write_backup": gettext_lazy("Back up the database"),
    "chapisho.crossposting.send_status": gettext_lazy("Share a post on Mastodon"),
    "chapisho.crossposting.share_posts": gettext_lazy("Find posts to share on Mastodon"),
    "chapisho.importing.import_entry": gettext_lazy("Import a post of another blog"),
    "chapisho.mentions.check_mention": gettext_lazy("Check a webmention"),
    "chapisho.page_files.update_pages_of": gettext_lazy("Update the pages of a blog"),
    "chapisho.reactions.collect_reactions": gettext_lazy("Collect reactions from Mastodon"),
    "chapisho.reactions.look_at_status": gettext_lazy("Look for reactions to a post"),
    "chapisho.reactions.read_notifications": gettext_lazy("Read notifications from Mastodon"),
    "chapisho.references.load_title": gettext_lazy("Load the title of a linked page"),
    "chapisho.search.renew_search": gettext_lazy("Rebuild the search of a blog"),
    "chapisho.tasks.empty_trash": gettext_lazy("Empty the trash"),
    "chapisho.tasks.fail_stale_tasks": gettext_lazy("End tasks that got stuck"),
    "chapisho.tasks.fingerprint_images": gettext_lazy("Prepare images to find duplicates"),
    "chapisho.tasks.prune_account_links": gettext_lazy("Delete expired invitations"),
    "chapisho.tasks.prune_cards": gettext_lazy("Delete old preview images"),
    "chapisho.tasks.prune_fetched_images": gettext_lazy("Delete unused images of other sites"),
    "chapisho.tasks.prune_sessions": gettext_lazy("Delete expired sessions"),
    "chapisho.tasks.prune_static_files": gettext_lazy("Delete files of former releases"),
    "chapisho.tasks.prune_stream_events": gettext_lazy("Delete old live updates"),
    "chapisho.tasks.prune_task_results": gettext_lazy("Delete old results of tasks"),
    "chapisho.tasks.prune_themes": gettext_lazy("Delete old versions of uploaded themes"),
    "chapisho.tasks.prune_unchecked_mentions": gettext_lazy("Delete unchecked webmentions"),
    "chapisho.tasks.prune_unwritten_entries": gettext_lazy("Delete empty drafts"),
    "chapisho.tasks.prune_versions": gettext_lazy("Delete old versions from writing"),
    "chapisho.tasks.update_pages": gettext_lazy("Update the pages of all blogs"),
    "pictures.tasks.process_picture_with_django_tasks": gettext_lazy("Scale an image"),
}
# Those with a schedule, and those that one of them starts at each run.
REPEATED = {
    *(task.module_path for task, _cron in DEFAULT_SCHEDULES),
    "chapisho.page_files.update_pages_of",
    "chapisho.reactions.look_at_status",
    "chapisho.reactions.read_notifications",
}

# What a person should know before they choose a slower rhythm.
TASK_HINTS = {
    "chapisho.backups.write_backup": gettext_lazy(
        "Writes a dump beside the images and keeps the last seven. Copy both to another computer."
    ),
    "chapisho.crossposting.share_posts": gettext_lazy(
        "Shares planned posts on Mastodon. A slower rhythm delays them."
    ),
    "chapisho.reactions.collect_reactions": gettext_lazy(
        "Replies and likes from Mastodon appear only after a run."
    ),
    "chapisho.tasks.update_pages": gettext_lazy(
        "If Caddy serves the pages from files, planned posts appear only after a run."
    ),
}


def administration_view(page: str) -> Callable:
    """For superadmins with a recent confirmation, which each request renews, as Django's admin did.

    `page` names the page that the way over the confirmation leads back to, since a form has none.
    """

    def decorator(view: Callable[..., HttpResponse]) -> Callable[..., HttpResponse]:
        @login_required
        @never_cache
        @wraps(view)
        def wrapper(request: HttpRequest, *args, **kwargs) -> HttpResponse:
            if not cast(User, request.user).is_superuser:
                raise PermissionDenied
            if not is_recent(request):
                return redirect(confirm_url(reverse(page)))

            confirm(request)
            return view(request, *args, **kwargs)

        return wrapper

    return decorator


@administration_view("accounts")
def accounts(request: HttpRequest) -> HttpResponse:
    memberships = Membership.objects.select_related("site").order_by(Lower("site__name"))
    shown_name = Coalesce(NullIf("name", Value("")), User.USERNAME_FIELD)
    users = User.objects.order_by(Lower(shown_name), User.USERNAME_FIELD)
    context = {"accounts": users.prefetch_related(Prefetch("memberships", memberships))}
    return render(request, "studio/accounts.html", context)


def lock_other(request: HttpRequest, pk: int) -> User:
    """The account to change. Nobody changes their own, so one superadmin always remains."""

    superadmins = User.objects.filter(is_superuser=True, is_active=True).order_by("pk")
    # Locked, or two superadmins could take the right from each other at the same moment.
    if request.user not in superadmins.select_for_update():
        raise PermissionDenied
    others = User.objects.exclude(pk=request.user.pk)
    return get_object_or_404(others.select_for_update(), pk=pk)


@administration_view("accounts")
@require_POST
@transaction.atomic
def change_account(request: HttpRequest, pk: int) -> HttpResponse:
    user = lock_other(request, pk)
    match request.POST.get("action"):
        case "block":
            user.is_active = False
            # Changes the hash that each session carries, so none returns with "unblock".
            user.set_unusable_password()
            text = _("%(name)s is blocked.")
        case "unblock":
            user.is_active = True
            text = _("%(name)s can sign in again.")
        case "promote":
            user.is_superuser = True
            text = _("%(name)s is a superadmin now.")
        case "demote":
            user.is_superuser = False
            text = _("%(name)s is no superadmin any more.")
        case _:
            return HttpResponseBadRequest()

    # ithibati sets both for the first account.
    user.is_staff = user.is_superuser
    user.save(update_fields=["is_active", "is_staff", "is_superuser", "password"])
    withdraw_of_sender(user)
    if not user.is_active:
        close_streams(user=user)

    messages.success(request, text % {"name": user.unique_name})
    return redirect("accounts")


@administration_view("accounts")
@require_POST
@transaction.atomic
def delete_account(request: HttpRequest, pk: int) -> HttpResponse:
    user = lock_other(request, pk)
    name = user.unique_name
    close_streams(user=user)
    user.delete()

    messages.success(request, _("The account of %(name)s is deleted.") % {"name": name})
    return redirect("accounts")


def task_title(path: str, fallback: str = "") -> str:
    return str(TASK_TITLES.get(path, fallback or path))


def failure_text(result: DBTaskResult) -> str:
    """What went wrong, for the list. The whole traceback stands below it."""

    if result.exception_class_path != f"{StaleTaskError.__module__}.{StaleTaskError.__name__}":
        return error_line(result)
    if result.task_path in REPEATED:
        return _("Interrupted, probably by a restart. The task runs again by itself.")
    return _("Interrupted, probably by a restart.")


def error_line(result: DBTaskResult) -> str:
    """The line of the traceback that names the error. A message may have several lines."""

    lines = result.traceback.strip().splitlines() or [""]
    # Python leaves the module out for its own errors.
    name = result.exception_class_path.removeprefix("builtins.")
    named = [line for line in lines if name and line.startswith(name)]
    return (named or lines)[-1]


def default_cron(schedule: ScheduledTask) -> str | None:
    """The expression from schedules.py, or nothing for a schedule that somebody added."""

    defaults = {task.module_path: cron for task, cron in DEFAULT_SCHEDULES}
    return defaults.get(schedule.task_path)


@administration_view("background_tasks")
def background_tasks(request: HttpRequest) -> HttpResponse:
    rows = []
    for schedule in ScheduledTask.objects.all():
        cron, default = schedule.cron_expression, default_cron(schedule)
        rows.append(
            {
                "title": task_title(schedule.task_path, schedule.name),
                "schedule": schedule,
                "rhythm": describe(cron),
                "form": RhythmForm(initial=RhythmForm.values(cron), auto_id=f"{schedule.pk}-%s"),
                "default": describe(default) if default else "",
                "is_changed": default is not None and cron != default,
                "hint": TASK_HINTS.get(schedule.task_path, ""),
            }
        )
    context = {"rows": sorted(rows, key=lambda row: str(row["title"]).casefold())}
    return render(request, "studio/background_tasks.html", context)


@administration_view("background_tasks")
@require_POST
def run_task(request: HttpRequest, pk: int) -> HttpResponse:
    schedule = get_object_or_404(ScheduledTask, pk=pk)
    title = {"title": task_title(schedule.task_path, schedule.name)}
    try:
        with transaction.atomic():
            schedule.enqueue_now()
    except Exception:
        # Such as a schedule whose task a release removed.
        logger.exception("task not enqueued", task=schedule.task_path)
        messages.error(request, _("“%(title)s” could not be started.") % title)
    else:
        messages.success(request, _("“%(title)s” starts in a moment.") % title)
    return redirect("background_tasks")


@administration_view("background_tasks")
@require_POST
@transaction.atomic
def pause_task(request: HttpRequest, pk: int) -> HttpResponse:
    # Locked, since the scheduler changes the same row.
    schedule = get_object_or_404(ScheduledTask.objects.select_for_update(), pk=pk)
    schedule.enabled = "pause" not in request.POST
    # save() clears the next run or computes it.
    schedule.save(update_fields=["enabled"])

    text = _("“%(title)s” runs again.") if schedule.enabled else _("“%(title)s” is paused.")
    messages.success(request, text % {"title": task_title(schedule.task_path, schedule.name)})
    return redirect("background_tasks")


@administration_view("background_tasks")
@require_POST
@transaction.atomic
def change_times(request: HttpRequest, pk: int) -> HttpResponse:
    schedule = get_object_or_404(ScheduledTask.objects.select_for_update(), pk=pk)
    cron = default_cron(schedule) if "reset" in request.POST else None
    if cron is None:
        form = RhythmForm(request.POST)
        if not form.is_valid():
            for error in form.errors.values():
                messages.error(request, error.as_data()[0].messages[0])
            return redirect("background_tasks")
        cron = form.cleaned_data["cron"]

    schedule.cron_expression = cron
    # save() computes it from the new expression, unless the task is paused.
    schedule.next_run_at = None
    schedule.save(update_fields=["cron_expression", "next_run_at"])

    text = _("“%(title)s” has other times now.")
    messages.success(request, text % {"title": task_title(schedule.task_path, schedule.name)})
    return redirect("background_tasks")


@administration_view("task_failures")
def task_failures(request: HttpRequest) -> HttpResponse:
    found = DBTaskResult.objects.all().failed().order_by("-finished_at", "pk")
    page = Paginator(found, PER_PAGE).get_page(request.GET.get("page"))
    newest = found.first()
    context = {
        "page": page,
        "rows": [(task_title(each.task_path), each, failure_text(each)) for each in page],
        "until": newest.finished_at.isoformat() if newest and newest.finished_at else "",
    }
    return render(request, "studio/task_failures.html", context)


@administration_view("task_failures")
@require_POST
def delete_failure(request: HttpRequest, pk: UUID) -> HttpResponse:
    DBTaskResult.objects.all().failed().filter(pk=pk).delete()
    return redirect("task_failures")


@administration_view("task_failures")
@require_POST
def delete_failures(request: HttpRequest) -> HttpResponse:
    """Deletes all up to the newest one on the page. Nobody has seen a later one yet."""

    try:
        until = parse_datetime(request.POST.get("until", ""))
    except ValueError:
        until = None
    if until is None or is_naive(until):
        return HttpResponseBadRequest()

    DBTaskResult.objects.all().failed().filter(finished_at__lte=until).delete()
    return redirect("task_failures")


@administration_view("theme_code")
def theme_code(request: HttpRequest) -> HttpResponse:
    present = Installation.present()

    if request.method == "POST":
        InstallationForm(request.POST, instance=present).save()
        return redirect("theme_code")

    context = {"form": InstallationForm(instance=present)}
    return render(request, "studio/theme_code.html", context)
