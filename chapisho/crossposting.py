# SPDX-License-Identifier: AGPL-3.0-or-later
"""Shares the posts of a blog on Mastodon.

A MastodonStatus names what the server still has to learn, and `due_at` says when. The form of the
editor plans it at once, and a schedule finds planned posts, repetitions and deleted posts.
"""

import mimetypes
import time
from collections.abc import Iterable
from datetime import timedelta
from functools import partial
from hashlib import sha256
from http import HTTPStatus
from typing import Any
from urllib.parse import urlencode
from uuid import uuid4

import structlog
from django.db import transaction
from django.db.models import F
from django.tasks import task
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from chapisho import encryption
from chapisho.blog import entry_path
from chapisho.mastodon import MastodonError, call, text_of
from chapisho.models import Image, MastodonAccount, MastodonStatus, Post
from chapisho.page_cache import dropping_entries
from chapisho.social_posts import safe_address
from chapisho.status_text import StatusText, compose
from chapisho.studio import blog_url

logger = structlog.get_logger(__name__)
Problem = MastodonStatus.Problem

# Before each repetition. Mastodon knows the key of a status for an hour, so all of them together
# are shorter.
WAITS = tuple(timedelta(minutes=minutes) for minutes in (1, 5, 15, 30))
# In one run of the schedule.
MAX_STATUSES = 50
UPLOAD_SECONDS = 60
# How many of the newest statuses may be the one whose answer got lost.
MAX_ADOPTED = 40
# How long the request for a new status may take.
ON_ITS_WAY = timedelta(minutes=1)
# How far the clock of the server may be behind.
CLOCK_DIFFERENCE = timedelta(minutes=2)
# How often a server may answer that it still works on an image.
MAX_CHECKS = 10
# The longest description that Mastodon takes.
ALT_LENGTH = 1500
BUSY = {HTTPStatus.REQUEST_TIMEOUT, HTTPStatus.TOO_MANY_REQUESTS}


def account_of(post: Post) -> MastodonAccount | None:
    return MastodonAccount.objects.filter(site=post.site_id).first()


def may_appear(post: Post) -> bool:
    """Whether everybody can find the post on the blog now."""

    return (
        post.is_reachable
        and not post.is_unlisted
        and not post.site.password
        and blog_url(post.site, entry_path(post)) is not None
    )


def is_withdrawn(post: Post) -> bool:
    """Whether readers may not find the post any more, or not yet. The trash does not count."""

    return post.status != Post.Status.PUBLISHED or post.is_scheduled or post.is_unlisted


@transaction.atomic
def plan(post: Post) -> None:
    """Let the worker share the post, bring its status up to date or delete it."""

    account = account_of(post)
    if account is None or not (may_appear(post) or is_withdrawn(post)):
        return

    status = MastodonStatus.objects.select_for_update().filter(post=post).first()
    if status is None:
        if is_withdrawn(post) or not post.shares_on_mastodon:
            return
        status = MastodonStatus(site=post.site, post=post)
    if not status.status_id:
        status.server, status.username = account.server, account.username
        if status.problem:
            # The server forgets images that no status shows for a day.
            status.media = {}
    status.due_at, status.tries = timezone.now(), 0
    if status.problem != Problem.GONE or not status.status_id:
        # The page must not link to a status that is gone, whatever somebody saves.
        status.problem = ""
    status.save()
    transaction.on_commit(partial(send_status.enqueue, status.pk))


@task(priority=-10)
def share_posts() -> None:
    """Find planned posts that readers see now, deleted ones, and what is due again."""

    new = Post.objects.all().public().filter(shares_on_mastodon=True, mastodon_status=None)
    new = new.filter(
        site__password="",
        site__domains__is_primary=True,
        # Nobody expects a post from before the connection there.
        site__mastodon__connected_at__lte=F("published_at"),
    )
    for pk in new.values_list("pk", flat=True)[:MAX_STATUSES]:
        with transaction.atomic():
            found = new.select_for_update(of=("self",), skip_locked=True)
            if post := found.filter(pk=pk).first():
                plan(post)

    now = timezone.now()
    MastodonStatus.objects.filter(post=None, due_at=None).update(due_at=now, tries=0)
    due = MastodonStatus.objects.filter(due_at__lte=now).order_by("due_at")
    for pk in due.values_list("pk", flat=True)[:MAX_STATUSES]:
        send_status.enqueue(pk)


@task
def send_status(pk: int) -> None:
    """Create, change or delete one status on the server."""

    now = timezone.now()
    status = MastodonStatus.objects.filter(pk=pk, due_at__lte=now).first()
    if status is None:
        return

    # The next repetition, unless this one succeeds. Only one worker gets it.
    is_last = status.tries >= len(WAITS)
    # A repetition that nobody plans any more still needs a date, by which this one is known.
    next_at = now + (timedelta(hours=1) if is_last else WAITS[status.tries])
    same = MastodonStatus.objects.filter(pk=pk)
    if not same.filter(due_at=status.due_at).update(due_at=next_at, tries=status.tries + 1):
        return

    # A change meanwhile sets a new date, and with it another request.
    unchanged = same.filter(due_at=next_at)
    account = MastodonAccount.objects.filter(
        site=status.site_id, server=status.server, username=status.username
    ).first()
    try:
        if account and status.sent_at and not status.status_id:
            adopt(account, status)
        if status.post_id is None:
            remove(account, status)
            return
        if account is None:
            raise MastodonError("The account is disconnected.", HTTPStatus.UNAUTHORIZED)
        bring_up_to_date(account, status)
    except MastodonError as error:
        logger.warning("mastodon_failed", status=pk, error=str(error))
        problem = problem_of(error, status)
        if not problem and not is_last:
            return
        if status.post_id is None:
            # Nobody could repeat it, since the studio no longer shows the post.
            same.delete()
            return
        # The page links to no status that is gone.
        with dropping_entries(page_of(status)):
            unchanged.update(due_at=None, problem=problem or Problem.UNREACHABLE)
    else:
        unchanged.update(due_at=None, tries=0, problem="")


def problem_of(error: MastodonError, status: MastodonStatus) -> str:
    """Why a repetition would not help, or an empty string."""

    if error.status in {HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN}:
        return Problem.ACCESS
    if error.status == HTTPStatus.NOT_FOUND and status.status_id:
        return Problem.GONE
    is_final = 400 <= error.status < 500 and error.status not in BUSY
    return Problem.REFUSED if is_final else ""


def ask(
    account: MastodonAccount, path: str, data: dict[str, Any] | bytes | None = None, **options: Any
) -> Any:
    token = encryption.decrypt(account.token)
    if token is None:
        raise MastodonError("The secret key has changed.", HTTPStatus.UNAUTHORIZED)
    return call(account.server, path, data, token=token, **options)


def remove(account: MastodonAccount | None, status: MastodonStatus) -> None:
    """Delete the status on the server, if it is there, and forget it."""

    if account and status.status_id:
        try:
            ask(account, f"/api/v1/statuses/{status.status_id}", method="DELETE")
        except MastodonError as error:
            if error.status != HTTPStatus.NOT_FOUND:
                raise
    elif account and status.sent_at and timezone.now() < status.sent_at + ON_ITS_WAY:
        # Another worker may still store the number, without which nobody could delete it.
        raise MastodonError("The status may still appear.")
    # An unlisted post keeps its page, which linked to the status.
    with dropping_entries(page_of(status)):
        MastodonStatus.objects.filter(pk=status.pk).delete()


def page_of(status: MastodonStatus) -> set[Post]:
    """The post whose page shows the status, or nothing after its deletion."""

    return {status.post} if status.post else set()


def bring_up_to_date(account: MastodonAccount, status: MastodonStatus) -> None:
    post = Post.everything.select_related("site").filter(pk=status.post_id).first()
    if post is None:
        # Deleted a moment ago, so share_posts() finds the row.
        return
    if is_withdrawn(post) or not (status.status_id or post.shares_on_mastodon):
        remove(account, status)
        return
    if not may_appear(post):
        # A status that is there stays, such as for a restoration from the trash.
        if not status.status_id:
            remove(account, status)
        return

    found = {"id": "", "acct": None}
    text = text_for(post)
    if text.answers:
        found = find_status(account, text.answers)
        text = text_for(post, mention=found["acct"] or "")

    media = upload_images(account, status, post, text.images)
    if status.status_id and status.text == text.text and set(media) == set(status.media):
        if status.problem == Problem.GONE:
            raise MastodonError("The status is gone.", HTTPStatus.NOT_FOUND)
        return

    data: dict[str, Any] = {
        "status": text.text,
        "language": post.site.language.split("-")[0],
        # GoToSocial reads Markdown if the account prefers it. Mastodon has no such field.
        "content_type": "text/plain",
    }
    if media:
        data["media_ids[]"] = list(media.values())
    same = MastodonStatus.objects.filter(pk=status.pk)
    if not status.status_id:
        # Another worker may have created it since.
        status.refresh_from_db(fields=["status_id"])
    if status.status_id:
        ask(account, f"/api/v1/statuses/{status.status_id}", data, method="PUT")
        same.update(text=text.text, media=media)
        return

    data["visibility"] = "public"
    if text.answers:
        data["in_reply_to_id"] = found["id"]
    # Known before the request, since adopt() needs it if the answer gets lost.
    same.update(text=text.text, media=media, sent_at=timezone.now())
    headers = {"Idempotency-Key": str(status.key)}
    answer = ask(account, "/api/v1/statuses", data, headers=headers)
    number = text_of(answer, "id")
    # The page of the post links to the status.
    with dropping_entries({post}):
        same.update(status_id=number, url=address_of(answer))


def adopt(account: MastodonAccount, status: MastodonStatus) -> None:
    """Find the status that an attempt created, although its answer got lost.

    Without it, a server that ignores the Idempotency-Key, such as GoToSocial, creates a second one.
    """

    number = text_of(ask(account, "/api/v1/accounts/verify_credentials"), "id")
    query = urlencode({"limit": MAX_ADOPTED, "exclude_reblogs": "true"})
    newest = ask(account, f"/api/v1/accounts/{number}/statuses?{query}", shape=list)
    others = MastodonStatus.objects.filter(site=status.site_id).exclude(pk=status.pk)
    known = set(others.values_list("status_id", flat=True))
    earliest = (status.sent_at or timezone.now()) - CLOCK_DIFFERENCE
    for found in newest:
        try:
            created_at = parse_datetime(found["created_at"])
            is_new = created_at is not None and created_at >= earliest
            images = [image["id"] for image in found["media_attachments"]]
        except (LookupError, TypeError, ValueError) as error:
            raise MastodonError("The list of statuses has another shape.") from error

        found_id = text_of(found, "id")
        if not is_new or found_id in known:
            continue
        # Only the source is the text as sent. The server changes it for its pages.
        source = ask(account, f"/api/v1/statuses/{found_id}/source")
        if source.get("text") != status.text:
            continue

        status.status_id, status.url = found_id, address_of(found)
        # Those of a later attempt are not there yet.
        status.media = {key: image for key, image in status.media.items() if image in images}
        if len(status.media) != len(images):
            # plan() has forgotten its images, so the server gets everything again.
            status.text = ""
        with dropping_entries(page_of(status)):
            status.save(update_fields=["status_id", "url", "media", "text"])
        return


def address_of(answer: dict[str, Any]) -> str:
    address = answer.get("url")
    return safe_address(address) if isinstance(address, str) else ""


def text_for(post: Post, *, mention: str | None = None) -> StatusText:
    """What the status of a public post says."""

    return compose(
        post,
        url=blog_url(post.site, entry_path(post)) or "",
        tags=[tag.name for tag in post.tags.all()],
        own=post.mastodon_text,
        mention=mention,
    )


def find_status(account: MastodonAccount, url: str) -> dict[str, Any]:
    """The number of a status and the name of its author, as the server of the account knows them.

    Each server gives its own number to a status, and loads one that it does not know yet.
    """

    query = urlencode({"q": url, "type": "statuses", "resolve": "true", "limit": "1"})
    found = ask(account, f"/api/v2/search?{query}", seconds=UPLOAD_SECONDS)
    try:
        status = found["statuses"][0]
        return {"id": text_of(status, "id"), "acct": f"@{text_of(status['account'], 'acct')}"}
    except LookupError, TypeError, AttributeError, MastodonError:
        return {"id": "", "acct": None}


def upload_images(
    account: MastodonAccount, status: MastodonStatus, post: Post, numbers: Iterable[int]
) -> dict[str, str]:
    """The numbers of the images on the server. Those that it has are not sent again."""

    images = Image.objects.filter(site=post.site_id).in_bulk(numbers)
    media = {}
    for number in numbers:
        image = images.get(number)
        if image is None:
            continue

        # A new description needs a new file there.
        key = f"{number}-{sha256(image.alt.encode()).hexdigest()[:12]}"
        media[key] = status.media.get(key) or upload(account, image)
        if not status.status_id:
            # A repetition goes on from here.
            status.media = status.media | media
            MastodonStatus.objects.filter(pk=status.pk).update(media=status.media)
    return media


def upload(account: MastodonAccount, image: Image) -> str:
    try:
        with image.file.open() as file:
            content = file.read()
    except OSError as error:
        raise MastodonError(f"The file of image {image.pk} is lost.", 422) from error

    kind = mimetypes.guess_type(str(image.file.name))[0] or "application/octet-stream"
    # Django builds such a body in its test client alone, and urllib offers nothing for it.
    boundary = uuid4().hex
    fields = (
        ('name="description"', image.alt[:ALT_LENGTH].encode()),
        (f'name="file"; filename="image"\r\nContent-Type: {kind}', content),
    )
    body = b"".join(
        f"--{boundary}\r\nContent-Disposition: form-data; {name}\r\n\r\n".encode() + value + b"\r\n"
        for name, value in fields
    )
    headers = {"Content-Type": f"multipart/form-data; boundary={boundary}"}
    body += f"--{boundary}--\r\n".encode()
    answer = ask(account, "/api/v2/media", body, headers=headers, seconds=UPLOAD_SECONDS)
    number = text_of(answer, "id")

    # A status with an image that the server still works on is refused.
    for _check in range(MAX_CHECKS):
        if answer.get("url"):
            return number
        time.sleep(1)
        answer = ask(account, f"/api/v1/media/{number}")
    raise MastodonError("The server still works on an image.")
