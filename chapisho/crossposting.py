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

from chapisho import encryption
from chapisho.blog import entry_path
from chapisho.mastodon import MastodonError, call, text_of
from chapisho.models import Image, MastodonAccount, MastodonStatus, Post
from chapisho.social_posts import safe_address
from chapisho.status_text import Limits, StatusText, compose
from chapisho.studio import blog_url

logger = structlog.get_logger(__name__)
Problem = MastodonStatus.Problem

# Before each repetition. The server knows the key of a status for an hour, so all of them
# together have to be shorter. A later one could create a second status.
WAITS = tuple(timedelta(minutes=minutes) for minutes in (1, 5, 15, 30))
# In one run of the schedule.
MAX_STATUSES = 50
UPLOAD_SECONDS = 60
# How often a server may answer that it still works on an image.
MAX_CHECKS = 10
# The longest description that Mastodon takes.
ALT_LENGTH = 1500
BUSY = {HTTPStatus.REQUEST_TIMEOUT, HTTPStatus.TOO_MANY_REQUESTS}


def account_of(post: Post) -> MastodonAccount | None:
    return MastodonAccount.objects.filter(site=post.site_id).first()


def limits_of(account: MastodonAccount) -> Limits:
    return Limits(account.max_characters, account.characters_per_address, account.max_images)


def may_appear(post: Post) -> bool:
    """Whether everybody can find the post on the blog now."""

    return (
        post.is_reachable
        and not post.is_unlisted
        and not post.site.password
        and blog_url(post.site, entry_path(post)) is not None
    )


@transaction.atomic
def plan(post: Post) -> None:
    """Let the worker share the post, or bring its status up to date."""

    account = account_of(post)
    if account is None or not may_appear(post):
        return

    status = MastodonStatus.objects.select_for_update().filter(post=post).first()
    if status is None:
        if not post.shares_on_mastodon:
            return
        status = MastodonStatus(site=post.site, post=post)
    if not status.status_id:
        status.server, status.username = account.server, account.username
        if status.problem:
            # The server forgets images that no status shows for a day.
            status.media = {}
        if status.problem == Problem.REFUSED:
            status.text = ""
    status.due_at, status.tries, status.problem = timezone.now(), 0, ""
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
        if status.post_id is None:
            if account and status.status_id:
                delete(account, status)
            same.delete()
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
) -> dict[str, Any]:
    token = encryption.decrypt(account.token)
    if token is None:
        raise MastodonError("The secret key has changed.", HTTPStatus.UNAUTHORIZED)
    return call(account.server, path, data, token=token, **options)


def delete(account: MastodonAccount, status: MastodonStatus) -> None:
    try:
        ask(account, f"/api/v1/statuses/{status.status_id}", method="DELETE")
    except MastodonError as error:
        if error.status != HTTPStatus.NOT_FOUND:
            raise


def bring_up_to_date(account: MastodonAccount, status: MastodonStatus) -> None:
    # Without those in the trash, whose status stays for a restoration.
    post = Post.objects.select_related("site").filter(pk=status.post_id).first()
    if post is None or not may_appear(post) or not (status.status_id or post.shares_on_mastodon):
        if not status.status_id:
            MastodonStatus.objects.filter(pk=status.pk).delete()
        return

    learn_limits(account)
    found = {"id": "", "acct": None}
    text = text_for(post, account)
    if text.answers:
        found = find_status(account, text.answers)
        text = text_for(post, account, mention=found["acct"] or "")

    # An earlier attempt may have reached the server with these.
    attempt = (status.text, status.media)
    media = upload_images(account, status, post, text.images)
    if status.status_id and status.text == text.text and set(media) == set(status.media):
        return

    data: dict[str, Any] = {"status": text.text, "language": post.site.language.split("-")[0]}
    if media:
        data["media_ids[]"] = list(media.values())
    same = MastodonStatus.objects.filter(pk=status.pk)
    if not status.status_id:
        if not attempt[0]:
            # Known before the request, since its answer may get lost.
            same.update(text=text.text, media=media)
        new = data | {"visibility": "public"}
        if text.answers:
            new["in_reply_to_id"] = found["id"]
        headers = {"Idempotency-Key": str(status.key)}
        answer = ask(account, "/api/v1/statuses", new, headers=headers)
        status.status_id = text_of(answer, "id")
        address = answer.get("url")
        url = safe_address(address) if isinstance(address, str) else ""
        same.update(status_id=status.status_id, url=url)
        # The server answers a repetition with the status of the first attempt.
        if not attempt[0] or attempt == (text.text, media):
            return

    ask(account, f"/api/v1/statuses/{status.status_id}", data, method="PUT")
    same.update(text=text.text, media=media)


def text_for(post: Post, account: MastodonAccount, *, mention: str | None = None) -> StatusText:
    """What the status of a public post says."""

    return compose(
        post,
        limits_of(account),
        url=blog_url(post.site, entry_path(post)) or "",
        tags=[tag.name for tag in post.tags.all()],
        own=post.mastodon_text,
        mention=mention,
    )


def learn_limits(account: MastodonAccount) -> None:
    """Ask the server how long a status may be. The former answer counts if it does not tell."""

    try:
        found = ask(account, "/api/v2/instance")["configuration"]["statuses"]
        names = ("max_characters", "characters_reserved_per_url", "max_media_attachments")
        numbers = [found[name] for name in names]
    except MastodonError, LookupError, TypeError:
        return

    # Longer texts would take the worker too much time.
    if all(type(number) is int and 0 < number <= 10_000 for number in numbers):
        account.max_characters, account.characters_per_address, account.max_images = numbers
        account.save(update_fields=["max_characters", "characters_per_address", "max_images"])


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
        if not status.status_id and not status.text:
            # Nothing was sent yet, so a repetition goes on from here.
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
