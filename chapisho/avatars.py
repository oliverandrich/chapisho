# SPDX-License-Identifier: AGPL-3.0-or-later
"""Copies of the pictures of people who replied on Mastodon.

A blog shows no image of another server, which would learn about the readers.
"""

import time
from functools import partial

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.db.models import Exists, OuterRef
from django.tasks import task

from chapisho import cards, page_cache
from chapisho.bookmarks import read_image
from chapisho.forms import clean_image
from chapisho.models import Avatar, Mention, Post

SECONDS = 20
# Twice the size in the themes, for sharp screens.
SIDE = 96


@task(priority=-10)
def fetch_avatar(site: int, person: str, address: str) -> None:
    """Store a copy of the picture. After a failure, the next look at the status asks again."""

    if Avatar.objects.filter(site=site, person=person, address=address).exists():
        return
    data = read_image(address, time.monotonic() + SECONDS)
    if not data:
        return
    try:
        cleaned = clean_image(SimpleUploadedFile("avatar", data), 1, 1)
    except ValidationError:
        return

    square = cards.cropped(cleaned.file.read(), (SIDE, SIDE))
    file = ContentFile(cards.jpeg(square), "avatar.jpg")
    replies = Mention.objects.filter(site=site, person=person, kind=Mention.Kind.REPLY)
    shown = replies.filter(status=Mention.Status.SHOWN)
    entries = set(Post.everything.select_related("site").filter(mentions__in=shown))
    # The old picture is deleted at once, so no file of a page may name it any longer.
    is_replaced = Avatar.objects.filter(site=site, person=person).exists()
    try:
        with page_cache.dropping_entries(entries, at_once=is_replaced):
            former = Avatar.objects.select_for_update().filter(site=site, person=person).first()
            if former:
                transaction.on_commit(partial(default_storage.delete, str(former.file)))
            avatar = former or Avatar(site_id=site, person=person)
            avatar.address, avatar.file = address, file
            avatar.save()
    except IntegrityError:
        # Another worker was faster, or the site is gone.
        return


def prune_avatars() -> None:
    """Delete those of people without a reply. The row of a deleted reply names nobody."""

    replies = Mention.objects.filter(
        site=OuterRef("site"), person=OuterRef("person"), kind=Mention.Kind.REPLY
    )
    Avatar.objects.filter(~Exists(replies)).delete()


def delete_file(sender, instance: Avatar, **_kwargs) -> None:
    """Receives post_delete."""

    transaction.on_commit(partial(default_storage.delete, str(instance.file)))
