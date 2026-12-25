# SPDX-License-Identifier: AGPL-3.0-or-later
"""The title of the page that a post answers, likes or shares.

Readers see it as the text of the link. Nothing else of the foreign page is stored.
"""

from http import HTTPStatus

from django.tasks import task

from chapisho import outbound
from chapisho.mentions import PAGE_TYPES
from chapisho.microformats import title_of
from chapisho.models import Post


@task
def load_title(pk: int, url: str) -> None:
    """Without a title the blog names the host, and the next publication tries again."""

    try:
        # A long page names its title at its start.
        answer = outbound.request(url, accept="text/html", is_cut=True)
    except outbound.FAILURES:
        return
    if answer.status != HTTPStatus.OK or answer.headers.get_content_type() not in PAGE_TYPES:
        return

    # The post may refer to another page by now.
    same = Post.objects.filter(pk=pk, reference=url)
    same.update(reference_title=title_of(answer.body, answer.headers))
