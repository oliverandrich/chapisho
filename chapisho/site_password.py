# SPDX-License-Identifier: AGPL-3.0-or-later
"""The password in front of a whole blog. Every page asks for it that is no exception here."""

from collections.abc import Callable
from http import HTTPStatus
from typing import Any, cast

from django.conf import settings
from django.http import HttpRequest, HttpResponse, HttpResponseNotFound
from django.shortcuts import redirect
from django.utils.cache import add_never_cache_headers
from django.utils.deprecation import MiddlewareMixin

from chapisho import addresses, blog, passwords
from chapisho.middleware import SiteRequest
from chapisho.models import Post, Site

# The names of the routes in blog_urls.py. Robots have to learn that they must not list the blog,
# and a link to a preview is the way in by itself.
OPEN = {"robots", "preview", "theme_preview", "theme_asset"}
# Programs cannot enter a password, and a browser that knows it needs none of these.
CLOSED = {
    *("atom", "kind_atom", "tag_atom", "author_atom"),
    *("json", "kind_json", "tag_json", "author_json"),
    *("sitemap", "llms", "entry_markdown", "webmention", "site_card", "tag_card"),
    *("series_card", "author_card"),
    "favicon",
}
# Open for posts that only their link reaches, with a password of their own or without one.
FOR_UNLISTED = {"entry", "entry_card"}


def is_file(request: HttpRequest) -> bool:
    """Whether Django serves a file, such as the styles of the form. In production it does not."""

    return request.path.startswith((settings.STATIC_URL, settings.MEDIA_URL))


def is_unlisted(site: Site, address: str) -> bool:
    found = addresses.find_entry(site, address, with_unlisted=True)
    return isinstance(found, Post) and found.is_unlisted


class SitePasswordMiddleware(MiddlewareMixin):
    """Stands before CsrfViewMiddleware, since the form carries no token, see markdown_pages.py."""

    def process_view(
        self, request: HttpRequest, view: Callable, args: tuple, kwargs: dict[str, Any]
    ) -> HttpResponse | None:
        site = getattr(request, "current_site", None)
        if site is None or is_file(request) or request.resolver_match is None:
            return None

        name = request.resolver_match.url_name
        if not site.password:
            # The form was still open when the blog lost its password. Only these take a POST.
            is_form = request.method == "POST" and name not in {"entry", "webmention", *OPEN}
            return redirect(request.path) if is_form else None
        if name in OPEN:
            return None
        if name in CLOSED:
            return HttpResponseNotFound(content_type="text/plain")
        if name in FOR_UNLISTED and is_unlisted(site, kwargs["address"]):
            return None
        if name == "entry_card":
            return HttpResponseNotFound(content_type="text/plain")
        if request.method != "POST" and passwords.is_known(request, site):
            return None

        is_gone = name == "entry" and addresses.is_withdrawn(site, kwargs["address"])
        status = HTTPStatus.GONE if is_gone else HTTPStatus.OK
        return blog.password_page(cast(SiteRequest, request), site, status=status)

    def process_response(self, request: HttpRequest, response: HttpResponse) -> HttpResponse:
        site = getattr(request, "current_site", None)
        if site is not None and site.password and not is_file(request):
            add_never_cache_headers(response)
            blog.unlisted(response)
        return response
