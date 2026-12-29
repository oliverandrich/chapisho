# SPDX-License-Identifier: AGPL-3.0-or-later
"""The title of the page that a post answers, likes or shares.

Readers see it as the text of the link. Nothing else of the foreign page is stored.
"""

from http import HTTPStatus

from django.tasks import task

from chapisho import outbound, page_cache
from chapisho.mentions import PAGE_TYPES
from chapisho.microformats import title_of
from chapisho.models import Post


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
        # The post may refer to another page by now.
        found = Post.objects.filter(pk=pk, reference=url)
        found.update(reference_title=title)
        # update() sends no signal.
        page_cache.renew_entries(found)
