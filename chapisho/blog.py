# SPDX-License-Identifier: AGPL-3.0-or-later
"""The public pages of a site."""

from django.http import HttpResponse
from django.template.loader import render_to_string

from chapisho.middleware import SiteRequest


def home(request: SiteRequest) -> HttpResponse:
    site = request.current_site
    # Plain values, never the model: uploaded themes will render these pages.
    # Without the request, since the context processors would add it and the account.
    context = {"site": {"name": site.name, "language": site.language}}
    return HttpResponse(render_to_string("blog/home.html", context))
