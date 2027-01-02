# SPDX-License-Identifier: AGPL-3.0-or-later
"""The studio, where people write and manage their sites."""

import logging
from base64 import b64encode
from copy import copy
from dataclasses import replace
from functools import partial
from typing import Any, cast
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import UploadedFile
from django.db import IntegrityError, transaction
from django.db.models import QuerySet
from django.forms import ModelForm
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone, translation
from django.utils.translation import get_language
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST
from ithibati.confirmation import confirmation_required

from chapisho import (
    cards,
    content,
    images,
    mastodon,
    page_cache,
    sharing,
    site_icon,
    site_themes,
    theme,
)
from chapisho.forms import (
    AccessForm,
    AuthorsForm,
    MenuLinkForm,
    AIBotsForm,
    CardForm,
    CoversForm,
    DeleteSiteForm,
    DomainForm,
    FramesForm,
    LinkForm,
    IconForm,
    SiteForm,
    SocialLinkForm,
    StartPageForm,
    ThemeForm,
    ThemeImageForm,
    UploadThemeForm,
    WritingForm,
    VerificationForm,
)
from chapisho.models import (
    Domain,
    Image,
    Link,
    MastodonAccount,
    Membership,
    ProfileLink,
    Site,
    UploadedTheme,
    User,
)
from chapisho.rights import Access, Right, site_view
from chapisho.search import renew_search

logger = logging.getLogger(__name__)

# Suggestions for the colors of a theme.
THEME_COLORS = (
    "#be185d", "#b91c1c", "#c2410c", "#a16207", "#15803d", "#0f766e", "#1d4ed8", "#6d28d9",
)  # fmt: skip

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
def create_site(user: User, site_form: SiteForm, domain_form: DomainForm) -> Site:
    """Saves a site with its domain. The creator joins its team as an admin."""

    site_form.instance.slug = Site.objects.all().free_slug(site_form.instance.name)
    site = site_form.save()

    domain_form.instance.site = site
    domain_form.instance.is_primary = True
    domain_form.save()

    Membership.objects.create(user=user, site=site, role=Membership.Role.ADMIN)
    return site


def suggested_host() -> str:
    """The domain of the studio, which the first blog usually shares."""

    host = urlsplit(settings.SITE_URL).hostname or ""
    try:
        # A name such as localhost can be no domain of a blog.
        Domain(host=host).clean_fields(exclude=["site"])
    except ValidationError:
        return ""
    return "" if Domain.objects.filter(host=host).exists() else host


@login_required
def new_site(request: HttpRequest) -> HttpResponse:
    user = cast(User, request.user)
    if not user.is_superuser:
        raise PermissionDenied

    initial = {"language": get_language(), "time_zone": settings.TIME_ZONE}
    site_form = SiteForm(request.POST or None, initial=initial)
    domain_form = DomainForm(request.POST or None, initial={"host": suggested_host()})

    # Both, so the page names every error at once.
    if all([site_form.is_valid(), domain_form.is_valid()]):
        try:
            site = create_site(user, site_form, domain_form)
        except IntegrityError:
            # Another request took the short name or the domain after the validation.
            site_form.add_error("name", _("This did not work. Please try again."))
        else:
            return redirect("site", site=site.slug)

    context = {"site_form": site_form, "domain_form": domain_form}
    return render(request, "studio/new_site.html", context)


def settings_page(request: HttpRequest, access: Access, name: str, context: dict) -> HttpResponse:
    """The page `name` of the settings, also as the answer to one of its forms."""

    url = reverse(name, args=[access.site.slug])
    response = site_page(request, access, f"studio/{name}.html", {"open_page": url} | context)
    # Some forms post to addresses of their own, which a reload could not open.
    response["HX-Push-Url"] = url
    return response


def saved(
    request: HttpRequest, access: Access, name: str, form: ModelForm, *others: str
) -> HttpResponse:
    """Saves the fields of a valid form, with the `others`, and leads back to the page `name`."""

    # Only these, since another request may have changed the picture meanwhile.
    fields = {field.name for field in Site._meta.fields}.intersection(form.fields)
    form.instance.save(update_fields=[*fields, *others])
    if "language" in form.changed_data:
        renew_search.enqueue(form.instance.pk)
    messages.success(request, _("Saved."))
    return redirect(name, site=access.site.slug)


def change_site(
    request: HttpRequest, access: Access, name: str, form_class: type[ModelForm], **context
) -> HttpResponse:
    """A page of the settings that is one form about the site."""

    # A copy, since validation writes refused values into the instance the page shows.
    # Without a token, the body of a form whose only box is empty holds nothing.
    data = request.POST if request.method == "POST" else None
    form = form_class(data, instance=copy(access.site))
    if form.is_valid():
        return saved(request, access, name, form)
    return settings_page(request, access, name, {"form": form} | context)


@site_view(Right.CHANGE_SITE)
def site_settings(request: HttpRequest, access: Access) -> HttpResponse:
    context = general_context(access, IconForm())
    return change_site(request, access, "site_settings", SiteForm, **context)


def general_context(access: Access, icon_form: IconForm) -> dict[str, Any]:
    site = access.site
    icon = site.icon_image(site_icon.SIDE) if site.icon else None
    return {
        "may_delete": access.may(Right.DELETE_SITE),
        "icon_form": icon_form,
        "icon_url": site.icon_image(site_icon.MEDIUM)["src"] if icon else "",
        "small_icon_side": icon["width"] if icon and icon["width"] < site_icon.SIDE else None,
    }


@site_view(Right.CHANGE_SITE)
@require_POST
def change_icon(request: HttpRequest, access: Access) -> HttpResponse:
    form = IconForm(request.POST, request.FILES)
    if form.is_valid():
        site_icon.change(access.site, form.cleaned_data["icon"])
        messages.success(request, _("Saved."))
        return redirect("site_settings", site=access.site.slug)

    context = general_context(access, form) | {"form": SiteForm(instance=access.site)}
    return settings_page(request, access, "site_settings", context)


@site_view(Right.CHANGE_SITE)
@require_POST
def remove_icon(request: HttpRequest, access: Access) -> HttpResponse:
    site_icon.change(access.site, None)
    messages.success(request, _("Deleted."))
    return redirect("site_settings", site=access.site.slug)


@site_view(Right.CHANGE_SITE)
def writing_settings(request: HttpRequest, access: Access) -> HttpResponse:
    return change_site(request, access, "writing_settings", WritingForm)


@site_view(Right.CHANGE_SITE)
def access_settings(request: HttpRequest, access: Access) -> HttpResponse:
    return change_site(request, access, "access_settings", AccessForm)


@site_view(Right.CHANGE_SITE)
def ai_settings(request: HttpRequest, access: Access) -> HttpResponse:
    return change_site(request, access, "ai_settings", AIBotsForm)


def form_of_theme(site: Site) -> ThemeForm | None:
    """The settings of the chosen theme, or None for one that cannot be read."""

    try:
        found = site_themes.load(site, site.theme)
    except Exception:
        # The files of a theme may come from anybody, and the page still offers the others.
        logger.exception("The settings of the theme %s cannot be read.", site.theme)
        return None
    return ThemeForm(found, site.theme_settings.get(site.theme))


def submitted_theme_form(request: HttpRequest, site: Site, name: str) -> ThemeForm:
    try:
        found = site_themes.load(site, name)
    except Exception as error:
        # It is gone or broken since the page with the form was loaded.
        raise Http404 from error
    return ThemeForm(found, None, request.POST)


def themes_of(site: Site) -> list[dict[str, str | bool]]:
    """The themes that the site may use, those of Chapisho first."""

    uploads = UploadedTheme.objects.filter(site=site)
    return [
        *(theme.describe(name) | {"is_uploaded": False} for name in theme.names()),
        *(
            theme.describe(each.name, partial(site_themes.load, site))
            | {
                "is_uploaded": True,
                "has_scripts": bool(theme.scripts_of(site_themes.folder_of(each.version))),
                "waiting": each.waiting,
                "has_waiting_scripts": bool(
                    each.waiting and theme.scripts_of(site_themes.folder_of(each.waiting))
                ),
            }
            for each in uploads
        ),
    ]


def theme_images(
    site: Site, theme_form: ThemeForm | None, refused: ThemeImageForm | None
) -> list[tuple[ThemeImageForm, content.Picture | None]]:
    """A form for each image that the theme asks for, with the present one."""

    if theme_form is None:
        return []

    found = theme_form.theme
    chosen = found.images(site.theme_settings.get(site.theme))
    shown = Image.objects.filter(site=site, pk__in=chosen.values()).in_bulk()
    rows = []
    for setting in found.settings:
        if setting.type == "image":
            is_refused = refused is not None and refused.key == setting.key
            form = refused if is_refused else ThemeImageForm(found, setting)
            image = shown.get(chosen.get(setting.key, 0))
            rows.append((form, images.picture(image) if image else None))
    return rows


def look_page(
    request: HttpRequest,
    access: Access,
    start_form: StartPageForm | None = None,
    theme_form: ThemeForm | None = None,
    image_form: ThemeImageForm | None = None,
    upload_form: UploadThemeForm | None = None,
) -> HttpResponse:
    site = access.site
    page = site.start_page
    theme_form = theme_form or form_of_theme(site)
    context = {
        "start_form": start_form or StartPageForm(instance=site),
        "hides_start_page": page is not None and not page.is_reachable,
        "covers_form": CoversForm(instance=site),
        "authors_form": AuthorsForm(instance=site),
        "verification_form": VerificationForm(instance=site),
        "frames_form": FramesForm(instance=site),
        "theme_form": theme_form,
        "theme_images": theme_images(site, theme_form, image_form),
        "theme_colors": THEME_COLORS,
        "themes": themes_of(site),
        "upload_form": upload_form or UploadThemeForm(),
        "has_domain": Domain.objects.filter(site=site).exists(),
    }
    return settings_page(request, access, "look_settings", context)


@site_view(Right.CHANGE_SITE)
def look_settings(request: HttpRequest, access: Access) -> HttpResponse:
    return look_page(request, access)


@site_view(Right.CHANGE_SITE)
@require_POST
def change_start_page(request: HttpRequest, access: Access) -> HttpResponse:
    form = StartPageForm(request.POST, instance=copy(access.site))
    if form.is_valid():
        return saved(request, access, "look_settings", form)
    return look_page(request, access, start_form=form)


@site_view(Right.CHANGE_SITE)
@require_POST
def choose_theme(request: HttpRequest, access: Access, name: str) -> HttpResponse:
    if not site_themes.exists(access.site, name):
        raise Http404

    # The same theme again gives it another chance after a failure.
    site = Site.objects.filter(pk=access.site.pk)
    site.update(theme=name, theme_error="")
    site.renew_pages()
    return redirect("look_settings", site=access.site.slug)


@site_view(Right.CHANGE_SITE)
@require_POST
def change_theme_settings(request: HttpRequest, access: Access, name: str) -> HttpResponse:
    """Stores the values for one theme, or forgets them with `reset`."""

    form = submitted_theme_form(request, access.site, name)
    is_reset = "reset" in request.POST
    if not is_reset and not form.is_valid():
        return look_page(request, access, theme_form=form)

    with transaction.atomic():
        # Another request may store the values of another theme.
        site = Site.objects.select_for_update(no_key=True).get(pk=access.site.pk)
        # The images have forms of their own.
        values = form.theme.images(site.theme_settings.get(name))
        store_theme_values(site, name, values if is_reset else values | form.cleaned_data)
    messages.success(request, _("Saved."))
    return redirect("look_settings", site=site.slug)


def store_theme_values(site: Site, name: str, values: dict[str, Any]) -> None:
    site.theme_settings.pop(name, None)
    if values:
        site.theme_settings[name] = values
    site.save(update_fields=["theme_settings"])


def change_image_of_theme(
    access: Access, name: str, setting: theme.Setting, upload: UploadedFile | None
) -> None:
    """Shows an uploaded image in the theme, or none. The former one stays among the media."""

    # Before the lock, since a large image takes a while.
    cleaned = images.clean_upload(upload) if upload else None
    with transaction.atomic():
        site = Site.objects.select_for_update(no_key=True).get(pk=access.site.pk)
        stored = site.theme_settings.get(name)
        values = {**stored} if isinstance(stored, dict) else {}
        values.pop(setting.key, None)
        if upload and cleaned:
            image = images.store_clean(access, cleaned, upload.name or "")
            images.lock_for_use(site.pk, {image.pk})
            values[setting.key] = image.pk
        store_theme_values(site, name, values)


def image_setting(site: Site, name: str, key: str) -> tuple[theme.Theme, theme.Setting]:
    try:
        found = site_themes.load(site, name)
    except Exception as error:
        # It is gone or broken since the page with the form was loaded.
        raise Http404 from error
    for setting in found.settings:
        if setting.key == key and setting.type == "image":
            return found, setting
    raise Http404


@site_view(Right.CHANGE_SITE)
@require_POST
def change_theme_image(request: HttpRequest, access: Access, name: str, key: str) -> HttpResponse:
    found, setting = image_setting(access.site, name, key)
    form = ThemeImageForm(found, setting, request.POST, request.FILES)
    if form.is_valid():
        try:
            change_image_of_theme(access, name, setting, form.cleaned_data[key])
        except ValidationError as error:
            form.add_error(key, error)
        else:
            messages.success(request, _("Saved."))
            return redirect("look_settings", site=access.site.slug)
    return look_page(request, access, image_form=form)


@site_view(Right.CHANGE_SITE)
@require_POST
def remove_theme_image(request: HttpRequest, access: Access, name: str, key: str) -> HttpResponse:
    _found, setting = image_setting(access.site, name, key)
    change_image_of_theme(access, name, setting, None)
    messages.success(request, _("Deleted."))
    return redirect("look_settings", site=access.site.slug)


@site_view(Right.CHANGE_SITE)
@require_POST
def change_covers(request: HttpRequest, access: Access) -> HttpResponse:
    return change_look(request, access, CoversForm)


@site_view(Right.CHANGE_SITE)
@require_POST
def change_authors(request: HttpRequest, access: Access) -> HttpResponse:
    return change_look(request, access, AuthorsForm)


@site_view(Right.CHANGE_SITE)
@require_POST
def change_verification(request: HttpRequest, access: Access) -> HttpResponse:
    return change_look(request, access, VerificationForm)


@site_view(Right.CHANGE_SITE)
@require_POST
def change_frames(request: HttpRequest, access: Access) -> HttpResponse:
    return change_look(request, access, FramesForm)


def change_look(request: HttpRequest, access: Access, form_class: type[ModelForm]) -> HttpResponse:
    form = form_class(request.POST, instance=copy(access.site))
    if form.is_valid():
        return saved(request, access, "look_settings", form)
    return look_page(request, access)


@site_view(Right.CHANGE_SITE)
def card_settings(request: HttpRequest, access: Access) -> HttpResponse:
    if request.method != "POST":
        context = {"form": CardForm(instance=access.site)}
        return settings_page(request, access, "card_settings", context)

    form = CardForm(request.POST, request.FILES, instance=copy(access.site))
    if not form.is_valid():
        return settings_page(request, access, "card_settings", {"form": form})

    others = []
    if cleaned := form.cleaned_data["background"]:
        name = cast(UploadedFile, request.FILES["background"]).name or ""
        form.instance.card_background = images.store_clean(access, cleaned, name)
        others.append("card_background")

    with transaction.atomic():
        if form.instance.uses_background and form.instance.card_background_id:
            # It may lie in the trash since the cards had another style.
            images.lock_for_use(access.site.pk, {form.instance.card_background_id})
        return saved(request, access, "card_settings", form, *others)


@site_view(Right.CHANGE_SITE)
@require_POST
def preview_card(request: HttpRequest, access: Access) -> HttpResponse:
    """The image for the choices in the form, before anybody saves them."""

    form = CardForm(request.POST, request.FILES, instance=copy(access.site))
    if not form.is_valid():
        lacks_image = form.has_error("background", "required")
        context = {"form": form, "lacks_image": lacks_image}
        return render(request, "studio/_card_preview.html", context)

    with translation.override(access.site.language):
        card = sharing.example_card(form.instance)
    if cleaned := form.cleaned_data["background"]:
        card = replace(card, style="background", background=cleaned.file.read())

    data = b64encode(sharing.made(card, cards.render)).decode()
    return render(request, "studio/_card_preview.html", {"form": form, "data": data})


def link_form(place: str) -> type[MenuLinkForm]:
    return SocialLinkForm if place == Link.Place.SOCIAL else LinkForm


def menu_page(request: HttpRequest, access: Access, **refused: MenuLinkForm) -> HttpResponse:
    """The menus, with the `refused` form of a request instead of an empty one."""

    links = Link.objects.filter(site=access.site).select_related("page")
    places = [
        {
            "name": place.value,
            "title": place.label,
            "links": [link for link in links if link.place == place],
            "form": refused.get(place.value)
            or link_form(place.value)(site=access.site, place=place.value),
        }
        for place in Link.Place
    ]
    return settings_page(request, access, "menu_settings", {"places": places})


@site_view(Right.CHANGE_SITE)
def menu_settings(request: HttpRequest, access: Access) -> HttpResponse:
    return menu_page(request, access)


@site_view(Right.CHANGE_SITE)
@transaction.atomic
def add_link(request: HttpRequest, access: Access, place: str) -> HttpResponse:
    if place not in Link.Place:
        raise Http404
    if request.method != "POST":
        return redirect("menu_settings", site=access.site.slug)

    form = link_form(place)(request.POST, site=access.site, place=place)
    if not form.is_valid():
        return menu_page(request, access, **{place: form})

    links = list(locked_links(access.site, place))
    # Numbers all of them, since deleted links left gaps.
    save_order([*links, form.save()])
    return redirect("menu_settings", site=access.site.slug)


def locked_links(site: Site, place: str) -> QuerySet[Link]:
    """The links in order, inside a transaction that other changes to them wait for."""

    Site.objects.select_for_update(no_key=True).get(pk=site.pk)
    return Link.objects.filter(site=site, place=place)


def save_order[T: (Link, ProfileLink)](links: list[T]) -> None:
    for position, link in enumerate(links):
        link.position = position
    type(links[0]).objects.bulk_update(links, ["position"])
    # bulk_update() sends no signal.
    page_cache.sites_showing(links[0]).renew_pages()


def save_moved[T: (Link, ProfileLink)](links: list[T], link: T, direction: str | None) -> None:
    """Move `link` by one place, unless another request deleted it before this one got the lock."""

    if link not in links:
        return

    move_by_one(links, link, direction)
    save_order(links)


def move_by_one[T](items: list[T], item: T, direction: str | None) -> None:
    place = items.index(item)
    items.remove(item)
    items.insert(max(place - 1, 0) if direction == "up" else place + 1, item)


@site_view(Right.CHANGE_SITE)
@require_POST
@transaction.atomic
def move_link(request: HttpRequest, access: Access, pk: int) -> HttpResponse:
    link = get_object_or_404(Link, site=access.site, pk=pk)
    links = list(locked_links(access.site, link.place))
    save_moved(links, link, request.POST.get("direction"))
    return redirect("menu_settings", site=access.site.slug)


@site_view(Right.CHANGE_SITE)
@require_POST
def delete_link(request: HttpRequest, access: Access, pk: int) -> HttpResponse:
    get_object_or_404(Link, site=access.site, pk=pk).delete()
    return redirect("menu_settings", site=access.site.slug)


def locked_domains(site: Site) -> QuerySet[Domain]:
    """The site's domains, inside a transaction that other changes to them wait for."""

    Site.objects.select_for_update(no_key=True).get(pk=site.pk)
    return Domain.objects.filter(site=site)


def domain_page(
    request: HttpRequest, access: Access, form: DomainForm | None = None
) -> HttpResponse:
    context = {
        "form": form or DomainForm(),
        "domains": Domain.objects.filter(site=access.site),
        "may_change_domains": access.may(Right.CHANGE_DOMAINS),
    }
    return settings_page(request, access, "domain_settings", context)


@site_view(Right.CHANGE_SITE)
def domain_settings(request: HttpRequest, access: Access) -> HttpResponse:
    return domain_page(request, access)


@site_view(Right.CHANGE_DOMAINS)
def add_domain(request: HttpRequest, access: Access) -> HttpResponse:
    if request.method != "POST":
        # A reload after a refused domain.
        return redirect("domain_settings", site=access.site.slug)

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
            return redirect("domain_settings", site=access.site.slug)

    return domain_page(request, access, form)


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

    return redirect("domain_settings", site=access.site.slug)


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

    return redirect("domain_settings", site=access.site.slug)


@site_view(Right.DELETE_SITE)
@confirmation_required
def delete_site(request: HttpRequest, access: Access) -> HttpResponse:
    form = DeleteSiteForm(request.POST or None, site=access.site)
    if form.is_valid():
        account = MastodonAccount.objects.filter(site=access.site).first()
        access.site.delete()
        if account:
            mastodon.end_access(account)
        messages.success(request, _("The site “%(name)s” is deleted.") % {"name": access.site.name})
        return redirect("home")
    return site_page(request, access, "studio/delete_site.html", {"form": form})
