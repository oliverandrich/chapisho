# SPDX-License-Identifier: AGPL-3.0-or-later
"""Links to the draft of an entry and to the blog in another theme, on the blog's domain.

The studio's session does not exist there.
Whoever has a link sees the page without signing in, until the link expires
or its creator loses the right behind it.
"""

from datetime import timedelta

from django.core import signing
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import translation
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from chapisho import images, passwords, site_themes
from chapisho.blog import blog_page, home_data, unlisted
from chapisho.middleware import BLOG_URLCONF, SiteRequest
from chapisho.models import Entry, Page, Post, UploadedTheme, User
from chapisho.rights import Access, Right, find_access, site_view
from chapisho.studio import blog_url, submitted_theme_form
from chapisho.theme_data import credit_label, entry_data, series_box
from chapisho.writing import editable, entries, entry_view

LIFETIME = timedelta(days=7)
SALT = "chapisho.preview"
# Another one than for the links without a version.
THEME_SALT = "chapisho.preview.theme.version"
MODELS: dict[str, type[Entry]] = {"post": Post, "page": Page}


def preview_url(access: Access, entry: Entry) -> str | None:
    """The link in the name of the account, or None for a site without a domain."""

    token = signing.dumps([entry._meta.model_name, entry.pk, access.user_id], salt=SALT)
    return blog_url(access.site, reverse("preview", args=[token], urlconf=BLOG_URLCONF))


@entry_view
@never_cache
def open_preview(request: HttpRequest, access: Access, pk: int, model: type[Entry]) -> HttpResponse:
    """Creates the link on request, so its time starts when somebody opens the preview."""

    url = preview_url(access, editable(access, entries(access, model), pk))
    if url is None:
        raise Http404
    return redirect(url)


@never_cache
def preview(request: SiteRequest, token: str) -> HttpResponse:
    site = request.current_site
    try:
        kind, pk, user_pk = signing.loads(token, salt=SALT, max_age=LIFETIME)
    except signing.BadSignature as error:
        raise Http404 from error

    entry = MODELS[kind]._default_manager.select_related("site").filter(site=site, pk=pk).first()
    creator = User.objects.filter(pk=user_pk, is_active=True).first()
    access = find_access(creator, site.slug) if creator else None
    # The link ends with the rights of its creator, such as after they left the team.
    if entry is None or access is None or not access.may_edit(entry):
        raise Http404

    pictures = images.pictures(site, entry.draft.shown_content)
    # The link opens this text alone, not the titles of the others on a locked blog.
    box = None if passwords.is_locked(request, site) else series_box(entry, is_public=False)
    label = credit_label(site)
    data = entry_data(entry, pictures, is_public=False, series=box, credit_label=label)
    with translation.override(site.language):
        notice = _("Preview. Everyone with this link can read the text for a week.")
    return unlisted(blog_page(request, "entry", {"entry": data, "notice": notice}))


def theme_preview_url(
    access: Access, name: str, values: dict | None = None, version: str = ""
) -> str | None:
    """The link with `values` in place of the stored settings, or None without a domain.

    `version` is one of an uploaded theme, in place of the present one.
    """

    token = signing.dumps([access.site.pk, name, access.user_id, values, version], salt=THEME_SALT)
    return blog_url(access.site, reverse("theme_preview", args=[token], urlconf=BLOG_URLCONF))


@site_view(Right.CHANGE_SITE)
@never_cache
def open_theme_preview(request: HttpRequest, access: Access, name: str) -> HttpResponse:
    url = theme_preview_url(access, name)
    if url is None or not site_themes.exists(access.site, name):
        raise Http404
    return redirect(url)


@site_view(Right.CHANGE_SITE)
@never_cache
def open_waiting_preview(request: HttpRequest, access: Access, name: str) -> HttpResponse:
    waiting = UploadedTheme.objects.exclude(waiting="")
    found = get_object_or_404(waiting, site=access.site, name=name)
    url = theme_preview_url(access, name, version=found.waiting)
    if url is None:
        raise Http404
    return redirect(url)


@site_view(Right.CHANGE_SITE)
@require_POST
def link_theme_preview(request: HttpRequest, access: Access, name: str) -> HttpResponse:
    """The link to a preview with the values in the form, which nobody has to save first."""

    form = submitted_theme_form(request, access.site, name)
    # The images have forms of their own, which store them at once.
    values = form.theme.images(access.site.theme_settings.get(name))
    is_valid = form.is_valid()
    url = theme_preview_url(access, name, values | form.cleaned_data) if is_valid else None
    return render(request, "studio/_theme_preview.html", {"url": url})


@never_cache
def theme_preview(request: SiteRequest, token: str) -> HttpResponse:
    """The latest posts of the blog in a theme that nobody has to choose first."""

    site = request.current_site
    try:
        found = signing.loads(token, salt=THEME_SALT, max_age=LIFETIME)
    except signing.BadSignature as error:
        raise Http404 from error

    site_pk, name, user_pk, values, version = found
    creator = User.objects.filter(pk=user_pk, is_active=True).first()
    access = find_access(creator, site.slug) if creator else None
    if site_pk != site.pk or access is None or not access.may(Right.CHANGE_SITE):
        raise Http404

    # Only for this request.
    site.theme, site.theme_version, site.theme_error = name, version, ""
    if values is not None:
        site.theme_settings = {name: values}
    with translation.override(site.language):
        notice = _("Preview of the theme. Its links lead to the blog as it is now.")
        failure = _("This theme does not work. The page shows the default theme instead.")
    data = home_data(request)
    response = blog_page(request, "timeline", data | {"notice": notice})
    if site.theme_error:
        response = blog_page(request, "timeline", data | {"notice": failure})
    return unlisted(response)
