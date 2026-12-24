# SPDX-License-Identifier: AGPL-3.0-or-later
"""The studio, where people write and manage their sites."""

from dataclasses import dataclass
from typing import cast
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _

from chapisho.models import Domain, Membership, Site, User
from chapisho.rights import Access, site_view

LAST_SITE_KEY = "studio.last_site"


@dataclass(frozen=True)
class NavigationItem:
    label: str
    icon: str
    url: str


def navigation(access: Access) -> list[NavigationItem]:
    """The pages of a site that the account may open."""
    return [
        NavigationItem(_("Overview"), "home", reverse("site", args=[access.site.slug])),
    ]


def site_page(request: HttpRequest, access: Access, template: str, context: dict) -> HttpResponse:
    """Renders a page of the studio with the site's navigation around it."""
    user = cast(User, request.user)
    frame = {
        "site": access.site,
        "sites": Site.objects.all().visible_to(user),
        "navigation": navigation(access),
    }
    return render(request, template, frame | context)


def blog_address(domain: Domain) -> str:
    """The blog's URL. In development it shares the scheme and the port of the studio."""
    studio = urlsplit(settings.SITE_URL)
    port = f":{studio.port}" if studio.port else ""
    return f"{studio.scheme}://{domain.host}{port}/"


@login_required
def home(request: HttpRequest) -> HttpResponse:
    sites = Site.objects.all().visible_to(cast(User, request.user))
    last = sites.filter(slug=request.session.get(LAST_SITE_KEY, "")).first()
    if site := last or sites.first():
        return redirect("site", site=site.slug)
    return render(request, "studio/no_site.html")


@site_view()
def overview(request: HttpRequest, access: Access) -> HttpResponse:
    if request.session.get(LAST_SITE_KEY) != access.site.slug:
        request.session[LAST_SITE_KEY] = access.site.slug
    # The primary domain comes first.
    domain = Domain.objects.filter(site=access.site).first()
    context = {
        "domain": domain,
        "address": blog_address(domain) if domain else "",
        "role": Membership.Role(access.role).label if access.role else _("Superadmin"),
        "team_size": Membership.objects.filter(site=access.site).count(),
    }
    return site_page(request, access, "studio/overview.html", context)
