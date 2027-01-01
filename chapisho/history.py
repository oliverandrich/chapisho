# SPDX-License-Identifier: AGPL-3.0-or-later
"""The page with the versions of a post or page. versions.py stores them."""

from dataclasses import dataclass
from datetime import date
from itertools import groupby
from typing import Any
from zoneinfo import ZoneInfo

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import HttpRequest, HttpResponse, QueryDict
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.safestring import SafeString
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST
from reversion.models import Version

from chapisho import content, images, locks
from chapisho.addresses import find_entry
from chapisho.comparison import (
    Comparison,
    compare,
    lead_to_blog,
    state_of_entry,
    state_of_version,
)
from chapisho.details import usable_images
from chapisho.lists import chosen
from chapisho.models import Entry, EntryVersion, Post, User
from chapisho.rights import Access, Right
from chapisho.studio import blog_url, site_page
from chapisho.versions import about, discard, holds, restore, versions
from chapisho.writing import editable, entries, entry_url, entry_view, refuse_held


@dataclass
class Row:
    """A version in the timeline."""

    version: Version
    url: str
    is_published: bool
    # None for somebody whose name the account may not see.
    editor: User | None


def version_url(
    entry: Entry, version: Version, name: str = "version", query: QueryDict | None = None
) -> str:
    kind = entry._meta.model_name
    args = [entry.site.slug, entry.pk, version.pk]
    return reverse(f"{name}_{kind}", args=args, query=query)


def is_published(version: Version) -> bool:
    return about(version).reason == EntryVersion.Reason.PUBLISHED


def editor_of(access: Access, version: Version) -> User | None:
    """Who published the version, or who saved it last.

    With ACCOUNT_IDENTITY=email a person without a name shows an address, for editors only.
    """

    user = version.revision.user
    may_see = access.may(Right.EDIT_OTHERS) or (user and user.pk == access.user_id)
    return user if may_see else None


def with_basis(request: HttpRequest, basis: str = "") -> QueryDict:
    """The filters of the list, and what the page compares a version to."""

    query = request.GET.copy()
    query.pop("compare", None)
    if basis:
        query["compare"] = basis
    return query


def timeline(
    request: HttpRequest, access: Access, entry: Entry, basis: str
) -> list[tuple[date, list[Row]]]:
    """The versions by the days on which they were written, the newest one first."""

    # The states are long, and only the open version needs its own.
    found = sorted(
        versions(entry).defer("serialized_data"),
        key=lambda version: (version.revision.date_created, version.pk),
        reverse=True,
    )
    zone = ZoneInfo(entry.site.time_zone)
    days = groupby(
        found, lambda version: timezone.localtime(version.revision.date_created, zone).date()
    )

    def row(version: Version) -> Row:
        url = version_url(entry, version, query=with_basis(request, basis))
        return Row(version, url, is_published(version), editor_of(access, version))

    return [(day, [row(version) for version in group]) for day, group in days]


def text_html(entry: Entry, version: Version) -> SafeString:
    held = version.field_dict
    state = content.with_cover(held["content"], held["cover"])
    html = content.render(state, images.pictures(entry.site, state), on_page=True, in_studio=True)
    return lead_to_blog(html, blog_url(entry.site, "/"))


def shown_version(access: Access, entry: Entry, version: Version) -> dict[str, Any]:
    """What the page shows of a version."""

    held = version.field_dict
    state = content.with_cover(held["content"], held["cover"])
    card = held["card_image_id"]
    shown = [state, content.with_cover({}, {"image": card})] if card else [state]
    pictures = images.pictures(entry.site, *shown)
    address = entry.address_with(held["slug"]) if held["slug"] else ""
    needed = set().union(*(content.image_ids(each) for each in shown))
    return {
        "version": version,
        "held": held,
        "editor": editor_of(access, version),
        # That of today, since a version does not hold it. Left out if it is the same person.
        "author": entry.author
        if access.may(Right.EDIT_OTHERS) and entry.author != version.revision.user
        else None,
        "status": Entry.Status(held["status"]).label,
        "address": address,
        # The blog redirects an older address, unless only a draft had it.
        "public_url": blog_url(entry.site, f"/{address}/")
        if address and find_entry(entry.site, address, with_unlisted=True) == entry
        else "",
        "card": pictures.get(card),
        "tag_names": about(version).tag_names,
        "reference_kind": Post.Reference(held["reference_kind"]).label
        if held.get("reference")
        else "",
        "lost_images": len(needed - pictures.keys()),
        "is_published": is_published(version),
        "is_present": holds(version, entry.draft),
    }


def comparison(
    entry: Entry, version: Version, basis: str, days: list[tuple[date, list[Row]]]
) -> Comparison | None:
    """What the version changed, or what changed since. The first one has nothing before it."""

    if basis == "present":
        return compare(entry.site, state_of_version(entry, version), state_of_entry(entry))

    order = [row.version for _day, rows in days for row in rows]
    older = order[order.index(version) + 1 :]
    if not older:
        return None
    return compare(entry.site, state_of_version(entry, older[0]), state_of_version(entry, version))


@entry_view
@never_cache
def show_versions(
    request: HttpRequest,
    access: Access,
    pk: int,
    model: type[Entry],
    version_pk: int | None = None,
) -> HttpResponse:
    """The timeline with one version, which is the newest one unless the address names another."""

    entry = editable(access, entries(access, model), pk)
    basis = chosen(request, "compare", {"before", "present"})
    days = timeline(request, access, entry, basis)
    if version_pk is None:
        version = days[0][1][0].version if days else None
    else:
        version = get_object_or_404(versions(entry), pk=version_pk)

    filters = with_basis(request)
    context = {
        "entry": entry,
        "days": days,
        "edit_url": entry_url("edit", entry, query=filters),
        "versions_url": entry_url("versions", entry, query=filters),
        "expiry_days": EntryVersion.EXPIRY_DAYS,
        # A phone shows either the timeline or the version.
        "is_chosen": version_pk is not None,
    }
    if entry.has_changes:
        context["discard_url"] = entry_url("discard", entry, query=filters)
    if version:
        context |= shown_version(access, entry, version)
        context["delete_url"] = version_url(entry, version, "delete_version", query=filters)
        context["restore_url"] = version_url(entry, version, "restore_version", query=filters)
        labels = [
            ("", _("Text")),
            ("before", _("Changes")),
            ("present", _("Compared with today")),
        ]
        context["views"] = [
            (version_url(entry, version, query=with_basis(request, name)), label, name == basis)
            for name, label in labels
        ]
        context["basis"] = basis
        if basis:
            context["comparison"] = comparison(entry, version, basis, days)
        else:
            context["html"] = text_html(entry, version)
    return site_page(request, access, "studio/versions.html", context)


@entry_view
@require_POST
def delete_version(
    request: HttpRequest, access: Access, pk: int, model: type[Entry], version_pk: int
) -> HttpResponse:
    """Deletes a version from writing. Those that readers saw are kept."""

    entry = editable(access, entries(access, model), pk)
    version = get_object_or_404(versions(entry), pk=version_pk)
    if is_published(version):
        raise PermissionDenied

    version.revision.delete()
    messages.success(request, _("The version is deleted."))
    return redirect(entry_url("versions", entry, query=request.GET))


def locked(access: Access, model: type[Entry], pk: int) -> Entry:
    return editable(access, entries(access, model).select_for_update(of=("self",)), pk)


@entry_view
@require_POST
@transaction.atomic
def restore_version(
    request: HttpRequest, access: Access, pk: int, model: type[Entry], version_pk: int
) -> HttpResponse:
    """Puts a version into the draft. Readers see it after publishing."""

    entry = locked(access, model, pk)
    if locks.is_held(entry.draft):
        return refuse_held(request, entry)

    version = get_object_or_404(versions(entry), pk=version_pk)

    number = version.field_dict["card_image_id"]
    has_card = not number or usable_images(access, entry).filter(pk=number).exists()
    restore(entry, version, access.user_id, with_card=has_card)

    message = _("This is an older version.")
    if entry.status == Entry.Status.PUBLISHED:
        message = _("This is an older version. Readers see it once you update.")
    if not has_card:
        message += " " + _("Its preview image is not available, so the present one stays.")
    messages.info(request, message)
    return redirect(entry_url("edit", entry, query=request.GET))


@entry_view
@require_POST
@transaction.atomic
def discard_changes(
    request: HttpRequest, access: Access, pk: int, model: type[Entry]
) -> HttpResponse:
    """Puts what readers see into the draft."""

    entry = locked(access, model, pk)
    if locks.is_held(entry.draft):
        return refuse_held(request, entry)

    if entry.has_changes:
        discard(entry, access.user_id)
        messages.success(request, _("The unpublished changes are discarded."))
    return redirect(entry_url("edit", entry, query=request.GET))
