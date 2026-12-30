# SPDX-License-Identifier: AGPL-3.0-or-later
from collections.abc import AsyncIterator, Iterable, Iterator

from asgiref.sync import sync_to_async
from django.contrib.staticfiles.views import serve
from django.http import (
    Http404,
    HttpRequest,
    HttpResponse,
    HttpResponseBase,
    HttpResponseRedirect,
    StreamingHttpResponse,
)
from django.templatetags.static import static
from django.utils.cache import patch_cache_control


def closed(request: HttpRequest) -> HttpResponseBase:
    """Takes the place of a package's page that the project does not offer."""

    raise Http404


def studio_robots(request: HttpRequest) -> HttpResponseBase:
    """Search engines find nothing in the studio. Each blog has a robots.txt of its own."""

    return HttpResponse("User-agent: *\nDisallow: /\n", content_type="text/plain")


def favicon(request: HttpRequest) -> HttpResponseBase:
    """Safari asks for /favicon.ico whatever the page links.

    Temporary, since the hashed name of the static file changes with the icon.
    """

    return HttpResponseRedirect(static("images/favicon.ico"))


async def serve_static(request: HttpRequest, path: str) -> HttpResponseBase:
    """staticfiles' serve() for DEBUG, with a body Django's ASGI handler streams without a warning.

    serve() answers with a FileResponse over a synchronous file iterator, and the handler warns
    about every such response. asgi.py serves STATIC_ROOT outside DEBUG.
    """

    response = await sync_to_async(serve)(request, path)

    # serve() sends Last-Modified without Cache-Control, so a browser may reuse a file
    # heuristically, such as tailwind.css after a rebuild. A 304 keeps revalidation cheap.
    # mise run runserver passes --nostatic, so runserver leaves /static/ to this view.
    patch_cache_control(response, no_cache=True)
    # As servestatic and Caddy do. The frame of a block for HTML has no origin, and loads the font
    # of the theme only with this header.
    response["Access-Control-Allow-Origin"] = "*"

    if isinstance(response, StreamingHttpResponse):
        content = response.streaming_content
        if isinstance(content, Iterable):
            response.streaming_content = _read(iter(content))

    return response


async def _read(chunks: Iterator[bytes]) -> AsyncIterator[bytes]:
    # Each read runs in a thread; the file object stays on the response, which closes it.
    while (chunk := await sync_to_async(_next)(chunks)) is not None:
        yield chunk


def _next(chunks: Iterator[bytes]) -> bytes | None:
    return next(chunks, None)
