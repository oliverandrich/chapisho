# SPDX-License-Identifier: AGPL-3.0-or-later
"""Posts and pages as Markdown, on sites that support AI bots, and an overview in /llms.txt."""

import json
from datetime import datetime
from zoneinfo import ZoneInfo

from django.http import Http404, HttpResponse
from django.utils import timezone
from django.utils.cache import patch_vary_headers
from django.views.decorators.http import require_safe

from chapisho import blog, content, images
from chapisho.bots import is_ai_bot
from chapisho.markdown import escape, heading, markdown
from chapisho.middleware import SiteRequest, short_redirect
from chapisho.models import Entry, Page, Post, Site

LATEST = 100


def wants_markdown(request: SiteRequest) -> bool:
    if is_ai_bot(request.headers.get("User-Agent", "")):
        return True
    # A client that takes everything gets HTML, which stands first.
    return request.get_preferred_type(["text/html", "text/markdown"]) == "text/markdown"


@require_safe
def entry(request: SiteRequest, address: str) -> HttpResponse:
    """A post or page, as HTML or as Markdown."""

    if request.current_site.ai_bots != Site.AIBots.SUPPORT:
        return blog.entry(request, address)

    found = blog.find_entry(request.current_site, address) if wants_markdown(request) else None
    if found and found.address == address:
        response = markdown_page(request, found)
    else:
        response = blog.entry(request, address)
    # AIBotMiddleware adds the user agent.
    patch_vary_headers(response, ["Accept"])
    return response


@require_safe
def entry_markdown(request: SiteRequest, address: str) -> HttpResponse:
    """The Markdown at an address of its own, for everybody."""

    require_support(request.current_site)
    found = blog.find_entry(request.current_site, address)
    if found is None:
        raise Http404

    if found.address != address:
        return short_redirect(blog.markdown_path(found))
    return markdown_page(request, found)


def require_support(site: Site) -> None:
    if site.ai_bots != Site.AIBots.SUPPORT:
        raise Http404


def markdown_page(request: SiteRequest, entry: Entry) -> HttpResponse:
    site = request.current_site
    url = request.build_absolute_uri(blog.entry_path(entry))
    details = {
        "title": entry.public_title,
        "description": entry.public_excerpt,
        "url": url,
        "site": site.name,
        "language": site.language,
        **reference(entry),
        "published": iso(entry.published_at),
        "updated": iso(entry.public_updated_at),
        "tags": [tag.name for tag in entry.tags.all()] if isinstance(entry, Post) else [],
    }
    # JSON is valid YAML, which programs expect between these lines.
    lines = [
        f"{name}: {json.dumps(value, ensure_ascii=False)}"
        for name, value in details.items()
        if value
    ]

    pictures = images.pictures(site, entry.public_content)
    text = markdown(entry.public_content, pictures, url)
    parts = ["\n".join(["---", *lines, "---"]), heading(escape(entry.public_title), 1), text]
    response = text_response(site, parts, "text/markdown")
    # Search engines list the page itself.
    response["Link"] = f'<{url}>; rel="canonical"'
    return response


def reference(entry: Entry) -> dict[str, str]:
    """The page that a post answers, likes or shares, under the name that microformats use."""

    if not isinstance(entry, Post):
        return {}
    names = {
        Post.Reference.REPLY: "in-reply-to",
        Post.Reference.LIKE: "like-of",
        Post.Reference.REPOST: "repost-of",
    }
    return {names[Post.Reference(entry.reference_kind)]: entry.reference}


def iso(date: datetime | None) -> str:
    return date.isoformat() if date else ""


def text_response(site: Site, parts: list[str], kind: str) -> HttpResponse:
    text = "\n\n".join(part for part in parts if part)
    response = HttpResponse(f"{text}\n", content_type=f"{kind}; charset=utf-8")
    # LocaleMiddleware would name the language that the client asks for.
    response["Content-Language"] = site.language
    return response


@require_safe
def overview(request: SiteRequest) -> HttpResponse:
    """The pages and the latest posts, as https://llmstxt.org proposes."""

    site = request.current_site
    require_support(site)
    zone = ZoneInfo(site.time_zone)

    def links(entries: list[Entry]) -> str:
        return "\n".join(
            f"- [{escape(entry_name(entry))}]"
            f"({request.build_absolute_uri(blog.markdown_path(entry))})"
            + (
                f": {timezone.localtime(entry.published_at, zone):%Y-%m-%d}"
                if isinstance(entry, Post)
                else ""
            )
            for entry in entries
        )

    pages = links(list(Page.objects.filter(site=site).public().defer("content").order_by("slug")))
    latest = Post.objects.filter(site=site).public().listed().defer("content")
    posts = links(list(latest.order_by("-published_at", "-pk")[:LATEST]))
    parts = [
        heading(escape(site.name), 1),
        f"> {escape(site.tagline)}" if site.tagline else "",
        f"## Pages\n\n{pages}" if pages else "",
        f"## Posts\n\n{posts}" if posts else "",
    ]
    return text_response(site, parts, "text/plain")


def entry_name(entry: Entry) -> str:
    reference = entry.reference_name if isinstance(entry, Post) else ""
    words = entry.public_title or content.excerpt(entry.public_content, 80)
    return words or reference or entry.address
