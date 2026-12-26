# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a page of another site says about itself, which the server reads once for the editor.

Readers get the image from the blog, so the other site learns nothing about them.
"""

import time
from http import HTTPStatus
from typing import cast

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, connection
from django.http import Http404, HttpRequest, JsonResponse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from chapisho import images, outbound
from chapisho.mentions import PAGE_TYPES
from chapisho.microformats import Preview, preview_of
from chapisho.models import User
from chapisho.outbound import FAILURES
from chapisho.rights import Access, Right, site_view

MAX_BYTES = 10 * 1024 * 1024
# For the page and its image together.
SECONDS = 15


def fetch(url: str) -> tuple[Preview, bytes]:
    """The words of the page at `url` and its image, or no bytes without a usable one.

    Raises one of FAILURES if there is no page.
    """

    deadline = time.monotonic() + SECONDS
    # The head of a long page says enough.
    seconds = outbound.remaining(deadline)
    answer = outbound.request(url, accept="text/html", seconds=seconds, is_cut=True)
    if answer.status != HTTPStatus.OK or answer.headers.get_content_type() not in PAGE_TYPES:
        raise OSError("There is no page at this address.")

    preview = preview_of(answer.body, answer.headers, answer.url)
    if not preview.image:
        return preview, b""

    try:
        seconds = outbound.remaining(deadline)
        found = outbound.request(preview.image, seconds=seconds, limit=MAX_BYTES)
    except FAILURES:
        return preview, b""
    return preview, found.body if found.status == HTTPStatus.OK else b""


@site_view(Right.WRITE)
@require_POST
def load_bookmark(request: HttpRequest, access: Access) -> JsonResponse:
    """Stores the image like an upload, and answers with what the block needs."""

    # A slow page would keep the connection from other requests. The next query opens one.
    if not connection.in_atomic_block:
        connection.close()
    try:
        preview, data = fetch(request.POST.get("url", ""))
    except FAILURES:
        message = _("The page could not be loaded. You can write the title yourself.")
        return JsonResponse({"message": message}, status=400)

    words = {"title": preview.title, "description": preview.description, "site": preview.site}
    if not data:
        return JsonResponse(words | {"image": 0})

    # A file name has no slash, and store() keeps the end of a long one.
    upload = SimpleUploadedFile(f"{preview.title.replace('/', ' ')[:90] or 'page'}.jpg", data)
    try:
        image = images.store(access.site, cast(User, request.user), upload)
    except IntegrityError as error:
        raise Http404("The site or the account was deleted meanwhile.") from error
    except ValidationError:
        # Such as an SVG. The words are worth a card.
        return JsonResponse(words | {"image": 0})

    details = {"image": image.pk} | images.block_data(images.picture(image))
    return JsonResponse(words | details, status=201)
