# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a page of another site says about itself, which the server reads once for the editor.

Readers get the image from the blog, so the other site learns nothing about them.
"""

import time
from http import HTTPStatus
from typing import Any

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError
from django.http import Http404, HttpRequest, JsonResponse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from chapisho import images, outbound
from chapisho.mentions import PAGE_TYPES
from chapisho.microformats import Preview, preview_of
from chapisho.outbound import FAILURES
from chapisho.rights import Access, Right, site_view

MAX_BYTES = 10 * 1024 * 1024
# For the page and its image together.
SECONDS = 15


def read_page(url: str, deadline: float) -> Preview:
    """The words of the page at `url`. Raises one of FAILURES if there is none."""

    # The head of a long page says enough.
    seconds = outbound.remaining(deadline)
    answer = outbound.request(url, accept="text/html", seconds=seconds, is_cut=True)
    if answer.status != HTTPStatus.OK or answer.headers.get_content_type() not in PAGE_TYPES:
        raise OSError("There is no page at this address.")

    return preview_of(answer.body, answer.headers, answer.url)


def read_image(address: str, deadline: float) -> bytes:
    """The image that a page or a post names, or no bytes without a usable one."""

    if not address:
        return b""

    try:
        seconds = outbound.remaining(deadline)
        found = outbound.request(address, seconds=seconds, limit=MAX_BYTES)
    except FAILURES:
        return b""
    return found.body if found.status == HTTPStatus.OK else b""


@site_view(Right.WRITE)
@require_POST
def load_bookmark(request: HttpRequest, access: Access) -> JsonResponse:
    """Stores the image like an upload, and answers with what the block needs."""

    outbound.release_connection()
    deadline = time.monotonic() + SECONDS
    try:
        preview = read_page(request.POST.get("url", ""), deadline)
    except FAILURES:
        message = _("The page could not be loaded. You can write the title yourself.")
        return JsonResponse({"message": message}, status=400)

    words = {"title": preview.title, "description": preview.description, "site": preview.site}
    image = store_image(access, preview.title, read_image(preview.image, deadline))
    return JsonResponse(words | image, status=201 if image["image"] else 200)


def store_image(access: Access, title: str, data: bytes, *, alt: str = "") -> dict[str, Any]:
    """Stores the image of another site. Returns the number 0 without a usable one."""

    if not data:
        return {"image": 0}

    # A file name has no slash, and store() keeps the end of a long one.
    upload = SimpleUploadedFile(f"{title.replace('/', ' ')[:90] or 'page'}.jpg", data)
    try:
        image = images.store(access, upload, alt=alt, is_fetched=True)
    except IntegrityError as error:
        raise Http404("The site or the account was deleted meanwhile.") from error
    except ValidationError:
        # Such as an SVG. The words are worth a card.
        return {"image": 0}

    return {"image": image.pk} | images.block_data(images.picture(image))
