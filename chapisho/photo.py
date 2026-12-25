# SPDX-License-Identifier: AGPL-3.0-or-later
"""The photo of a person. It belongs to the account, not to a site."""

from functools import partial
from typing import cast

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from chapisho import cards
from chapisho.forms import PhotoForm
from chapisho.models import User


@login_required
def photo(request: HttpRequest) -> HttpResponse:
    is_sent = request.method == "POST"
    form = PhotoForm(request.POST, request.FILES) if is_sent else PhotoForm()
    if form.is_valid():
        change_photo(cast(User, request.user), form.cleaned_data["photo"])
        messages.success(request, _("Saved."))
        return redirect("photo")

    return render(request, "studio/photo.html", {"form": form})


@login_required
@require_POST
def remove_photo(request: HttpRequest) -> HttpResponse:
    change_photo(cast(User, request.user), None)
    messages.success(request, _("Deleted."))
    return redirect("photo")


@transaction.atomic
def change_photo(user: User, file: ContentFile | None) -> None:
    # Of two uploads at once, the second one deletes the file of the first.
    account = User.objects.select_for_update().get(pk=user.pk)
    former = account.photo.name
    if file:
        account.photo.save("photo.jpg", file, save=False)
    else:
        account.photo = ""
    account.save(update_fields=["photo"])

    if former:
        transaction.on_commit(partial(delete_files, former))


def delete_files(name: str) -> None:
    """Delete a photo and the cards that show it."""

    default_storage.delete(name)
    cards.delete_with_photo(name)


def delete_with_account(sender, instance: User, **_kwargs) -> None:
    """Receives post_delete."""

    if instance.photo.name:
        transaction.on_commit(partial(delete_files, instance.photo.name))
