# SPDX-License-Identifier: AGPL-3.0-or-later
"""Posts and pages as Markdown, on sites that support AI bots, and an overview in /llms.txt."""

import json
import re
from collections.abc import Callable
from datetime import datetime
from zoneinfo import ZoneInfo

from django.http import Http404, HttpRequest, HttpResponse
from django.utils import timezone
from django.utils.cache import patch_vary_headers
from django.utils.html import format_html, format_html_join
from django.utils.safestring import SafeString
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods, require_safe
from html_to_markdown import ConversionOptions, HighlightStyle, convert

from chapisho import addresses, blog, content, images, theme_data
from chapisho.bots import is_ai_bot
from chapisho.feeds import clean
from chapisho.middleware import SiteRequest, short_redirect
from chapisho.models import Entry, Page, Post, Site

LATEST = 100
ASIDE = re.compile("<(/?)aside[^>]*>")


def markdown(html: str, base: str | None = None) -> str:
    """The HTML of content.py as Markdown. Addresses in it become complete with `base`."""

    options = ConversionOptions(
        base_url=base,
        escape_asterisks=True,
        escape_underscores=True,
        # Markdown has no sign for marked text.
        highlight_style=HighlightStyle.NONE,
    )
    # Markdown has no box beside the text. Without a sign, its words would belong to the article.
    html = ASIDE.sub(r"<\1blockquote>", html)
    # The library refuses a text with many control characters.
    return (convert(clean(html), options).content or "").strip()


def wants_markdown(request: HttpRequest) -> bool:
    if is_ai_bot(request.headers.get("User-Agent", "")):
        return True
    # A client that takes everything gets HTML, which stands first.
    return request.get_preferred_type(["text/html", "text/markdown"]) == "text/markdown"


# The form for a password changes nothing but a cookie, and only for those who know the password.
# A token would put a cookie on every blog page.
@csrf_exempt
@require_http_methods(["GET", "HEAD", "POST"])
def entry(request: SiteRequest, address: str) -> HttpResponse:
    """A post or page, as HTML or as Markdown."""

    def find() -> Entry | None:
        found = addresses.find_entry(request.current_site, address)
        return found if found and found.address == address else None

    return negotiated(request, find, lambda: blog.entry(request, address))


@require_safe
def home(request: SiteRequest) -> HttpResponse:
    """The start of the blog. A page that stands there has a Markdown version too."""

    if found := addresses.find_numbered(request.current_site, request.GET):
        return short_redirect(addresses.entry_path(found))

    return negotiated(
        request, lambda: addresses.start_page(request.current_site), lambda: blog.home(request)
    )


def negotiated(
    request: SiteRequest, find: Callable[[], Entry | None], show: Callable[[], HttpResponse]
) -> HttpResponse:
    """The Markdown of the entry for those who want it, or else the page."""

    if request.current_site.ai_bots != Site.AIBots.SUPPORT:
        return show()

    found = find() if wants_markdown(request) else None
    response = markdown_page(request, found) if found else show()
    # AIBotMiddleware adds the user agent.
    patch_vary_headers(response, ["Accept"])
    return response


@require_safe
def entry_markdown(request: SiteRequest, address: str) -> HttpResponse:
    """The Markdown at an address of its own, for everybody."""

    require_support(request.current_site)
    found = addresses.find_entry(request.current_site, address)
    if found is None:
        raise Http404

    if found.address != address:
        return short_redirect(addresses.markdown_path(found))
    return markdown_page(request, found)


def require_support(site: Site) -> None:
    if site.ai_bots != Site.AIBots.SUPPORT:
        raise Http404


def markdown_page(request: SiteRequest, entry: Entry) -> HttpResponse:
    site = request.current_site
    url = request.build_absolute_uri(addresses.entry_path(entry))
    author = theme_data.author_of(entry)
    # The title of a start page is a name for the studio, and HTML shows no heading either.
    heading = "" if entry.is_start_page else entry.title
    details = {
        "title": site.name if entry.is_start_page else entry.title,
        "description": entry.excerpt,
        "author": author.name if author else "",
        "url": url,
        "site": site.name,
        "language": site.language,
        **reference(entry),
        "published": iso(entry.published_at),
        "updated": iso(entry.updated_at),
        "tags": [tag.name for tag in entry.tags.all()] if isinstance(entry, Post) else [],
    }
    # JSON is valid YAML, which programs expect between these lines.
    lines = [
        f"{name}: {json.dumps(value, ensure_ascii=False)}"
        for name, value in details.items()
        if value
    ]

    shown = entry.shown_content
    title = format_html("<h1>{}</h1>", heading) if heading else ""
    with theme_data.localized(site):
        series = theme_data.series_of(entry)
        html = content.render(shown, images.pictures(site, shown), series=series)
    text = "\n".join(["---", *lines, "---", "", markdown(title + html, url)])
    response = text_response(site, text, "text/markdown")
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


def text_response(site: Site, text: str, kind: str) -> HttpResponse:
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

    def date(entry: Entry) -> str:
        if not isinstance(entry, Post):
            return ""
        return f": {timezone.localtime(entry.published_at, zone):%Y-%m-%d}"

    def section(name: str, entries: list[Entry]) -> SafeString:
        if not entries:
            return SafeString()

        rows = (
            (
                request.build_absolute_uri(addresses.markdown_path(entry)),
                entry_name(entry),
                date(entry),
            )
            for entry in entries
        )
        items = format_html_join("", '<li><a href="{}">{}</a>{}</li>', rows)
        return format_html("<h2>{}</h2><ul>{}</ul>", name, items)

    pages = Page.objects.filter(site=site).public().select_related("site")
    latest = Post.objects.filter(site=site).public()
    posts = latest.order_by("-published_at", "-pk")[:LATEST]
    html = format_html("<h1>{}</h1>", site.name)
    if site.description:
        html += format_html("<blockquote>{}</blockquote>", site.description_html)
    html += section("Pages", list(pages.order_by("slug"))) + section("Posts", list(posts))
    return text_response(site, markdown(html), "text/plain")


def entry_name(entry: Entry) -> str:
    if entry.is_start_page:
        return entry.site.name

    reference = entry.reference_name if isinstance(entry, Post) else ""
    words = entry.title or content.excerpt(entry.content, 80)
    return words or reference or entry.address
