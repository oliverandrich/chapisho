# SPDX-License-Identifier: AGPL-3.0-or-later
"""Answers to replies on Mastodon, which the account of the blog sends from the studio."""

import re
from collections.abc import Iterable
from http import HTTPStatus
from typing import cast
from uuid import UUID, uuid5

import structlog
from django.utils.translation import gettext as _

from chapisho import content
from chapisho.crossposting import ask
from chapisho.mastodon import MastodonError
from chapisho.models import MastodonAccount, Mention, Post, Site, status_source
from chapisho.reactions import MISREAD, Reactions
from chapisho.status_text import MAX_CHARACTERS, weight

logger = structlog.get_logger(__name__)
Status = Mention.Status
# Mastodon counts the content warning too, which must leave room for the answer.
WARNING_LENGTH = 100


def account_of(site: Site) -> MastodonAccount | None:
    return MastodonAccount.objects.filter(site=site).first()


def may_answer(account: MastodonAccount | None, mention: Mention) -> bool:
    """Whether the account can answer it. Below a hidden reply, readers would miss the context."""

    return (
        account is not None
        and is_on_server(account, mention)
        and mention.kind == Mention.Kind.REPLY
        and mention.status in {Status.WAITING, Status.SHOWN}
        and not mention.is_own
    )


def may_delete(account: MastodonAccount | None, mention: Mention) -> bool:
    """Whether the account wrote it. A blog may have had another one before."""

    return (
        account is not None
        and is_on_server(account, mention)
        and mention.kind == Mention.Kind.REPLY
        and mention.person == str(account).lower()
    )


def is_on_server(account: MastodonAccount, mention: Mention) -> bool:
    # Numbers of another server mean other statuses.
    return mention.source.startswith(status_source(account.server, ""))


def number_of(account: MastodonAccount, mention: Mention) -> str:
    return mention.source.removeprefix(status_source(account.server, ""))


def status_for(mention: Mention, text: str) -> str:
    """What the server gets. Without the name, the person would learn nothing of the answer."""

    text = text.strip()
    # A longer name with the same start is somebody else.
    name = re.escape(mention.person) + r"(?![\w-]|\.\w)"
    return text if re.search(name, text, re.IGNORECASE) else f"{mention.person} {text}".strip()


def warning_for(mention: Mention) -> str:
    """The content warning of the reply, which Mastodon repeats in an answer too."""

    return content.fitting_line(mention.warning, WARNING_LENGTH)


def length(mention: Mention, text: str) -> int:
    """How many of MAX_CHARACTERS the answer takes."""

    return weight(status_for(mention, text)) + len(warning_for(mention))


def problem_with(mention: Mention, text: str) -> str:
    if not text.strip():
        return _("Please write something.")
    if length(mention, text) > MAX_CHARACTERS:
        return _("The text is too long for Mastodon.")
    return ""


def send(account: MastodonAccount, mention: Mention, text: str, form_key: UUID) -> None:
    """Answer on the server, and show both on the blog.

    Raises MastodonError. A repetition of the same form creates no second answer.
    """

    data = {
        "status": status_for(mention, text),
        "in_reply_to_id": number_of(account, mention),
        "visibility": "public",
        "language": mention.site.language.split("-")[0],
    }
    if warning := warning_for(mention):
        data["spoiler_text"] = warning
    # With the text, since Mastodon would take a changed one for the same answer.
    headers = {"Idempotency-Key": str(uuid5(form_key, data["status"]))}
    answer = ask(account, "/api/v1/statuses", data, headers=headers)

    try:
        # This approves the reply too. Mastodon knows posts only, no pages.
        Reactions(account, cast(Post, mention.post)).add_reply(answer)
    except MISREAD as error:
        # It is on the server, where the next look finds it.
        logger.warning("answer_misread", mention=mention.pk, error=str(error))


def reason(error: MastodonError) -> str:
    """Why the server has no answer now, for the person who wrote it."""

    match error.status:
        case HTTPStatus.UNAUTHORIZED | HTTPStatus.FORBIDDEN:
            return _("Mastodon no longer accepts the connection. An admin can connect it again.")
        case HTTPStatus.NOT_FOUND:
            return _("This reply is gone on Mastodon.")
        case HTTPStatus.UNPROCESSABLE_ENTITY:
            return _("Mastodon refused the answer.")
    return _("Mastodon did not answer. Please try again in a moment.")


def delete_own(account: MastodonAccount | None, mentions: Iterable[Mention]) -> set[int]:
    """Delete the replies of the account on the server. Returns the keys of those that stay."""

    kept = set()
    for mention in mentions:
        if account is None or not may_delete(account, mention):
            continue
        try:
            ask(account, f"/api/v1/statuses/{number_of(account, mention)}", method="DELETE")
        except MastodonError as error:
            if error.status != HTTPStatus.NOT_FOUND:
                logger.warning("answer_stays", mention=mention.pk, error=str(error))
                kept.add(mention.pk)
    return kept
