# SPDX-License-Identifier: AGPL-3.0-or-later
"""Earlier states of posts and pages, stored by django-reversion.

Only record() stores one. reversion's own revert() has no place here: it would reset the status,
the address and the counter that keeps an older browser tab from overwriting a newer state.
"""

from collections import defaultdict
from copy import copy
from datetime import datetime, timedelta
from typing import Any, cast

import reversion
from django.contrib.contenttypes.models import ContentType
from django.db.models import CharField, Field, Max, QuerySet
from django.db.models.functions import Cast
from django.utils import timezone
from reversion.models import Revision, Version

from chapisho.models import Entry, EntryVersion, Image, Page, Post, Site, Tag, User

Reason = EntryVersion.Reason

# While somebody writes. The editor saves after every pause.
INTERVAL = timedelta(minutes=10)

# What a person changes, and what a restoration brings back.
TEXT = ["title", "content", "excerpt", "cover"]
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
        shown = entry.image_ids | ({entry.card_image_id} if entry.card_image_id else set())
        tags = sorted_tags(entry)
        reversion.add_meta(
            EntryVersion,
            reason=reason,
            tag_names=[tag.name for tag in tags],
            tag_ids=[tag.pk for tag in tags],
            image_ids=sorted(shown),
        )
        reversion.add_to_revision(entry)


def record_seen(entry: Entry) -> None:
    """Store what readers see of a published entry: the public text with the present details."""

    if entry.status != Entry.Status.PUBLISHED:
        return
    if not entry.has_changes:
        record(entry, Reason.PUBLISHED, entry.updated_at, entry.edited_by)
        return

    seen = copy(entry)
    seen.title, seen.content = entry.public_title, entry.public_content
    seen.excerpt, seen.cover = entry.public_excerpt, entry.public_cover
    # That of a planned entry lies in the future.
    date = min(entry.public_updated_at or entry.updated_at, entry.updated_at)
    # Nobody knows who wrote it, since the working copy may have another author by now.
    record(seen, Reason.PUBLISHED, date, None)


def record_before_change(entry: Entry, *, at_once: bool = False) -> None:
    """Store the working copy that a change is about to overwrite.

    That happens at most once per INTERVAL, unless the change replaces all of it `at_once`.
    """

    if entry.revision == 0:
        return
    if entry.status == Entry.Status.PUBLISHED and not entry.has_changes:
        record_seen(entry)
        return

    last = EntryVersion.objects.filter(revision__version__in=versions(entry))
    recorded_at = last.aggregate(Max("recorded_at"))["recorded_at__max"]
    if at_once or timezone.now() - (recorded_at or entry.created_at) >= INTERVAL:
        record(entry, Reason.WRITING, entry.updated_at, entry.edited_by)


def replace_text(
    entry: Entry, text: dict[str, Any], user_id: int, version: Version | None = None
) -> None:
    """Put another text into the working copy, as a save of the editor does.

    The details of `version` then wait in the form, since saved ones may be public at once.
    """

    record_before_change(entry, at_once=True)
    known = entry.image_ids
    for name in TEXT:
        setattr(entry, name, text[name])
    entry.restored_from = version

    # media.delete_images() waits for this lock, and then finds the image in use.
    added = Image.objects.filter(site=entry.site_id, pk__in=entry.image_ids - known)
    list(added.select_for_update(no_key=True))

    # An open tab with the older text gets a conflict.
    entry.revision += 1
    entry.edited_by_id = user_id
    entry.save(update_fields=[*TEXT, "restored_from", "revision", "edited_by", "updated_at"])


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


def kept_images(site: Site) -> dict[tuple[type[Post | Page], int], set[int]]:
    """The numbers of the images in the published versions of each post and page of the site."""

    found = defaultdict(set)
    for model in (Post, Page):
        entries = model.everything.filter(site=site).order_by()
        published = EntryVersion.objects.filter(
            reason=Reason.PUBLISHED,
            revision__version__content_type=ContentType.objects.get_for_model(model),
            # reversion stores the number of an entry as text.
            revision__version__object_id__in=entries.values(key=Cast("pk", CharField())),
        )
        for pk, numbers in published.values_list("revision__version__object_id", "image_ids"):
            found[model, int(pk)].update(numbers)
    return found


def delete_with_entry(instance: Entry, **_kwargs: Any) -> None:
    """Receives post_delete, since reversion's versions have no foreign key to the entry."""

    Revision.objects.filter(version__in=versions(instance)).delete()
