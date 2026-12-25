# SPDX-License-Identifier: AGPL-3.0-or-later
"""The studio, where people write and manage their sites."""

from copy import copy
from typing import cast
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import QuerySet
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import get_language
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST
from ithibati.confirmation import confirmation_required

from chapisho.forms import DeleteSiteForm, DomainForm, SiteForm
from chapisho.models import Domain, Membership, Site, User
from chapisho.rights import Access, Right, site_view

LAST_SITE_KEY = "studio.last_site"


def last_site(request: HttpRequest) -> Site | None:
    """The site the session used last, or the first one the account may see."""

    sites = Site.objects.all().visible_to(cast(User, request.user))
    return sites.filter(slug=request.session.get(LAST_SITE_KEY, "")).first() or sites.first()


def site_page(request: HttpRequest, access: Access, template: str, context: dict) -> HttpResponse:
    if request.session.get(LAST_SITE_KEY) != access.site.slug:
        request.session[LAST_SITE_KEY] = access.site.slug
    # Every date in the studio is one of the site.
    with timezone.override(access.site.time_zone):
        return render(request, template, {"access": access, "site": access.site} | context)


def blog_address(domain: Domain) -> str:
    """The blog's URL. In development it shares the scheme and the port of the studio."""

    studio = urlsplit(settings.SITE_URL)
    port = f":{studio.port}" if studio.port else ""
    return f"{studio.scheme}://{domain.host}{port}/"


def blog_url(site: Site, path: str) -> str | None:
    """The URL of a path on the blog, or None for a site without a domain."""

    domain = site.primary_domain
    return blog_address(domain) + path.removeprefix("/") if domain else None


@login_required
def home(request: HttpRequest) -> HttpResponse:
    if site := last_site(request):
        return redirect("site", site=site.slug)
    return render(request, "studio/no_site.html")


@transaction.atomic
def create_site(site_form: SiteForm, domain_form: DomainForm) -> Site:
    site_form.instance.slug = Site.objects.all().free_slug(site_form.instance.name)
    site = site_form.save()

    domain_form.instance.site = site
    domain_form.instance.is_primary = True
    domain_form.save()
    return site


@login_required
def new_site(request: HttpRequest) -> HttpResponse:
    if not cast(User, request.user).is_superuser:
        raise PermissionDenied

    initial = {"language": get_language(), "time_zone": settings.TIME_ZONE}
    site_form = SiteForm(request.POST or None, initial=initial)
    domain_form = DomainForm(request.POST or None)

    # Both, so the page names every error at once.
    if all([site_form.is_valid(), domain_form.is_valid()]):
        try:
            site = create_site(site_form, domain_form)
        except IntegrityError:
            # Another request took the short name or the domain after the validation.
            site_form.add_error("name", _("This did not work. Please try again."))
        else:
            return redirect("site", site=site.slug)

    context = {"site_form": site_form, "domain_form": domain_form}
    return render(request, "studio/new_site.html", context)


@site_view()
def overview(request: HttpRequest, access: Access) -> HttpResponse:
    # The primary domain comes first.
    domain = Domain.objects.filter(site=access.site).first()
    context = {
        "domain": domain,
        "address": blog_address(domain) if domain else "",
        "role": Membership.Role(access.role).label if access.role else _("Superadmin"),
        "team_size": Membership.objects.filter(site=access.site).count(),
    }
    return site_page(request, access, "studio/overview.html", context)


def settings_page(
    request: HttpRequest,
    access: Access,
    site_form: SiteForm | None = None,
    domain_form: DomainForm | None = None,
) -> HttpResponse:
    context = {
        "site_form": site_form or SiteForm(instance=access.site),
        "domain_form": domain_form or DomainForm(),
        "domains": Domain.objects.filter(site=access.site),
        "may_change_domains": access.may(Right.CHANGE_DOMAINS),
        "may_delete": access.may(Right.DELETE_SITE),
    }
    return site_page(request, access, "studio/settings.html", context)


@site_view(Right.CHANGE_SITE)
def site_settings(request: HttpRequest, access: Access) -> HttpResponse:
    if request.method != "POST":
        return settings_page(request, access)

    # A copy, since validation writes refused values into the instance the page shows.
    form = SiteForm(request.POST, instance=copy(access.site))
    if not form.is_valid():
        return settings_page(request, access, site_form=form)

    form.save()
    messages.success(request, _("Saved."))
    return redirect("site_settings", site=access.site.slug)


def locked_domains(site: Site) -> QuerySet[Domain]:
    """The site's domains, inside a transaction that other changes to them wait for."""

    Site.objects.select_for_update().get(pk=site.pk)
    return Domain.objects.filter(site=site)


@site_view(Right.CHANGE_DOMAINS)
def add_domain(request: HttpRequest, access: Access) -> HttpResponse:
    settings_url = reverse("site_settings", args=[access.site.slug])
    if request.method != "POST":
        # A reload after a refused domain.
        return redirect(settings_url)

    form = DomainForm(request.POST)
    if form.is_valid():
        form.instance.site = access.site
        try:
            with transaction.atomic():
                primary = locked_domains(access.site).filter(is_primary=True)
                form.instance.is_primary = not primary.exists()
                form.save()
        except IntegrityError:
            # Another site took the domain after the validation.
            form.add_error("host", _("This domain already belongs to a site."))
        else:
            return redirect(settings_url)

    response = settings_page(request, access, domain_form=form)
    response["HX-Push-Url"] = settings_url
    return response


@site_view(Right.CHANGE_DOMAINS)
@require_POST
@transaction.atomic
def make_primary(request: HttpRequest, access: Access, pk: int) -> HttpResponse:
    domains = locked_domains(access.site)
    domain = get_object_or_404(domains, pk=pk)

    # First, since the database admits one primary domain per site at any time.
    domains.update(is_primary=False)
    domain.is_primary = True
    domain.save()

    return redirect("site_settings", site=access.site.slug)


@site_view(Right.CHANGE_DOMAINS)
@require_POST
@transaction.atomic
def delete_domain(request: HttpRequest, access: Access, pk: int) -> HttpResponse:
    domains = locked_domains(access.site)
    domain = get_object_or_404(domains, pk=pk)
    if domain.is_primary and domains.exclude(pk=pk).exists():
        messages.error(request, _("Make another domain the primary one first."))
    else:
        domain.delete()

    return redirect("site_settings", site=access.site.slug)


@site_view(Right.DELETE_SITE)
@confirmation_required
def delete_site(request: HttpRequest, access: Access) -> HttpResponse:
    form = DeleteSiteForm(request.POST or None, site=access.site)
    if form.is_valid():
        access.site.delete()
        messages.success(request, _("The site “%(name)s” is deleted.") % {"name": access.site.name})
        return redirect("home")
    return site_page(request, access, "studio/delete_site.html", {"form": form})
