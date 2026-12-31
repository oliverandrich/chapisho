# SPDX-License-Identifier: AGPL-3.0-or-later
"""The details in the panel of the editor. They save themselves into the draft."""

from typing import Any

from django.db.models import Q, QuerySet
from django.http import QueryDict
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.translation import gettext as _

from chapisho import passwords
from chapisho.forms import DetailsForm
from chapisho.models import Draft, Entry, Image, Post, PostDraft, Series, Site, clean_name
from chapisho.rights import Access, Right


def lock_site(access: Access) -> None:
    """Take this lock before those of the entries.

    A change also touches the other parts of a series. Two of them that are saved at once would
    otherwise wait for each other.
    """

    Site.objects.select_for_update(no_key=True).get(pk=access.site.pk)


def usable_images(access: Access, entry: Entry) -> QuerySet[Image]:
    """The images that may stand for the entry: those of the account and those it shows anyway."""

    shown = entry.draft.shown_image_ids
    own = Q(pk__in=access.images().values("pk"))
    return Image.objects.filter(own | Q(site=access.site, pk__in=shown))


def usable_series(access: Access, entry: Entry) -> QuerySet[Series]:
    """The series to choose from. The name of one with hidden posts alone would tell about them.

    A series without posts was left for everybody to choose. Drafts do not count as posts of it.
    """

    found = Series.objects.filter(site=access.site)
    if access.may(Right.EDIT_OTHERS) or not isinstance(entry, Post):
        return found

    public = Post.objects.filter(site=access.site).public()
    seen = access.posts().values("pk").union(public.values("pk"))
    # The relation includes the trash.
    is_seen = Q(parts__in=seen) | Q(parts__isnull=True) | Q(pk=entry.draft.series_id)
    return found.filter(is_seen).distinct()


def details_form(access: Access, entry: Entry, data: QueryDict | None = None) -> DetailsForm:
    """The form of the panel."""

    return DetailsForm(
        data,
        entry=entry,
        may_publish=access.may_publish(entry),
        usable_images=usable_images(access, entry),
        usable_series=usable_series(access, entry),
    )


def store_details(draft: Draft, details: dict[str, Any]) -> None:
    """Put cleaned fields of a DetailsForm into the draft, without saving it.

    A missing one keeps its value: the account may not change it, or its input was refused.
    """

    for name in ("slug", "published_at", "share_title", "share_description"):
        if name in details:
            setattr(draft, name, details[name])
    draft.card_is_drawn = details.get("card_is_drawn", draft.card_is_drawn)
    draft.card_image = None if draft.card_is_drawn else details.get("card_image", draft.card_image)
    if not isinstance(draft, PostDraft):
        return

    if "reference" in details and draft.reference != details["reference"]:
        draft.reference = details["reference"]
        draft.reference_title = ""
    draft.reference_kind = (
        details.get("reference_kind", draft.reference_kind) or Post.Reference.REPLY
    )
    if "tags" in details:
        draft.set_tags(details["tags"])
    if "series" in details:
        series = details["series"]
        draft.series = series if isinstance(series, Series) else None
        draft.new_series = clean_name(series) if isinstance(series, str) else ""

    if visibility := details.get("visibility"):
        draft.is_unlisted = visibility == "unlisted"
    # It stays while the choice is another one. Only the publication of a public post drops it.
    if "password" in details or "removes_password" in details:
        given = {"password": "", "removes_password": False} | details
        draft.password = passwords.changed(draft.password, given)
    if draft.is_unlisted and not draft.entry.secret:
        # The panel shows the address that the link will have.
        draft.entry.add_secret()
        draft.entry.save(update_fields=["secret"])

    draft.mastodon_text = details.get("mastodon_text", draft.mastodon_text)
    draft.shares_on_mastodon = details.get("shares_on_mastodon", draft.shares_on_mastodon)


def store_changed(access: Access, entry: Entry, sent: str) -> dict[str, str]:
    """Put what somebody changed in the panel into the draft, without saving it.

    Returns the message for each refused field, which keeps its stored value.
    """

    with timezone.override(access.site.time_zone):
        form = details_form(access, entry, QueryDict(sent))
        form.is_valid()

    changed = set(form.changed_data)
    if "new_series" in changed:
        # The form returns the name as the series.
        changed.add("series")
    refused = set(form.errors)
    if "new_series" in refused:
        refused.add("series")
    stored = changed - refused
    store_details(entry.draft, {name: form.cleaned_data[name] for name in stored})

    errors = {name: str(found[0]) for name, found in form.errors.items()}
    if "new_series" in errors and not form["new_series"].value():
        # Somebody has just chosen a new one, and its name comes next.
        del errors["new_series"]
    slug = entry.draft.slug
    if "slug" not in errors and slug and entry.is_taken(slug):
        # Only the publication refuses it. It may be free by then.
        errors["slug"] = _("Another post or page has this address.")
    return errors


def state_of(draft: Draft) -> dict[str, Any]:
    """Everything that a change of the text or the details can change."""

    state = {field.attname: getattr(draft, field.attname) for field in draft._meta.concrete_fields}
    if isinstance(draft, PostDraft):
        state["tags"] = {tag.pk for tag in draft.tags.all()}
    return state


def state_badges(entry: Entry) -> str:
    """The HTML for the header of the editor."""

    return render_to_string("studio/_state.html", {"entry": entry})
