# SPDX-License-Identifier: AGPL-3.0-or-later
"""The title of the page that a post answers, likes or shares.

Readers see it as the text of the link. Nothing else of the foreign page is stored.
"""

from http import HTTPStatus

from django.db import transaction
from django.tasks import task

from chapisho import outbound
from chapisho.mentions import PAGE_TYPES
from chapisho.microformats import title_of
from chapisho.models import Post, PostDraft


def title_at(url: str) -> str:
    """What the page at `url` calls itself, or an empty string without a page or a title."""

    try:
        # A long page names its title at its start.
        answer = outbound.request(url, accept="text/html", is_cut=True)
    except outbound.FAILURES:
        return ""
    if answer.status != HTTPStatus.OK or answer.headers.get_content_type() not in PAGE_TYPES:
        return ""
    return title_of(answer.body, answer.headers)


@task
def load_title(pk: int, url: str) -> None:
    """Without a title the blog names the host, and the next publication tries again."""

    if title := title_at(url):
        with transaction.atomic():
            # The post may refer to another page by now, and somebody may be writing in it.
            found = Post.objects.select_for_update(no_key=True).filter(pk=pk, reference=url)
            for post in found:
                post.reference_title = title
                post.save(update_fields=["reference_title"])
            for draft in PostDraft.objects.filter(entry=pk, reference=url):
                draft.reference_title = title
                draft.save(update_fields=["reference_title"])
