# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the studio's lists with a search and filters share. The address holds the filters."""

import re
from collections.abc import Callable, Iterable
from functools import wraps
from urllib.parse import urlencode

from django.http import HttpRequest, HttpResponse, QueryDict


def with_query(url: str, query: str) -> str:
    return f"{url}?{query}" if query else url


def with_filters(request: HttpRequest, url: str) -> str:
    """`url` with the filters of the list, so that the page there can lead back to them."""

    return with_query(url, request.GET.urlencode())


def filtered(view: Callable[..., HttpResponse]) -> Callable[..., HttpResponse]:
    """Drops the empty fields of the form with the filters, so that no link repeats them."""

    @wraps(view)
    def wrapper(request: HttpRequest, *args, **kwargs) -> HttpResponse:
        if "" not in request.GET.values():
            return view(request, *args, **kwargs)

        given = [(name, value) for name, value in request.GET.items() if value]
        request.GET = QueryDict(urlencode(given))
        response = view(request, *args, **kwargs)
        # htmx shows this address instead of the one with the empty fields.
        response["HX-Replace-Url"] = with_filters(request, request.path)
        return response

    return wrapper


def search_words(request: HttpRequest) -> str:
    # PostgreSQL stores no NUL and refuses a query with one.
    return request.GET.get("q", "").replace("\0", "").strip()


def selected(request: HttpRequest) -> list[int]:
    """The keys of the rows somebody selected with _select.html."""

    values = request.POST.getlist("selected")
    return [int(value) for value in values if re.fullmatch(r"[0-9]{1,18}", value)]


def chosen(request: HttpRequest, name: str, values: Iterable[str]) -> str:
    """The filter `name`, or an empty string for a value that the list does not know."""

    value = request.GET.get(name, "")
    return value if value in values else ""
