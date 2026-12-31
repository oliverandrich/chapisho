# SPDX-License-Identifier: AGPL-3.0-or-later
"""The way of a post or page to its readers: details, review, publication and back."""

from functools import partial

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import HttpRequest, HttpResponse, HttpResponseBadRequest
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views.decorators.http import require_POST

from chapisho import content, crossposting, media, page_cache, passwords, versions
from chapisho.forms import DetailsForm, details_version
from chapisho.lists import selected
from chapisho.models import Entry, Image, Post, Site
from chapisho.references import load_title
from chapisho.rights import Access
from chapisho.writing import (
    details_form,
    editable,
    editor_page,
    entries,
    entry_view,
    list_url,
)

Status = Entry.Status


def possible_actions(access: Access, entry: Entry) -> set[str]:
    """What the account may do with an entry it may edit."""

    actions = {"save", "trash"}
    if entry.status == Status.DRAFT:
        actions.add("submit")
    if entry.status == Status.REVIEW or access.may_publish(entry):
        actions.add("draft")
    if access.may_publish(entry):
        actions.add("publish")
    return actions


def check_alt_texts(access: Access, entry: Entry) -> None:
    """Raises ValidationError if the site requires alt texts and an image of the entry has none."""

    if not access.site.requires_alt_texts:
        return

    placed = content.placed_image_ids(entry.draft.shown_content)
    missing = Image.objects.filter(site=access.site, pk__in=placed, alt="")
    count = missing.count()
    if not count:
        return

    text = ngettext(
        "%(number)s image has no alt text yet.", "%(number)s images have no alt text yet.", count
    )
    message = text % {"number": count}
    # The editor shows no label on the image of somebody else, and the dialog may be locked.
    is_foreign = missing.exclude(pk__in=access.images().values("pk")).exists()
    if is_foreign or not all(media.may_edit_texts(access, image) for image in missing):
        message += " " + _("You may not edit all of them. Please ask an editor.")
    raise ValidationError(message)


@transaction.atomic
def change(access: Access, entry: Entry, form: DetailsForm, action: str) -> str:
    """Apply the details and the action, and return a message about it.

    Raises ValidationError and changes nothing if a detail or the text does not admit it.
    """

    draft = entry.draft
    versions.record_seen(entry)
    # The text that somebody publishes gets a version below.
    if action != "publish":
        versions.record_before_change(entry)

    details = form.cleaned_data
    if isinstance(entry, Post):
        if entry.reference != details["reference"]:
            entry.reference_title = ""
        entry.reference = details["reference"]
        # Missing for a link, which keeps its own.
        kind = details.get("reference_kind", entry.reference_kind)
        entry.reference_kind = kind or Post.Reference.REPLY
        # Missing for those who may not publish.
        if visibility := details.get("visibility"):
            entry.set_unlisted(is_unlisted=visibility == "unlisted")
            if entry.is_unlisted:
                entry.password = passwords.changed(entry.password, details)
        # Both are missing where they have no meaning.
        entry.mastodon_text = details.get("mastodon_text", entry.mastodon_text)
        entry.shares_on_mastodon = details.get("shares_on_mastodon", entry.shares_on_mastodon)
        if entry.kind == Post.Kind.LINK and action == "publish" and not draft.title:
            # Readers need something to click.
            draft.title = entry.reference_name

    if action in {"publish", "submit"} and content.is_empty(draft.content):
        if isinstance(entry, Post):
            text = _("There is nothing to publish yet. A post needs a text, an image or a video.")
            raise ValidationError(text)
        if not draft.title:
            raise ValidationError(_("There is nothing to publish yet."))
    if action in {"publish", "submit"}:
        check_alt_texts(access, entry)

    entry.restored_from = None
    entry.card_is_drawn = details["card_is_drawn"]
    entry.card_image = None if entry.card_is_drawn else details["card_image"]
    entry.share_title = details["share_title"]
    entry.share_description = details["share_description"]

    # Missing for those who may not publish.
    date = details.get("published_at")
    is_first = entry.status != Status.PUBLISHED
    if isinstance(entry, Post):
        entry.set_tags(details["tags"])
        former = entry.series_id
        entry.set_series(details["series"])
        if former and former != entry.series_id and entry.updated_at:
            # Saving the post renews its new series alone.
            page_cache.renew_entries(Post.objects.filter(series=former))
    if details["slug"] or action == "publish":
        entry.take_address(details["slug"])
    elif is_first:
        entry.slug = ""

    if access.may_publish(entry) and (is_first or date):
        entry.move_to(date)

    # The lists hide entries with revision 0, and a task deletes them.
    draft.revision = max(draft.revision, 1)
    draft.edited_by_id = access.user_id
    draft.save()

    match action:
        case "publish":
            entry.publish(date)
            versions.record_seen(entry)
            if isinstance(entry, Post) and entry.reference and not entry.reference_title:
                # The task may start before this transaction ends.
                transaction.on_commit(partial(load_title.enqueue, entry.pk, entry.reference))
            if entry.is_scheduled:
                return _("The publication is planned.")
            if is_first and isinstance(entry, Post) and entry.is_unlisted:
                if entry.password:
                    return _("Published. Only people with the link and the password can read it.")
                return _("Published. Only people with the link can read it.")
            return _("Published.") if is_first else _("Updated. Readers see the new text.")
        case "submit":
            entry.status = Status.REVIEW
            entry.save()
            return _("Submitted for review. You can go on writing.")
        case "draft":
            entry.status = Status.DRAFT
            entry.save()
            return _("This is a draft again.")
        case _other:
            entry.save()
            # Readers see new details at once.
            versions.record_seen(entry)
            return _("Saved.")


def trash_message(number: int) -> str:
    text = ngettext(
        "%(number)s entry is in the trash.", "%(number)s entries are in the trash.", number
    )
    return text % {"number": number}


def lock_site(access: Access) -> None:
    """Take this lock before those of the entries.

    A change also touches the other parts of a series. Two of them that are saved at once would
    otherwise wait for each other.
    """

    Site.objects.select_for_update(no_key=True).get(pk=access.site.pk)


@entry_view
@require_POST
@transaction.atomic
def change_entries(request: HttpRequest, access: Access, model: type[Entry]) -> HttpResponse:
    """Moves the selected entries into the trash, or changes those that are there."""

    action = request.POST.get("action")
    if action not in {"trash", "restore", "delete"}:
        return HttpResponseBadRequest("Unknown action.")

    lock_site(access)
    listed = entries(access, model) if action == "trash" else access.trashed(model)
    found = listed.filter(pk__in=selected(request)).select_for_update(of=("self",))
    chosen = [entry for entry in found if access.may_edit(entry)]
    back = redirect(list_url(access.site, model, query=request.GET))
    if not chosen:
        return back

    same = model.everything.filter(pk__in=[entry.pk for entry in chosen])
    match action:
        case "trash":
            same.trash()
            page_cache.renew_entries(chosen)
            message = trash_message(len(chosen))
        case "restore":
            for entry in chosen:
                if entry.restore():
                    text = _("“%(entry)s” has the address %(address)s now. The old one is taken.")
                    messages.info(request, text % {"entry": entry, "address": entry.address})
            text = ngettext(
                "%(number)s entry is back.", "%(number)s entries are back.", len(chosen)
            )
            message = text % {"number": len(chosen)}
        case _delete:
            same.delete()
            text = ngettext(
                "%(number)s entry is deleted.", "%(number)s entries are deleted.", len(chosen)
            )
            message = text % {"number": len(chosen)}

    messages.success(request, message)
    return back


@entry_view
@transaction.atomic
def change_entry(request: HttpRequest, access: Access, pk: int, model: type[Entry]) -> HttpResponse:
    """The buttons of the editor's panel. The editor saves the text before it sends the form."""

    edit_url = reverse(
        f"edit_{model._meta.model_name}", args=[access.site.slug, pk], query=request.GET
    )
    if request.method != "POST":
        # The login returns here with GET, and so does the address bar after a refused form.
        return redirect(edit_url)

    lock_site(access)
    entry = editable(access, entries(access, model).select_for_update(of=("self",)), pk)
    action = request.POST.get("action", "")
    if action not in {"save", "submit", "draft", "publish", "trash"}:
        return HttpResponseBadRequest("Unknown action.")
    if action not in possible_actions(access, entry):
        raise PermissionDenied

    if action == "trash":
        model.objects.filter(pk=pk).trash()
        page_cache.renew_entries([entry])
        messages.success(request, trash_message(1))
        return redirect(list_url(access.site, model, query=request.GET))

    shown = (request.POST.get("revision"), request.POST.get("version"))
    if shown != (str(entry.draft.revision), details_version(entry)):
        # The form would publish a text or replace details that this person has not seen.
        message = _("Somebody changed this in another window. Here is the newer version.")
        messages.error(request, message)
        return redirect(edit_url)

    with timezone.override(access.site.time_zone):
        form = details_form(access, entry, request.POST)
        if form.is_valid():
            try:
                message = change(access, entry, form, action)
            except ValidationError as error:
                form.add_error(None, error)
            else:
                if isinstance(entry, Post):
                    crossposting.plan(entry)
                messages.success(request, message)
                return redirect(edit_url)

        # The refused change may have altered the instance.
        entry.refresh_from_db()
        return editor_page(request, access, entry, form)
