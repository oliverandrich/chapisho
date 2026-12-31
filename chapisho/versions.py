# SPDX-License-Identifier: AGPL-3.0-or-later
"""Earlier states of posts and pages, stored by django-reversion.

Only record() stores one. reversion's own revert() has no place here: it would reset the status,
the address and the counter that keeps an older browser tab from overwriting a newer state.
"""

from copy import copy
from datetime import datetime, timedelta
from typing import Any, cast

import reversion
from django.db.models import Field, Max, QuerySet
from django.utils import timezone
from reversion.models import Revision, Version

from chapisho import images
from chapisho.models import TEXT, Entry, EntryVersion, ImageUse, Page, Post, Tag, User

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


def sorted_tags(entry: Entry) -> list[Tag]:
    tags = entry.tags.all() if isinstance(entry, Post) else []
    return sorted(tags, key=lambda tag: tag.name)


def holds(version: Version, entry: Entry) -> bool:
    """Whether the version holds the present state of the entry."""

    if about(version).tag_names != [tag.name for tag in sorted_tags(entry)]:
        return False

    held = version.field_dict
    return all(held[name] == value for name, value in present_state(entry).items())


def present_state(entry: Entry) -> dict[str, Any]:
    """The present state under the names that `field_dict` of a version uses, without the tags."""

    fields = [cast(Field, entry._meta.get_field(name)) for name in state_fields(entry)]
    return {field.attname: getattr(entry, field.attname) for field in fields}


def state_fields(entry: Entry) -> list[str]:
    return POST_STATE if isinstance(entry, Post) else STATE


def in_progress(entry: Entry) -> Entry:
    """The entry with the text of its draft, in the shape of a version."""

    state = copy(entry)
    for name in TEXT:
        setattr(state, name, getattr(entry.draft, name))
    return state


def record(entry: Entry, reason: EntryVersion.Reason, date: datetime, user: User | None) -> None:
    """Store this state of the entry, unless the newest version holds it already.

    `date` and `user` say when and by whom it was written. A published version counts published
    ones only, since those from writing expire.
    """

    known = versions(entry)
    if reason == Reason.PUBLISHED:
        known = known.filter(revision__entry_version__reason=reason)
    newest = known.first()
    if newest and holds(newest, entry):
        # The interval begins anew, or the first words of the next change would become a version.
        EntryVersion.objects.filter(pk=about(newest).pk).update(recorded_at=timezone.now())
        return

    with reversion.create_revision(manage_manually=True):
        reversion.set_user(user)
        reversion.set_date_created(date)
        tags = sorted_tags(entry)
        reversion.add_meta(
            EntryVersion,
            reason=reason,
            tag_names=[tag.name for tag in tags],
            tag_ids=[tag.pk for tag in tags],
        )
        reversion.add_to_revision(entry)

    # Those of a version from writing may be deleted.
    if reason == Reason.PUBLISHED:
        shown = entry.image_ids
        if entry.card_image_id:
            shown.add(entry.card_image_id)
        ImageUse.objects.all().add(entry, ImageUse.Place.VERSION, dict.fromkeys(shown))


def record_seen(entry: Entry) -> None:
    """Store what readers see of a published entry: the public text with the present details."""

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
        record(in_progress(entry), Reason.WRITING, draft.updated_at, draft.edited_by)


def replace_text(
    entry: Entry, text: dict[str, Any], user_id: int, version: Version | None = None
) -> None:
    """Put another text into the draft, as a save of the editor does.

    The details of `version` then wait in the form, since saved ones may be public at once.
    """

    record_before_change(entry, at_once=True)
    draft = entry.draft
    known = draft.image_ids
    for name in TEXT:
        setattr(draft, name, text[name])
    images.lock_for_use(entry.site_id, draft.image_ids - known)

    # An open tab with the older text gets a conflict.
    draft.revision += 1
    draft.edited_by_id = user_id
    draft.save()

    entry.restored_from = version
    entry.save(update_fields=["restored_from"])


def present_tag_names(version: Version) -> list[str]:
    """The tags of a version: a renamed one with its present name, a deleted one with its last."""

    held = about(version)
    present = {tag.pk: tag.name for tag in Tag.objects.filter(pk__in=version.field_dict["tags"])}
    stored = zip(held.tag_ids, held.tag_names, strict=False)
    return sorted({*present.values(), *(name for pk, name in stored if pk not in present)})


def details(version: Version) -> dict[str, Any]:
    """The details of a version, as the fields of DetailsForm take them."""

    held = version.field_dict
    found = {
        "card_image": held["card_image_id"],
        # A hidden field would send False as a word.
        "card_is_drawn": "on" if held["card_is_drawn"] else "",
        "share_title": held["share_title"],
        "share_description": held["share_description"],
    }
    if "tags" in held:
        found |= {
            "tags": ", ".join(present_tag_names(version)),
            "reference": held["reference"],
            "reference_kind": held["reference_kind"],
        }
    return found


def delete_with_entry(instance: Entry, **_kwargs: Any) -> None:
    """Receives post_delete, since reversion's versions have no foreign key to the entry."""

    Revision.objects.filter(version__in=versions(instance)).delete()
