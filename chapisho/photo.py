# SPDX-License-Identifier: AGPL-3.0-or-later
"""The photo of a person. It belongs to the account, not to a site."""

from functools import partial

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import transaction

from chapisho import cards
from chapisho.models import User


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
