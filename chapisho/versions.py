# SPDX-License-Identifier: AGPL-3.0-or-later
"""Earlier states of posts and pages, stored by django-reversion.

Only record() stores one. reversion's own revert() has no place here: it would reset the status,
the address and the counter that keeps an older browser tab from overwriting a newer state.
"""

from collections.abc import Callable
from copy import copy
from datetime import datetime, timedelta
from typing import Any, cast

import reversion
from django.db.models import Field, Max, QuerySet
from django.utils import timezone
from reversion.models import Revision, Version

from chapisho import images
from chapisho.models import (
    TEXT,
    Draft,
    Entry,
    EntryVersion,
    ImageUse,
    Page,
    Post,
    PostDraft,
    Tag,
    User,
)

Reason = EntryVersion.Reason

# While somebody writes. The editor saves after every pause.
INTERVAL = timedelta(minutes=10)

# What a person changes, and what a restoration brings back.
STATE = [
    *TEXT,
    *("card_image", "card_is_drawn", "share_title", "share_description"),
]
POST_STATE = [*STATE, "reference", "reference_kind"]
# Shown beside a version, and never brought back.
CIRCUMSTANCES = ["status", "slug", "published_at"]


def register() -> None:
    """Tell reversion what a version holds. AppConfig.ready() calls it."""

    # Tests start the app a second time, and reversion refuses a model it knows.
    if reversion.is_registered(Post):
        return

    # A renamed tag is found by its number, and a deleted one by the name in EntryVersion.
    reversion.register(Post, fields=[*POST_STATE, "tags", *CIRCUMSTANCES])
    reversion.register(Page, fields=[*STATE, *CIRCUMSTANCES])


def versions(entry: Entry) -> QuerySet[Version]:
    """The versions of an entry, the newest one first."""

    # The type checker does not know the methods of reversion's manager.
    found = cast(Any, Version.objects).get_for_object(entry)
    return found.select_related("revision__entry_version", "revision__user")


def about(version: Version) -> EntryVersion:
    """What Chapisho adds to a version."""

    return cast(Any, version.revision).entry_version


def sorted_tags(state: Entry | Draft) -> list[Tag]:
    """The tags of a post or of its draft. New ones of a draft have no number yet."""

    tags = state.shown_tags if isinstance(state, Post | PostDraft) else []
    return sorted(tags, key=lambda tag: tag.name)


def holds(version: Version, state: Entry | Draft) -> bool:
    """Whether the version holds the present state of the entry or of its draft."""

    if about(version).tag_names != [tag.name for tag in sorted_tags(state)]:
        return False

    held = version.field_dict
    return all(held[name] == value for name, value in present_state(state).items())


def present_state(state: Entry | Draft) -> dict[str, Any]:
    """The present state under the names that `field_dict` of a version uses, without the tags."""

    return {name: getattr(state, name) for name in state_fields(state)}


def state_fields(state: Entry | Draft) -> list[str]:
    names = POST_STATE if isinstance(state, Post | PostDraft) else STATE
    return [cast(Field, state._meta.get_field(name)).attname for name in names]


def in_progress(draft: Draft) -> Entry:
    """The entry with the text and the details of its draft, as reversion stores it."""

    entry = copy(draft.entry)
    for name in entry.COPIED:
        setattr(entry, name, getattr(draft, name))
    return entry


def record(
    state: Entry | Draft, reason: EntryVersion.Reason, date: datetime, user: User | None
) -> None:
    """Store what readers see or the draft, unless the newest version holds it already.

    `date` and `user` say when and by whom it was written. A published version counts published
    ones only, since those from writing expire.
    """

    entry = state.entry if isinstance(state, Draft) else state
    known = versions(entry)
    if reason == Reason.PUBLISHED:
        known = known.filter(revision__entry_version__reason=reason)
    newest = known.first()
    if newest and holds(newest, state):
        # The interval begins anew, or the first words of the next change would become a version.
        EntryVersion.objects.filter(pk=about(newest).pk).update(recorded_at=timezone.now())
        return

    with reversion.create_revision(manage_manually=True):
        reversion.set_user(user)
        reversion.set_date_created(date)
        tags = sorted_tags(state)
        reversion.add_meta(
            EntryVersion,
            reason=reason,
            tag_names=[tag.name for tag in tags],
            tag_ids=[tag.pk for tag in tags],
        )
        reversion.add_to_revision(in_progress(state) if isinstance(state, Draft) else state)

    # Those of a version from writing may be deleted.
    if reason == Reason.PUBLISHED:
        shown = dict.fromkeys(state.shown_image_ids)
        ImageUse.objects.all().add(entry, ImageUse.Place.VERSION, shown)


def record_seen(entry: Entry) -> None:
    """Store what readers see of a published entry."""

    if entry.status != Entry.Status.PUBLISHED:
        return
    if not entry.has_changes:
        record(entry, Reason.PUBLISHED, entry.draft.updated_at, entry.draft.edited_by)
        return

    # That of a planned entry lies in the future.
    written = entry.draft.updated_at
    date = min(entry.updated_at or written, written)
    # Nobody knows who wrote it, since somebody else may have saved the draft by now.
    record(entry, Reason.PUBLISHED, date, None)


def record_before_change(entry: Entry, *, at_once: bool = False) -> None:
    """Store the draft that a change is about to overwrite.

    That happens at most once per INTERVAL, unless the change replaces all of it `at_once`.
    """

    draft = entry.draft
    if draft.revision == 0:
        return
    if entry.status == Entry.Status.PUBLISHED and not entry.has_changes:
        record_seen(entry)
        return

    last = EntryVersion.objects.filter(revision__version__in=versions(entry))
    recorded_at = last.aggregate(Max("recorded_at"))["recorded_at__max"]
    if at_once or timezone.now() - (recorded_at or entry.created_at) >= INTERVAL:
        record(draft, Reason.WRITING, draft.updated_at, draft.edited_by)


def restore(entry: Entry, version: Version, user_id: int, *, with_card: bool) -> None:
    """Put a version into the draft. The address, the date and who can read it stay."""

    draft = entry.draft
    held = version.field_dict
    names = set(state_fields(draft))
    if not with_card:
        names -= {"card_image_id", "card_is_drawn"}

    def fill() -> None:
        if isinstance(draft, PostDraft) and draft.reference != held["reference"]:
            # Publishing loads that of the other page.
            draft.reference_title = ""
        for name in names:
            setattr(draft, name, held[name])
        if isinstance(draft, PostDraft):
            draft.set_tags(present_tag_names(version))

    overwrite(entry, user_id, fill)


def discard(entry: Entry, user_id: int) -> None:
    """Put what readers see into the draft."""

    overwrite(entry, user_id, entry.reset_draft)


def overwrite(entry: Entry, user_id: int, fill: Callable[[], None]) -> None:
    """Replace the whole draft, as a save of the editor does."""

    record_before_change(entry, at_once=True)
    draft = entry.draft
    known = draft.shown_image_ids
    fill()
    images.lock_for_use(entry.site_id, draft.shown_image_ids - known)

    # An open tab with the older state gets a conflict.
    draft.revision += 1
    draft.edited_by_id = user_id
    draft.save()


def present_tag_names(version: Version) -> list[str]:
    """The tags of a version: a renamed one with its present name, a deleted one with its last."""

    held = about(version)
    # The first versions lack the numbers there. A new tag of a draft had none, and reversion
    # stores the tags that readers see.
    is_complete = len(held.tag_ids) == len(held.tag_names)
    numbers = set(held.tag_ids if is_complete else version.field_dict["tags"]) - {None}
    present = {tag.pk: tag.name for tag in Tag.objects.filter(pk__in=numbers)}
    stored = zip(held.tag_ids, held.tag_names, strict=False)
    return sorted({*present.values(), *(name for pk, name in stored if pk not in present)})


def delete_with_entry(instance: Entry, **_kwargs: Any) -> None:
    """Receives post_delete, since reversion's versions have no foreign key to the entry."""

    Revision.objects.filter(version__in=versions(instance)).delete()
