# SPDX-License-Identifier: AGPL-3.0-or-later
"""The public pages of a site: the timeline, posts and pages. A theme gives them their looks."""

import re
from dataclasses import asdict
from typing import Any, cast

from django.core.paginator import EmptyPage, Paginator
from django.http import Http404, HttpRequest, HttpResponse
from django.urls import reverse
from django.utils import timezone, translation
from django.views.decorators.http import require_safe
from markupsafe import Markup

from chapisho import content, images, theme
from chapisho.middleware import BLOG_URLCONF, SiteRequest, short_redirect
from chapisho.models import CODE_LENGTH, Entry, Link, Page, Post, Site

PER_PAGE = 10
EXCERPT_LENGTH = 300

# The code of a post, alone or behind its slug.
POST_ADDRESS = re.compile(rf"(?:.*-)?([a-z0-9]{{{CODE_LENGTH}}})", re.IGNORECASE)


def site_data(site: Site) -> dict[str, Any]:
    """What a theme gets about the site: its name, its picture and its links."""

    links: dict[str, list[dict[str, str]]] = {place.value: [] for place in Link.Place}
    found = Link.objects.filter(site=site).select_related("page")
    for link in found.defer("page__content", "page__public_content"):
        if link.page is None:
            links[link.place].append({"title": link.title, "url": link.url})
        elif link.page.is_public:
            title = link.title or link.page.public_title or link.page.address
            links[link.place].append({"title": title, "url": entry_path(link.page)})

    return {
        "name": site.name,
        "tagline": site.tagline,
        "language": site.language,
        "picture": asdict(images.picture(site.picture)) if site.picture else None,
        **links,
    }


def blog_page(
    request: SiteRequest, template: str, data: dict[str, Any], status: int = 200
) -> HttpResponse:
    """A page of the theme, in the language and the time zone of the site.

    `data` holds plain values, never a model or the request, since a theme may come from anybody.
    """

    site = request.current_site
    data = {"site": site_data(site)} | data
    with translation.override(site.language), timezone.override(site.time_zone):
        html = theme.default().render(template, data)

    response = HttpResponse(html, status=status)
    # LocaleMiddleware would name the language that the browser asks for.
    response["Content-Language"] = site.language
    return response


def entry_path(entry: Entry) -> str:
    """The path on the blog, or "" for the draft of a page that has no address yet."""

    if not entry.address:
        return ""
    return reverse("entry", args=[entry.address], urlconf=BLOG_URLCONF)


def entry_data(
    entry: Entry, title: str, state: Any, pictures: dict[int, content.Picture]
) -> dict[str, Any]:
    """What a theme gets about a post or page. `title` and `state` are one of its two versions."""

    html = content.render(state, pictures)
    text = content.plain_text(html)
    return {
        "kind": entry.kind if isinstance(entry, Post) else "page",
        "title": title,
        "url": entry_path(entry),
        "date": entry.published_at or timezone.now(),
        "content": Markup(html),
        "excerpt": content.excerpt_of(text, EXCERPT_LENGTH),
        "minutes": content.reading_minutes(text),
    }


def public_data(request: SiteRequest, entries: list[Entry]) -> list[dict[str, Any]]:
    pictures = images.pictures(request.current_site, *(entry.public_content for entry in entries))
    return [
        entry_data(entry, entry.public_title, entry.public_content, pictures) for entry in entries
    ]


def timeline_url(number: int) -> str:
    if number == 1:
        return reverse("home", urlconf=BLOG_URLCONF)
    return reverse("timeline", args=[number], urlconf=BLOG_URLCONF)


@require_safe
def home(request: SiteRequest, number: int | None = None) -> HttpResponse:
    if number == 1:
        return short_redirect(timeline_url(1))

    posts = Post.objects.filter(site=request.current_site).public()
    paginator = Paginator(posts.defer("content").order_by("-published_at", "-pk"), PER_PAGE)
    try:
        page = paginator.page(1 if number is None else number)
    except EmptyPage as error:
        raise Http404 from error

    data = {
        "posts": public_data(request, list(page)),
        "newer_url": timeline_url(page.number - 1) if page.has_previous() else None,
        "older_url": timeline_url(page.number + 1) if page.has_next() else None,
    }
    return blog_page(request, "timeline", data)


def find_entry(site: Site, address: str) -> Entry | None:
    """The public post or page at `address`, or the one that a former address belongs to."""

    pages = Page.objects.filter(site=site).public().defer("content")
    if page := pages.filter(slug=address).first():
        return page

    post = None
    if match := POST_ADDRESS.fullmatch(address):
        posts = Post.objects.filter(site=site, code=match[1].lower()).public()
        post = posts.defer("content").first()
    if post and post.address == address:
        return post

    # The end of a former address may look like the code of a post.
    former = pages.filter(addresses__slug=address).order_by("-addresses__used_at")
    return former.first() or post


@require_safe
def entry(request: SiteRequest, address: str) -> HttpResponse:
    found = find_entry(request.current_site, address)
    if found is None:
        raise Http404

    if found.address != address:
        return short_redirect(entry_path(found))

    return blog_page(request, "entry", {"entry": public_data(request, [found])[0]})


def not_found(request: HttpRequest, exception: Exception) -> HttpResponse:
    """The handler404 of the blogs. DEBUG shows Django's own page instead."""

    return blog_page(cast(SiteRequest, request), "404", {}, status=404)
