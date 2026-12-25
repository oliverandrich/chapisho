# SPDX-License-Identifier: AGPL-3.0-or-later
"""The studio, where people write and manage their sites."""

from base64 import b64encode
from copy import copy
from dataclasses import replace
from typing import cast
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import UploadedFile
from django.db import IntegrityError, transaction
from django.db.models import QuerySet
from django.forms import BaseForm
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone, translation
from django.utils.translation import get_language
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST
from ithibati.confirmation import confirmation_required

from chapisho import cards, images, sharing, theme
from chapisho.forms import (
    AIBotsForm,
    CardForm,
    DeleteSiteForm,
    DomainForm,
    LinkForm,
    PictureForm,
    SiteForm,
)
from chapisho.models import Domain, Link, Membership, Mention, Site, User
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
    waiting = Mention.objects.filter(site=access.site, status=Mention.Status.WAITING)
    context = {
        "domain": domain,
        "address": blog_address(domain) if domain else "",
        "role": Membership.Role(access.role).label if access.role else _("Superadmin"),
        "team_size": Membership.objects.filter(site=access.site).count(),
        "waiting_mentions": waiting.count() if access.may(Right.EDIT_OTHERS) else 0,
    }
    return site_page(request, access, "studio/overview.html", context)


def settings_page(request: HttpRequest, access: Access, **refused: BaseForm) -> HttpResponse:
    """The settings, with the `refused` form of a request instead of an empty one."""

    site = access.site
    links = Link.objects.filter(site=site).select_related("page")
    places = [
        {
            "name": place.value,
            "title": place.label,
            "links": [link for link in links if link.place == place],
            "form": refused.get(place.value) or LinkForm(site=site, place=place.value),
        }
        for place in Link.Place
    ]
    context = {
        "site_form": refused.get("site") or SiteForm(instance=site),
        "ai_bots_form": refused.get("ai_bots") or AIBotsForm(instance=site),
        "card_form": refused.get("cards") or CardForm(instance=site),
        "picture_form": refused.get("picture") or PictureForm(),
        "picture": images.picture(site.picture) if site.picture else None,
        "themes": [theme.describe(name) for name in theme.names()],
        "places": places,
        "domain_form": refused.get("domain") or DomainForm(),
        "domains": Domain.objects.filter(site=access.site),
        "may_change_domains": access.may(Right.CHANGE_DOMAINS),
        "may_delete": access.may(Right.DELETE_SITE),
    }
    response = site_page(request, access, "studio/settings.html", context)
    # The forms post to addresses of their own, which a reload could not open.
    response["HX-Push-Url"] = settings_url(site)
    return response


def settings_url(site: Site) -> str:
    return reverse("site_settings", args=[site.slug])


@site_view(Right.CHANGE_SITE)
def site_settings(request: HttpRequest, access: Access) -> HttpResponse:
    if request.method != "POST":
        return settings_page(request, access)

    # A copy, since validation writes refused values into the instance the page shows.
    form = SiteForm(request.POST, instance=copy(access.site))
    if not form.is_valid():
        return settings_page(request, access, site=form)

    # Only these, since another request may have changed the picture meanwhile.
    form.instance.save(update_fields=form.Meta.fields)
    messages.success(request, _("Saved."))
    return redirect(settings_url(access.site))


@site_view(Right.CHANGE_SITE)
@require_POST
def change_ai_bots(request: HttpRequest, access: Access) -> HttpResponse:
    form = AIBotsForm(request.POST, instance=copy(access.site))
    if not form.is_valid():
        return settings_page(request, access, ai_bots=form)

    form.instance.save(update_fields=form.Meta.fields)
    messages.success(request, _("Saved."))
    return redirect(settings_url(access.site))


@site_view(Right.CHANGE_SITE)
@require_POST
def choose_theme(request: HttpRequest, access: Access, name: str) -> HttpResponse:
    if name not in theme.names():
        raise Http404

    # The same theme again gives it another chance after a failure.
    Site.objects.filter(pk=access.site.pk).update(theme=name, theme_error="")
    return redirect(settings_url(access.site))


@site_view(Right.CHANGE_SITE)
@require_POST
def change_picture(request: HttpRequest, access: Access) -> HttpResponse:
    """Shows an uploaded picture. The old one stays among the media."""

    form = PictureForm(request.POST, request.FILES)
    if form.is_valid():
        try:
            picture = images.store(
                access.site, cast(User, request.user), form.cleaned_data["picture"]
            )
        except ValidationError as error:
            form.add_error("picture", error)
        else:
            Site.objects.filter(pk=access.site.pk).update(picture=picture)
            return redirect(settings_url(access.site))

    return settings_page(request, access, picture=form)


@site_view(Right.CHANGE_SITE)
@require_POST
def remove_picture(request: HttpRequest, access: Access) -> HttpResponse:
    Site.objects.filter(pk=access.site.pk).update(picture=None)
    return redirect(settings_url(access.site))


@site_view(Right.CHANGE_SITE)
@require_POST
def change_cards(request: HttpRequest, access: Access) -> HttpResponse:
    form = CardForm(request.POST, request.FILES, instance=copy(access.site))
    if not form.is_valid():
        return settings_page(request, access, cards=form)

    fields = list(form.Meta.fields)
    if cleaned := form.cleaned_data["background"]:
        name = cast(UploadedFile, request.FILES["background"]).name or ""
        form.instance.card_background = images.store_clean(
            access.site, cast(User, request.user), cleaned, name
        )
        fields.append("card_background")

    form.instance.save(update_fields=fields)
    messages.success(request, _("Saved."))
    return redirect(settings_url(access.site))


@site_view(Right.CHANGE_SITE)
@require_POST
def preview_card(request: HttpRequest, access: Access) -> HttpResponse:
    """The image for the choices in the form, before anybody saves them."""

    form = CardForm(request.POST, request.FILES, instance=copy(access.site))
    if not form.is_valid():
        return render(request, "studio/_card_preview.html", {"form": form})

    with translation.override(access.site.language):
        card = sharing.example_card(form.instance)
    if cleaned := form.cleaned_data["background"]:
        card = replace(card, style="background", background=cleaned.file.read())

    try:
        data = b64encode(cards.render(card)).decode()
    except images.DAMAGED:
        form.add_error("background", _("Choose an image."))
        data = ""
    return render(request, "studio/_card_preview.html", {"form": form, "data": data})


@site_view(Right.CHANGE_SITE)
@transaction.atomic
def add_link(request: HttpRequest, access: Access, place: str) -> HttpResponse:
    if place not in Link.Place:
        raise Http404
    if request.method != "POST":
        return redirect(settings_url(access.site))

    form = LinkForm(request.POST, site=access.site, place=place)
    if not form.is_valid():
        return settings_page(request, access, **{place: form})

    links = list(locked_links(access.site, place))
    # Numbers all of them, since deleted links left gaps.
    save_order([*links, form.save()])
    return redirect(settings_url(access.site))


def locked_links(site: Site, place: str) -> QuerySet[Link]:
    """The links in order, inside a transaction that other changes to them wait for."""

    Site.objects.all().lock(site.pk)
    return Link.objects.filter(site=site, place=place)


def save_order(links: list[Link]) -> None:
    for position, link in enumerate(links):
        link.position = position
    Link.objects.bulk_update(links, ["position"])


@site_view(Right.CHANGE_SITE)
@require_POST
@transaction.atomic
def move_link(request: HttpRequest, access: Access, pk: int) -> HttpResponse:
    link = get_object_or_404(Link, site=access.site, pk=pk)
    links = list(locked_links(access.site, link.place))

    # Another request may have deleted it before this one got the lock.
    if link in links:
        place = links.index(link)
        links.remove(link)
        links.insert(
            max(place - 1, 0) if request.POST.get("direction") == "up" else place + 1, link
        )
        save_order(links)
    return redirect(settings_url(access.site))


@site_view(Right.CHANGE_SITE)
@require_POST
def delete_link(request: HttpRequest, access: Access, pk: int) -> HttpResponse:
    get_object_or_404(Link, site=access.site, pk=pk).delete()
    return redirect(settings_url(access.site))


def locked_domains(site: Site) -> QuerySet[Domain]:
    """The site's domains, inside a transaction that other changes to them wait for."""

    Site.objects.select_for_update().get(pk=site.pk)
    return Domain.objects.filter(site=site)


@site_view(Right.CHANGE_DOMAINS)
def add_domain(request: HttpRequest, access: Access) -> HttpResponse:
    if request.method != "POST":
        # A reload after a refused domain.
        return redirect(settings_url(access.site))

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
            return redirect(settings_url(access.site))

    return settings_page(request, access, domain=form)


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

    return redirect(settings_url(access.site))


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

    return redirect(settings_url(access.site))


@site_view(Right.DELETE_SITE)
@confirmation_required
def delete_site(request: HttpRequest, access: Access) -> HttpResponse:
    form = DeleteSiteForm(request.POST or None, site=access.site)
    if form.is_valid():
        access.site.delete()
        messages.success(request, _("The site “%(name)s” is deleted.") % {"name": access.site.name})
        return redirect("home")
    return site_page(request, access, "studio/delete_site.html", {"form": form})
