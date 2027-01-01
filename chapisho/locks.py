# SPDX-License-Identifier: AGPL-3.0-or-later
"""Only one window edits a post or page at a time.

The draft names the window that holds it, which repeats its request every half minute.
A lock of the database would not do, since it ends with the request.
Whoever calls hold() or release() has locked the row of the entry.
"""

from datetime import timedelta
from typing import Any

from django.utils import timezone

from chapisho.models import Draft, User
from chapisho.rights import Access, Right

# Browsers let a hidden tab send one request a minute.
LIFETIME = timedelta(minutes=2)


def is_held(draft: Draft, window: str = "") -> bool:
    """Whether another window than `window` holds the draft."""

    if not draft.window or draft.window == window or draft.seen_at is None:
        return False
    return timezone.now() - draft.seen_at < LIFETIME


def may_take(access: Access, draft: Draft) -> bool:
    return draft.held_by_id in {None, access.user_id} or access.may(Right.EDIT_OTHERS)


def holder_name(access: Access, draft: Draft) -> str:
    """Who holds the draft, or nothing. Only editors learn the login of somebody without a name."""

    holder: User | None = draft.held_by
    if holder is None:
        return ""
    return holder.display_name if access.may(Right.EDIT_OTHERS) else holder.name


def hold(draft: Draft, user_id: int, window: str, former: str = "") -> None:
    """Give the draft to a window. `former` is the one before a reload, which goes on."""

    now = timezone.now()
    fields: dict[str, Any] = {"window": window, "held_by_id": user_id, "seen_at": now}
    if draft.window not in {window, former} or not draft.held_since:
        fields["held_since"] = now
    store(draft, **fields)


def release(draft: Draft) -> None:
    store(draft, window="", held_by_id=None, held_since=None, seen_at=None)


def store(draft: Draft, **fields: Any) -> None:
    """Without save(), which would date the text and index it again."""

    type(draft)._default_manager.filter(pk=draft.pk).update(**fields)
    for name, value in fields.items():
        setattr(draft, name, value)
