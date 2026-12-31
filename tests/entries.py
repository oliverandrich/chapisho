# SPDX-License-Identifier: AGPL-3.0-or-later
"""Posts and pages for the tests."""

from typing import Any

from model_bakery import baker

from chapisho.models import TEXT, Entry


def make_entry[T: Entry](model: type[T], **fields: Any) -> T:
    """An entry with these fields for its readers. A name like `draft__title` is one of its draft.

    The draft takes the details over, such as the address. What the entry lacks, such as a site,
    comes from baker.
    """

    prefix = "draft__"
    names = [name for name in fields if name.startswith(prefix)]
    draft = {name.removeprefix(prefix): fields.pop(name) for name in names}

    entry = baker.make(model, **fields)
    details = {*model.COPIED, "card_image", "reference_title", "series"} - {*TEXT}
    draft = {name: fields[name] for name in details & fields.keys()} | draft
    if draft:
        for name, value in draft.items():
            setattr(entry.draft, name, value)
        entry.draft.save()
    return entry


def update_draft(entry: Entry, **fields: Any) -> None:
    """Change the draft in the database alone, such as for an older date."""

    type(entry.draft)._default_manager.filter(pk=entry.pk).update(**fields)


def save_both(entry: Entry) -> None:
    """Save what a test changed for the readers, and let the draft take it over."""

    entry.save()
    text = {name: getattr(entry.draft, name) for name in TEXT}
    entry.reset_draft()
    for name, value in text.items():
        setattr(entry.draft, name, value)
    entry.draft.save()
