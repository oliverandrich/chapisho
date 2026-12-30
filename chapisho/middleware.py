# SPDX-License-Identifier: AGPL-3.0-or-later
"""Selects the studio or a site by the request's host, and refuses every other host.

A blog may share the domain of the studio, which therefore stands below a path of its own there.

ALLOWED_HOSTS admits any host, since the sites' domains are in the database. This check takes its
place, so MIDDLEWARE lists it before everything that builds a URL from the host.
"""

from typing import cast
from urllib.parse import urlsplit

from django.conf import settings
from django.core.exceptions import ValidationError
from django.http import (
    HttpRequest,
    HttpResponse,
    HttpResponseNotFound,
    HttpResponsePermanentRedirect,
    HttpResponseRedirect,
)
from django.http.request import split_domain_port
from django.utils.cache import patch_cache_control
from django.utils.deprecation import MiddlewareMixin

from chapisho.hosts import HostField, normalize_host
from chapisho.models import Domain, Site

BLOG_URLCONF = "chapisho.blog_urls"
CERTIFICATE_PATH = "/tls/ask"
STUDIO_PATH = "/studio/"
# Browsers keep a permanent redirect for good, unless a header limits it.
# Two domains that trade places as the primary one would then redirect to each other,
# and so would two addresses of a post.
REDIRECT_SECONDS = 3600
# In development, runserver may name one of these instead of the studio's host.
LOOPBACK = ("127.0.0.1", "[::1]")


class SiteRequest(HttpRequest):
    """A request to a blog. HostMiddleware sets `current_site`."""

    current_site: Site


def is_studio(host: str) -> bool:
    return normalize_host(host) == normalize_host(urlsplit(settings.SITE_URL).hostname or "")


def find_domain(host: str) -> Domain | None:
    try:
        host = HostField().clean(host, None)
    except ValidationError:
        return None
    return Domain.objects.select_related("site").filter(host=host).first()


class HostMiddleware(MiddlewareMixin):
    def process_request(self, request: HttpRequest) -> HttpResponse | None:
        if request.path_info == CERTIFICATE_PATH:
            # Before the host check: Caddy asks under the container's name.
            return may_have_certificate(request.GET.get("domain", ""))

        # Raises DisallowedHost, a 400, for a malformed host.
        host, port = split_domain_port(request.get_host())
        is_studio_host = is_studio(host)
        if is_studio_host and f"{request.path_info}/".startswith(STUDIO_PATH):
            return None

        domain = find_domain(host)
        if domain is None:
            if is_studio_host:
                return None
            if settings.DEBUG and host in LOOPBACK:
                return HttpResponseRedirect(f"{settings.SITE_URL}{request.get_full_path()}")
            return HttpResponseNotFound("Unknown host.", content_type="text/plain")

        if not domain.is_primary:
            if primary := domain.site.primary_domain:
                return redirect_to(primary, request, port)

        cast(SiteRequest, request).current_site = domain.site
        request.urlconf = BLOG_URLCONF
        return None


def redirect_to(primary: Domain, request: HttpRequest, port: str) -> HttpResponse:
    scheme = "https" if settings.SECURE_SSL_REDIRECT else request.scheme
    host = f"{primary.host}:{port}" if port else primary.host

    return short_redirect(f"{scheme}://{host}{request.get_full_path()}", preserve_request=True)


def short_redirect(url: str, **options) -> HttpResponse:
    """A permanent redirect that browsers forget soon."""

    response = HttpResponsePermanentRedirect(url, **options)
    patch_cache_control(response, max_age=REDIRECT_SECONDS)
    return response


def may_have_certificate(host: str) -> HttpResponse:
    """Caddy's on_demand_tls asks here and requests a certificate only after a 200."""

    known = bool(host) and (is_studio(host) or find_domain(host) is not None)
    response = HttpResponse(status=200 if known else 404)
    patch_cache_control(response, no_store=True)
    return response
