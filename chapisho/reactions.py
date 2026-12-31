# SPDX-License-Identifier: AGPL-3.0-or-later
"""Collects what people on Mastodon do with the shared posts of a blog.

Replies, favourites and boosts become rows of Mention. The notifications of the account tell about
new ones. A look at each status finds the rest: replies to replies, changes and deletions.
"""

import re
from collections.abc import Callable
from datetime import datetime, timedelta
from email.message import Message
from http import HTTPStatus
from typing import Any
from urllib.parse import urlencode

import structlog
from django.db.models import F, Max, Q
from django.tasks import task
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from chapisho import content, page_cache
from chapisho.avatars import fetch_avatar, prune_avatars
from chapisho.crossposting import ask
from chapisho.mastodon import MastodonError, text_of
from chapisho.mentions import host_of, is_blocked, is_usable
from chapisho.microformats import parse
from chapisho.models import (
    Avatar,
    BlockedHost,
    MastodonAccount,
    MastodonStatus,
    Mention,
    Post,
    status_source,
)
from chapisho.social_posts import parts_of, safe_address

logger = structlog.get_logger(__name__)
Kind, Status = Mention.Kind, Mention.Status

# Most that Mastodon gives at once: notifications, and people who like or share a status.
PER_PAGE = 40
PER_LIST = 80
MAX_PAGES = 10
# In one run of the schedule, for each account.
MAX_LOOKS = 20
# Requests for single replies that a thread left out, in one look.
MAX_CHECKS = 20
# A long thread holds the whole account of each author.
MAX_THREAD = 8 * 1024 * 1024
# How long the next look waits, by the age of the post or of its newest reply. Older ones wait for
# a week.
LOOKS = (
    (timedelta(days=2), timedelta(minutes=30)),
    (timedelta(days=14), timedelta(hours=6)),
    (timedelta(days=60), timedelta(days=1)),
)
LAST_LOOKS = timedelta(days=7)
# Such as those of a whole blog that is down.
AFTER_FAILURE = timedelta(minutes=30)
# The column holds it with an "@" in front.
PERSON_LENGTH = 253
# The names of those whom a reply answers, which Mastodon puts first.
ADDRESSED = re.compile(r"^(?:@[\w.-]+(?:@[\w.-]+)?\s+)+")
# "unlisted" is as open as "public", but in no list of the server.
OPEN = {"public", "unlisted"}
LISTS = {Kind.LIKE: "favourited_by", Kind.REPOST: "reblogged_by"}
# What an answer of another shape than Mastodon's leads to.
MISREAD = (LookupError, TypeError, ValueError, AttributeError, MastodonError)


@task(priority=-10)
def collect_reactions() -> None:
    prune_avatars()

    now = timezone.now()
    for account in MastodonAccount.objects.all():
        read_notifications.enqueue(account.pk)

        shared = MastodonStatus.objects.filter(
            Q(look_at=None) | Q(look_at__lte=now),
            site=account.site_id,
            server=account.server,
            username=account.username,
            post__trashed_at=None,
            post__isnull=False,
        )
        due = shared.exclude(status_id="").exclude(problem=MastodonStatus.Problem.GONE)
        due = due.order_by(F("look_at").asc(nulls_first=True))
        for pk in due.values_list("pk", flat=True)[:MAX_LOOKS]:
            look_at_status.enqueue(pk)


@task(priority=-10)
def read_notifications(pk: int) -> None:
    """Store what happened since the last time. The first time only notes where to begin."""

    account = MastodonAccount.objects.filter(pk=pk).first()
    if account is None:
        return

    try:
        if not account.notified_id:
            newest = notifications(account, limit=1)
            note(account, text_of(newest[0], "id") if newest else "0")
            return

        for _page in range(MAX_PAGES):
            found = notifications(account, limit=PER_PAGE, min_id=account.notified_id)
            # The oldest first, since a reply may answer the one before.
            for each in reversed(found):
                store_notification(account, each)
            note(account, text_of(found[0], "id") if found else account.notified_id)
            if len(found) < PER_PAGE:
                return
    except MISREAD as error:
        failed(account, error)


def notifications(account: MastodonAccount, **query: Any) -> list[dict[str, Any]]:
    query["types[]"] = ["mention", "favourite", "reblog"]
    path = f"/api/v1/notifications?{urlencode(query, doseq=True)}"
    return ask(account, path, shape=list, limit=MAX_THREAD)


def note(account: MastodonAccount, number: str) -> None:
    account.notified_id = number
    account.is_refused = False
    account.save(update_fields=["notified_id", "is_refused"])


def failed(account: MastodonAccount, error: Exception) -> None:
    logger.warning("reactions_failed", account=account.pk, error=str(error))
    if getattr(error, "status", 0) in {HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN}:
        MastodonAccount.objects.filter(pk=account.pk).update(is_refused=True)


def store_notification(account: MastodonAccount, found: dict[str, Any]) -> None:
    try:
        status = found["status"]
        if found["type"] == "mention":
            parent = text_of(status, "in_reply_to_id") if status["in_reply_to_id"] else ""
            if post := post_of(account, parent):
                Reactions(account, post).add_reply(status)
        elif post := shared_post(account, text_of(status, "id")):
            kind = Kind.LIKE if found["type"] == "favourite" else Kind.REPOST
            Reactions(account, post).add_person(kind, text_of(status, "id"), found["account"])
    except MISREAD as error:
        # The others are worth reading all the same.
        logger.warning("reaction_misread", account=account.pk, error=str(error))


def shared_post(account: MastodonAccount, number: str) -> Post | None:
    """The post whose status has this number."""

    same = Q(
        mastodon_status__server=account.server,
        mastodon_status__username=account.username,
        mastodon_status__status_id=number,
    )
    return Post.everything.filter(same, site=account.site_id).first() if number else None


def post_of(account: MastodonAccount, number: str) -> Post | None:
    """The post that a reply to the status with this number is about."""

    if not number:
        return None
    if post := shared_post(account, number):
        return post

    source = source_of(account, number)
    answered = Mention.objects.filter(site=account.site_id, source=source).first()
    return answered.post if answered else None


def source_of(account: MastodonAccount, number: str) -> str:
    return status_source(account.server, number)


@task(priority=-10)
def look_at_status(pk: int) -> None:
    """Compare the reactions to one status with what the server shows now."""

    now = timezone.now()
    due = MastodonStatus.objects.filter(Q(look_at=None) | Q(look_at__lte=now), pk=pk)
    status = due.select_related("post").first()
    if status is None or status.post is None or not status.status_id:
        return
    # Only one worker gets it.
    if not due.update(look_at=now + pause(status.post, now)):
        return

    account = MastodonAccount.objects.filter(
        site=status.site_id, server=status.server, username=status.username
    ).first()
    if account is None:
        return

    path = f"/api/v1/statuses/{status.status_id}"
    same = MastodonStatus.objects.filter(pk=pk, status_id=status.status_id)
    reactions = Reactions(account, status.post)
    try:
        ask(account, path)
    except MastodonError as error:
        if error.status == HTTPStatus.NOT_FOUND:
            # Somebody deleted it there. The replies of others are still theirs.
            with page_cache.dropping_entries({status.post}, at_once=False):
                same.update(problem=MastodonStatus.Problem.GONE)
            return
        failed(account, error)
        same.update(look_at=now + AFTER_FAILURE)
        return

    try:
        thread = ask(account, f"{path}/context", limit=MAX_THREAD)["descendants"]
        reactions.compare_replies(thread, status.status_id)
        for kind, name in LISTS.items():
            people = ask(account, f"{path}/{name}?limit={PER_LIST}", shape=list, limit=MAX_THREAD)
            reactions.compare_people(kind, status.status_id, people)
    except MISREAD as error:
        failed(account, error)
        same.update(look_at=now + AFTER_FAILURE)


def pause(post: Post, now: datetime) -> timedelta:
    replies = Mention.objects.filter(post=post, origin=Mention.Origin.MASTODON, kind=Kind.REPLY)
    newest = replies.aggregate(newest=Max("received_at"))["newest"]
    age = now - max(filter(None, (post.published_at, newest)), default=now)
    return next((wait for limit, wait in LOOKS if age < limit), LAST_LOOKS)


class Reactions:
    """Those to one post, by their source."""

    def __init__(self, account: MastodonAccount, post: Post) -> None:
        self.account = account
        self.post = post
        self.start = source_of(account, "")
        found = Mention.objects.filter(post=post, source__startswith=self.start)
        self.known = {mention.source: mention for mention in found}
        avatars = Avatar.objects.filter(site=post.site_id)
        self.avatars = dict(avatars.values_list("person", "address"))

    def compare_replies(self, thread: list[dict[str, Any]], number: str) -> None:
        shown = set()
        for status in thread:
            try:
                if self.add_reply(status, number):
                    shown.add(source_of(self.account, text_of(status, "id")))
            except MISREAD as error:
                logger.warning("reaction_misread", account=self.account.pk, error=str(error))

        # A server shortens a long thread, so one that is missing may still be there.
        missing = [
            mention
            for source, mention in self.known.items()
            if mention.kind == Kind.REPLY and source not in shown
        ]
        missing.sort(key=lambda mention: mention.checked_at or mention.received_at)
        for mention in missing[:MAX_CHECKS]:
            self.check(mention)

    def check(self, mention: Mention) -> None:
        """Delete a reply that nobody can read any more."""

        same = Mention.objects.filter(pk=mention.pk)
        try:
            number = mention.source.removeprefix(self.start)
            status = ask(self.account, f"/api/v1/statuses/{number}")
            is_open = status.get("visibility") in OPEN
        except MastodonError as error:
            if error.status != HTTPStatus.NOT_FOUND:
                raise
            is_open = False

        if is_open:
            same.update(checked_at=timezone.now())
        else:
            self.write(same.delete, is_visible=mention.status == Status.SHOWN)

    def compare_people(self, kind: str, number: str, people: list[dict[str, Any]]) -> None:
        for person in people:
            try:
                self.add_person(kind, number, person)
            except MISREAD as error:
                logger.warning("reaction_misread", account=self.account.pk, error=str(error))

        # Others may follow a full list.
        if len(people) >= PER_LIST:
            return
        start = self.source_of_person(kind, number, "")
        there = {self.source_of_person(kind, number, str(each.get("id"))) for each in people}
        for source, mention in self.known.items():
            if source.startswith(start) and source not in there:
                same = Mention.objects.filter(pk=mention.pk)
                self.write(same.delete, is_visible=mention.status == Status.SHOWN)

    def source_of_person(self, kind: str, number: str, person: str) -> str:
        return f"{self.start}{number}/{LISTS[Kind(kind)]}#{person}"

    def add_person(self, kind: str, number: str, person: dict[str, Any]) -> None:
        source = self.source_of_person(kind, number, text_of(person, "id"))
        values = self.author(person)
        self.save(source, values | {"kind": kind, "url": values["author_url"]})

    def add_reply(self, status: dict[str, Any], number: str = "") -> bool:
        """Returns whether everybody may read it."""

        if status["visibility"] not in OPEN:
            return False

        parent = text_of(status, "in_reply_to_id")
        is_first = parent == number or shared_post(self.account, parent) == self.post
        words = "".join(part["text"] for part in parts_of(parse(encoded(status), Message())))
        length = Mention.TEXT_LENGTH
        author = self.author(status["account"])
        values = author | {
            "kind": Kind.REPLY,
            "url": web_address(status["url"] or status["uri"]),
            "answers": "" if is_first else source_of(self.account, parent),
            "text": content.fitting_line(ADDRESSED.sub("", words.strip()), length),
            "warning": content.fitting_line(status["spoiler_text"] or "", length),
            "attachments": len(status.get("media_attachments") or []),
            "published_at": parse_datetime(status["created_at"]),
        }
        is_kept = self.save(source_of(self.account, text_of(status, "id")), values)
        if is_kept:
            self.keep_avatar(author["person"], status["account"].get("avatar_static"))
        return True

    def keep_avatar(self, person: str, address: object) -> None:
        found = safe_address(address) if isinstance(address, str) else ""
        if found and self.avatars.get(person) != found:
            # Once in a look, however many replies there are.
            self.avatars[person] = found
            fetch_avatar.enqueue(self.post.site_id, person, found)

    def author(self, person: dict[str, Any]) -> dict[str, Any]:
        name = person["display_name"]
        for emoji in person["emojis"]:
            # An image that only this server knows.
            name = name.replace(f":{emoji['shortcode']}:", "")
        handle = text_of(person, "acct").lower()
        if "@" not in handle:
            handle = f"{handle}@{self.account.server}"
        if len(handle) >= PERSON_LENGTH:
            raise ValueError("The name of the account is too long.")
        address = web_address(person["url"])
        username = text_of(person, "username")
        return {
            "person": f"@{handle}",
            "is_own": handle == f"{self.account.username}@{self.account.server}".lower(),
            "author_name": content.fitting_line(name, 100) or content.fitting_line(username, 100),
            "author_url": address,
            "host": host_of(address),
        }

    def save(self, source: str, values: dict[str, Any]) -> bool:
        """Returns whether the blog keeps it."""

        mention = self.known.get(source)
        if mention is None:
            return self.create(source, values)
        if mention.status == Status.DELETED:
            # What somebody deleted in the studio stays empty.
            return False
        if all(getattr(mention, name) == value for name, value in values.items()):
            return True

        # The deletion may have come meanwhile.
        same = Mention.objects.filter(pk=mention.pk).exclude(status=Status.DELETED)
        self.write(lambda: same.update(**values), is_visible=mention.status == Status.SHOWN)
        return True

    def create(self, source: str, values: dict[str, Any]) -> bool:
        site, person = self.post.site, values["person"]
        blocked = BlockedHost.objects.filter(site=site, host=person)
        if blocked.exists() or is_blocked(site, values["host"]):
            return False

        is_shown = values["is_own"] or values["kind"] != Kind.REPLY or trusts(site.pk, person)
        values |= {"status": Status.SHOWN if is_shown else Status.WAITING, "site": site}
        values |= {"target": self.start, "origin": Mention.Origin.MASTODON}

        def store() -> None:
            # Another worker may have read it at the same time.
            self.known[source], _is_new = Mention.objects.get_or_create(
                post=self.post, source=source, defaults=values
            )
            if values["is_own"]:
                self.approve(values.get("answers", ""))
            if values["kind"] == Kind.REPLY:
                self.look_soon()

        self.write(store, is_visible=is_shown)
        return True

    def approve(self, source: str) -> None:
        """Show the reply that the blog answered, whose words the answer needs."""

        answered = self.known.get(source)
        if answered and answered.status == Status.WAITING:
            same = Mention.objects.filter(pk=answered.pk, status=Status.WAITING)
            same.update(status=Status.SHOWN)
            answered.status = Status.SHOWN

    def look_soon(self) -> None:
        """A conversation goes on, of which the account does not get every reply."""

        soon = timezone.now() + LOOKS[0][1]
        MastodonStatus.objects.filter(post=self.post, look_at__gt=soon).update(look_at=soon)

    def write(self, change: Callable[[], Any], *, is_visible: bool) -> None:
        if not is_visible:
            change()
            return
        with page_cache.dropping_entries({self.post}, at_once=False):
            change()


def encoded(status: dict[str, Any]) -> bytes:
    return status["content"].encode("utf-8", "ignore")


def web_address(address: str) -> str:
    found = safe_address(address)
    if not found or not host_of(found) or not is_usable(found):
        raise ValueError("The address is none of a web page.")
    return found


def trusts(site: int, person: str) -> bool:
    """Whether somebody approved a reply of this person. A favourite needs no approval."""

    shown = Mention.objects.filter(site=site, person=person, status=Status.SHOWN)
    return shown.filter(kind=Kind.REPLY).exists()
