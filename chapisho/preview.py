# SPDX-License-Identifier: AGPL-3.0-or-later
"""A link to the working copy of an entry, on the domain of the blog.

The studio's session does not exist there.
Whoever has the link sees the text without signing in, until the link expires
or its creator may no longer edit the entry.
"""

from datetime import timedelta

from django.core import signing
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import translation
from django.views.decorators.cache import never_cache

from chapisho import content, images
from chapisho.middleware import BLOG_URLCONF, SiteRequest
from chapisho.models import Domain, Entry, Page, Post, User
from chapisho.rights import Access, find_access
from chapisho.studio import blog_address
from chapisho.writing import editable, entries, entry_view

LIFETIME = timedelta(days=7)
SALT = "chapisho.preview"
MODELS: dict[str, type[Entry]] = {"post": Post, "page": Page}


def preview_url(access: Access, entry: Entry) -> str | None:
    """The link in the name of the account, or None for a site without a domain."""

    domain = Domain.objects.filter(site=access.site, is_primary=True).first()
    if domain is None:
        return None

    token = signing.dumps([entry._meta.model_name, entry.pk, access.user_id], salt=SALT)
    path = reverse("preview", args=[token], urlconf=BLOG_URLCONF)
    return blog_address(domain).rstrip("/") + path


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

    entry = MODELS[kind]._default_manager.filter(site=site, pk=pk).first()
    creator = User.objects.filter(pk=user_pk, is_active=True).first()
    access = find_access(creator, site.slug) if creator else None
    # The link ends with the rights of its creator, such as after they left the team.
    if entry is None or access is None or not access.may_edit(entry):
        raise Http404

    context = {
        "site": {"name": site.name, "language": site.language},
        "title": entry.title,
        "content": content.render(entry.content, images.pictures(site, entry.content)),
    }
    with translation.override(site.language):
        response = HttpResponse(render_to_string("blog/preview.html", context))
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response
