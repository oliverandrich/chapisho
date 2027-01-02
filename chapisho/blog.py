# SPDX-License-Identifier: AGPL-3.0-or-later
"""The public pages of a site: the timeline, posts and pages. A theme gives them their looks."""

import json
import logging
import re
from base64 import b64encode
from collections.abc import Sequence
from datetime import datetime
from hashlib import sha256
from html import unescape
from http import HTTPStatus
from itertools import groupby
from typing import Any, cast
from zoneinfo import ZoneInfo

from django.contrib.sitemaps import Sitemap
from django.contrib.sitemaps.views import sitemap as sitemap_view
from django.core.paginator import EmptyPage, Paginator
from django.db.models import Q, QuerySet
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.templatetags.static import static
from django.urls import reverse
from django.utils import timezone
from django.utils.cache import add_never_cache_headers
from django.utils.csp import CSP
from django.utils.text import Truncator
from django.utils.translation import gettext as _
from django.views.decorators.http import require_http_methods, require_safe
from markupsafe import Markup, escape

from chapisho import (
    cards,
    content,
    custom_html,
    images,
    passwords,
    sharing,
    site_icon,
    site_themes,
    social,
    theme,
)
from chapisho.addresses import (
    FeedChoice,
    card_url,
    entry_path,
    feed_url,
    find_author,
    find_entry,
    is_withdrawn,
    list_url,
    start_page,
)
from chapisho.bots import AMBIGUOUS, refused_names
from chapisho.cards import Card
from chapisho.lists import search_words
from chapisho.middleware import (
    BLOG_URLCONF,
    STUDIO_PATH,
    SiteRequest,
    is_studio,
    short_redirect,
)
from chapisho.models import (
    SEARCH_FIELDS,
    Entry,
    EntryQuerySet,
    HourlyCount,
    Image,
    ImageUse,
    MastodonAccount,
    Page,
    Post,
    ProfileLink,
    Series,
    Site,
    Tag,
    User,
)
from chapisho.policy import extend
from chapisho.search import Search
from chapisho.theme_data import (
    DESCRIPTION_LENGTH,
    archive_data,
    credit_label,
    first_images,
    localized,
    mention_data,
    name_of_post,
    page_data,
    person_data,
    picture_data,
    public_data,
    series_data,
    site_data,
    tag_data,
    theme_images,
)

logger = logging.getLogger(__name__)

PER_PAGE = 10
PER_ARCHIVE_PAGE = 100
# Full rows of three and of four.
PER_PHOTOS_PAGE = 60
PER_SEARCH_PAGE = 20
# From one address, against programs that search without an end.
SEARCHES_PER_HOUR = 60
SEARCH_LENGTH = 200
# Where Ghost has its feed. Readers of an imported blog still ask there.
OLD_FEED = "rss"
FEED_TYPES = {"atom": "application/atom+xml", "json": "application/feed+json"}

# No text holds it, since it is escaped.
CUSTOM_HTML = '<div class="custom-html'
# All that a blog loads, by head() and by the frames of blocks for HTML. The policy names each one:
# with all scripts of the host, a theme could load htmx and send requests to a studio there.
SCRIPTS = (
    "js/copy_code.mjs",
    "js/embeds.mjs",
    "js/frames.mjs",
    "js/html_blocks.mjs",
    "js/html_block.js",
    "js/lightbox.mjs",
)
# The colors that somebody chose for the theme.
THEME_STYLE = Markup('<style id="theme-settings">')
SETTINGS_STYLE = re.compile(rf"{THEME_STYLE}([^<]*)</style>")
LINK = re.compile(r"<link\b[^<>]*>", re.IGNORECASE)
STYLESHEET = re.compile(r"""\brel\s*=\s*["']?stylesheet\b""", re.IGNORECASE)
# The server of a video or post, as content.py writes it. Only the characters of a host may enter
# the policy.
PLAYER = re.compile(r' data-host="([\w.:-]+)"', re.ASCII)

# The end of the address of a later page in a list.
NUMBERED = re.compile(r"page/\d+/$", re.ASCII)


def feed_title(site: Site, choice: FeedChoice = None) -> str:
    names = {
        Post.Kind.ARTICLE: _("Articles"),
        Post.Kind.NOTE: _("Notes"),
        Post.Kind.PHOTO: _("Photos"),
        Post.Kind.LINK: _("Links"),
    }
    if choice is None:
        return site.name
    return f"{site.name} – {choice.name if isinstance(choice, Tag | User) else names[choice]}"


def sharing_tags(request: SiteRequest, data: dict[str, Any], card: Card | None) -> Markup:
    """What search engines and other sites show about a page."""

    site, entry = data["site"], data.get("entry")
    person = data.get("author")
    subject = data.get("tag") or data.get("series") or person or {}
    # Without the query, which others add to count clicks.
    url = request.build_absolute_uri(request.path)
    tags = {
        "og:url": url,
        "og:site_name": site["name"],
        "og:type": "website",
        "og:title": subject.get("name") or site["name"],
        "description": short_text(subject.get("description") or site["description"]),
    }
    if person:
        tags["og:type"] = "profile"
        tags["description"] = person["bio"] or tags["description"]
    if entry:
        tags["description"] = entry["description"]
        tags["og:title"] = link_title(entry) or site["name"]
        if entry["kind"] != "page":
            tags["og:type"] = "article"
            tags["article:published_time"] = entry["date"].isoformat()
            tags["article:modified_time"] = entry["updated"].isoformat()

    tags["og:description"] = tags["description"]
    if card:
        tags["og:image"] = request.build_absolute_uri(card_url(card, data))
        tags["og:image:width"], tags["og:image:height"] = cards.SIZE
        tags["og:image:alt"] = card.alt
        tags["twitter:card"] = "summary_large_image"
    # Mastodon names this account below the link, if the account allows the domain.
    author = person or (entry or {}).get("author") or {}
    creator = author.get("handle")
    if not creator and not request.current_site.password:
        creator = MastodonAccount.objects.filter(site=request.current_site).first()
    tags["fediverse:creator"] = str(creator or "")

    metas = [
        # Open Graph names its values in another attribute.
        Markup('<meta {}="{}" content="{}">').format(
            "property" if name.startswith(("og:", "article:")) else "name", name, value
        )
        for name, value in tags.items()
        if value
    ]
    return Markup("").join([Markup('<link rel="canonical" href="{}">').format(url), *metas])


def short_text(html: str) -> str:
    """The first words of a description, since search engines cut a longer one."""

    return content.excerpt_of(content.plain_text(html), DESCRIPTION_LENGTH)


def link_title(entry: dict[str, Any]) -> str:
    """What other sites call the entry that entry_data() describes, or "" for that of the site."""

    if entry["is_start_page"]:
        return entry["share_title"]

    words = entry["share_title"] or entry["title"] or Truncator(entry["excerpt"]).chars(60)
    return words or (entry["reference"] or {"title": ""})["title"]


def head(
    request: SiteRequest,
    template: str,
    data: dict[str, Any],
    feeds: Sequence[FeedChoice],
    card: Card | None,
) -> Markup:
    """What Chapisho itself adds to the head of a page, whatever its theme is."""

    site = request.current_site
    link = '<link rel="alternate" type="{}" title="{}" href="{}">'
    # A blog with a password names it only to readers who know the password.
    icons = site_icon.head_links(site) if data["site"]["icon"] else []
    links = [
        Markup(link).format(kind, feed_title(site, choice), feed_url(form, choice))
        for choice in (() if site.password else (None, *feeds))
        for form, kind in FEED_TYPES.items()
    ]
    # Neither a missing page nor a preview is one to share, nor the form in front of a post.
    is_public = template not in ("404", "password") and "notice" not in data
    metas = sharing_tags(request, data, card) if is_public else Markup("")
    is_listed = is_public and "entry" in data and not data["entry"]["is_unlisted"]
    is_listed = is_listed and not site.password
    if is_listed:
        endpoint = reverse("webmention", urlconf=BLOG_URLCONF)
        links.append(Markup('<link rel="webmention" href="{}">').format(endpoint))
    if is_listed and site.ai_bots == Site.AIBots.SUPPORT:
        address = data["entry"]["address"]
        markdown = reverse("entry_markdown", args=[address], urlconf=BLOG_URLCONF)
        links.append(
            Markup('<link rel="alternate" type="text/markdown" href="{}">').format(markdown)
        )
    if is_public:
        accounts = linked_accounts(request, data)
        links += [Markup('<link rel="me" href="{}">').format(url) for url in accounts]
    sources = image_credits(request, data) if is_public else Markup("")
    scripts = [
        embed_script(site, data),
        html_block_script(data),
        lightbox(site, data),
        copy_button(data),
    ]
    return Markup("").join([metas, *icons, *links, sources, diagram_styles(data), *scripts])


def linked_accounts(request: SiteRequest, data: dict[str, Any]) -> list[str]:
    """The accounts on Mastodon that can name this page as a verified website of theirs."""

    if request.path == list_url("home", 1):
        return verified_accounts(request.current_site)
    # A theme may show no links, and shows them as somebody typed them. Mastodon compares them.
    handle = data.get("author", {}).get("handle")
    return [social.account_url(handle)] if handle else []


def shown_entries(data: dict[str, Any]) -> list[dict[str, Any]]:
    return [data["entry"]] if "entry" in data else data.get("posts", [])


def image_credits(request: SiteRequest, data: dict[str, Any]) -> Markup:
    """Whom search engines name as the source of an image. See https://schema.org/creditText."""

    sources = {
        picture["src"]: picture["credit"]
        for entry in shown_entries(data)
        for picture in (entry["cover"], *entry["images"])
        if picture and picture["credit"]
    }
    if not sources:
        return Markup("")

    found = [
        {
            "@context": "https://schema.org",
            "@type": "ImageObject",
            "contentUrl": request.build_absolute_uri(src),
            "creditText": credit,
        }
        for src, credit in sources.items()
    ]
    # No text can end the element.
    text = json.dumps(found, ensure_ascii=False).replace("<", "\\u003c")
    # Browsers run no script of this type, so the Content Security Policy allows it.
    return Markup('<script type="application/ld+json">{}</script>').format(Markup(text))


def is_shown(part: str, data: dict[str, Any]) -> bool:
    """Whether an entry of the page has `part` in its HTML. No text can, since it is escaped."""

    return any(part in each["content"] for each in shown_entries(data))


def diagram_styles(data: dict[str, Any]) -> Markup:
    if not is_shown("<svg ", data):
        return Markup("")
    return Markup('<link rel="stylesheet" href="{}">').format(static("css/diagrams.css"))


def embed_script(site: Site, data: dict[str, Any]) -> Markup:
    if not is_shown(' data-provider="', data):
        return Markup("")

    texts = {
        "video-hint": _("A click loads the video from {name}."),
        "video-playing": _("The video is loaded from {name}."),
        "load-frame": _("Load content"),
        "frame-hint": _("This sends the IP address to {name}."),
        "show-post": _("Load the original from {name}"),
        "post-shown": _("The original is loaded from {name}."),
    }
    if site.frames_wait:
        texts["frames-wait"] = "true"
    attributes = Markup("").join(
        Markup(' data-{}="{}"').format(name, text) for name, text in texts.items()
    )
    # Without the preload, the browser finds the import only after it has loaded the script.
    script = Markup(
        '<link rel="modulepreload" href="{}"><script type="module" src="{}"{}></script>'
    )
    return script.format(static("js/frames.mjs"), static("js/embeds.mjs"), attributes)


def html_block_script(data: dict[str, Any]) -> Markup:
    if not is_shown("<iframe srcdoc=", data):
        return Markup("")
    script = Markup('<link rel="modulepreload" href="{}"><script type="module" src="{}"></script>')
    return script.format(static("js/frames.mjs"), static("js/html_blocks.mjs"))


def lightbox(site: Site, data: dict[str, Any]) -> Markup:
    """What shows the images of a post large, if the page has any."""

    pictures = [picture for entry in shown_entries(data) for picture in entry["images"]]
    # Lists show no covers.
    if "entry" in data and data["entry"]["cover"]:
        pictures.append(data["entry"]["cover"])
    shown = {
        picture["src"]: {"credit": picture["credit"], "url": picture["credit_url"]}
        for picture in pictures
    }
    if not shown:
        return Markup("")

    # The addresses also find a cover, whose HTML is that of the theme.
    texts = {
        "images": json.dumps(shown, ensure_ascii=False),
        "title": _("Images"),
        "enlarge": _("Enlarge image"),
        "previous": _("Previous image"),
        "next": _("Next image"),
        "close": _("Close"),
        "credit": credit_label(site),
    }
    attributes = Markup("").join(
        Markup(' data-{}="{}"').format(name, text) for name, text in texts.items()
    )
    return Markup(
        '<link rel="stylesheet" href="{}"><script type="module" src="{}" data-lightbox{}></script>'
    ).format(static("css/lightbox.css"), static("js/lightbox.mjs"), attributes)


def copy_button(data: dict[str, Any]) -> Markup:
    """What puts a button on each piece of code, if the page has any."""

    if not is_shown("<pre", data):
        return Markup("")
    return Markup(
        '<link rel="stylesheet" href="{}">'
        '<script type="module" src="{}" data-copy="{}" data-copied="{}"></script>'
    ).format(
        static("css/copy_code.css"), static("js/copy_code.mjs"), _("Copy the code"), _("Copied")
    )


def themed(
    site: Site, name: str, template: str, data: dict[str, Any], *, is_locked: bool = False
) -> tuple[str, theme.Theme]:
    found = site_themes.load(site, name)
    stored = site.theme_settings.get(name)
    values = found.values(stored)
    # A reader who does not know the password of the site gets its name alone.
    values |= (
        dict.fromkeys(found.images(stored)) if is_locked else theme_images(site, found, stored)
    )
    data = data | {"settings": values}
    if style := found.style(stored):
        # After the stylesheets of the theme, or it could not replace their values.
        data["content_for_head"] += Markup("{}{}</style>").format(THEME_STYLE, Markup(style))
    return found.render(template, data), found


def render(
    site: Site, template: str, data: dict[str, Any], *, is_locked: bool = False
) -> tuple[str, theme.Theme]:
    """The page in the theme of the site, or in the default theme if that one fails.

    The second value is the theme that it has now.
    """

    try:
        return themed(site, site.theme, template, data, is_locked=is_locked)
    except Exception as error:
        # A theme may come from anybody, so its templates can cause any error.
        if site.theme == theme.DEFAULT:
            raise

        logger.exception("The theme %s of the site %s failed.", site.theme, site.slug)
        site.theme_error = content.UNSTORABLE.sub("", f"{template}: {error}")[:500]
        # A preview may show another theme or values that nobody saved.
        if "notice" not in data:
            # The filter leaves out every failure after the first.
            chosen = Site.objects.filter(pk=site.pk, theme=site.theme, theme_error="")
            chosen.update(theme_error=site.theme_error)

    return themed(site, theme.DEFAULT, template, data, is_locked=is_locked)


def blog_page(
    request: SiteRequest,
    template: str,
    data: dict[str, Any],
    *,
    feeds: Sequence[FeedChoice] = (),
    card: Card | None = None,
    status: int = 200,
) -> HttpResponse:
    """A page of the theme, in the language and the time zone of the site.

    Its head names `feeds` next to the feed of the whole site, and `card` as its image.
    `data` holds plain values, never a model or the request, since a theme may come from anybody.
    """

    site = request.current_site
    with localized(site):
        # The link of a preview comes from the studio and shows the whole page.
        is_locked = passwords.is_locked(request, site) and "notice" not in data
        path = menu_path(request, template, data)
        data = {"site": site_data(site, is_locked=is_locked, path=path)} | data
        if site.password and not ("entry" in data and data["entry"]["is_unlisted"]):
            # Other sites cannot load the image.
            card = None
        data["content_for_head"] = head(request, template, data, feeds, card)
        html, shown_theme = render(site, template, data, is_locked=is_locked)
        html = with_stylesheets(html)

    response = HttpResponse(html, status=status)
    # LocaleMiddleware would name the language that the browser asks for.
    response["Content-Language"] = site.language
    return with_sources(request, response, html, data, shown_theme)


def menu_path(request: SiteRequest, template: str, data: dict[str, Any]) -> str:
    """The address that a menu has for the page."""

    if "entry" in data:
        # A preview has another one.
        return data["entry"]["url"]

    path = NUMBERED.sub("", request.path)
    is_start = template == "timeline" and path == reverse("home", urlconf=BLOG_URLCONF)
    # The address of the posts in a menu, which leads to the start while they are there.
    return list_url("blog", 1) if is_start else path


def stylesheets(html: str) -> str:
    """The CSS of a page: the <link> elements, in any form, and the colors."""

    head = html.partition("<body")[0]
    links = "".join(link for link in LINK.findall(head) if STYLESHEET.search(link))
    style = SETTINGS_STYLE.search(head)
    return links + (style[0] if style else "")


def with_stylesheets(html: str) -> str:
    """Give the frames of blocks for HTML the CSS of the page, so they look like the rest."""

    if not content.CODE_FRAME.search(html):
        return html

    links = escape(stylesheets(html))
    place = escape(custom_html.STYLESHEETS)
    # The first one is that of the frame. Later ones are a text of the block.
    return content.CODE_FRAME.sub(lambda frame: frame[0].replace(place, links, 1), html)


def theme_stylesheets(site: Site) -> str:
    """The same for the editor, from the smallest page of the theme."""

    with localized(site):
        data = {"site": site_data(site), "content_for_head": Markup("")}
        html, _theme = render(site, "404", data)
    return stylesheets(html)


def with_sources(
    request: SiteRequest,
    response: HttpResponse,
    html: str,
    data: dict[str, Any],
    shown_theme: theme.Theme,
) -> HttpResponse:
    """Allow what the page needs, and nothing else.

    These are the colors and the scripts of the theme, the frames of servers, such as for PeerTube,
    and the CSS and scripts of blocks for HTML.
    """

    shown = [each["content"] for each in shown_entries(data)]
    additions: dict[str, list[str]] = {}
    if style := SETTINGS_STYLE.search(html.partition("<body")[0]):
        additions["style-src"] = [source_hash(style[1])]
    if hosts := {host for html in shown for host in PLAYER.findall(html)}:
        additions["frame-src"] = [f"https://{host}" for host in sorted(hosts)]
    if any(CUSTOM_HTML in html for html in shown):
        # A frame follows the policy of its page.
        frames = [unescape(each[1]) for html in shown for each in content.CODE_FRAME.finditer(html)]
        found = [match for html in [*shown, *frames] for match in content.OWN_CODE.finditer(html)]
        for directive, kind in (("style-src", "css"), ("script-src", "js")):
            codes = {match[kind] for match in found} - {None}
            additions[directive] = [
                *additions.get(directive, []),
                *sorted(map(source_hash, codes)),
            ]
        # A hash does not work for attributes. They reach no more than the element they are on.
        additions["style-src-attr"] = [CSP.UNSAFE_INLINE]

    # Not every script of this host, since a theme without code may come from anybody. With htmx, it
    # could send requests to a studio on the same host in the name of a reader who is signed in.
    scripts = [request.build_absolute_uri(static(name)) for name in SCRIPTS]
    if shown_theme.address and shown_theme.has_scripts:
        # The folder, since a script may import others. Only a superadmin can upload such a theme.
        scripts.append(request.build_absolute_uri(shown_theme.address))
    return extend(request, response, additions, {"script-src": scripts})


def source_hash(code: str) -> str:
    """What admits exactly this code in a policy."""

    return f"'sha256-{b64encode(sha256(code.encode()).digest()).decode()}'"


def posts_per_page(site: Site) -> int:
    """How many posts a timeline of the blog shows. A theme may declare a number of its own."""

    try:
        found = site_themes.load(site, site.theme).posts_per_page
    except Exception:
        # render() fails at the same theme, tells the admins and shows the default one.
        found = None
    return found or PER_PAGE


def list_page(
    posts: EntryQuerySet, per_page: int, number: int | None, name: str, *args: str
) -> tuple[list[Post], dict[str, str | None]]:
    """The posts of one page of a list, newest first, and the paths of the pages next to it."""

    newest_first = posts.order_by("-published_at", "-pk")
    return part_of_list(newest_first, per_page, number, name, *args)


def part_of_list[T](
    items: Sequence[T] | QuerySet, per_page: int, number: int | None, name: str, *args: str
) -> tuple[list[T], dict[str, str | None]]:
    """The items of one page of a list, and the paths of the pages next to it."""

    paginator = Paginator(items, per_page)
    try:
        page = paginator.page(1 if number is None else number)
    except EmptyPage as error:
        raise Http404 from error

    urls = {
        "newer_url": list_url(name, page.number - 1, *args) if page.has_previous() else None,
        "older_url": list_url(name, page.number + 1, *args) if page.has_next() else None,
    }
    return list(page), urls


@require_safe
def home(request: SiteRequest, number: int | None = None) -> HttpResponse:
    """The start page that somebody chose, or else the latest posts."""

    page = start_page(request.current_site)
    if page and number is None:
        return entry_page(request, page)
    if page or number == 1:
        return short_redirect(list_url("blog" if page else "home", number or 1))
    return timeline(request, number, "home")


@require_safe
def latest(request: SiteRequest, number: int | None = None) -> HttpResponse:
    """The latest posts of a blog that starts with a page."""

    site = request.current_site
    if start_page(site) is None:
        # A page may have got this address before it was reserved.
        if number is None and find_entry(site, "blog"):
            return entry(request, "blog")
        return short_redirect(list_url("home", number or 1))
    if number == 1:
        return short_redirect(list_url("blog", 1))
    return timeline(request, number, "blog")


def timeline(request: SiteRequest, number: int | None, name: str) -> HttpResponse:
    card = sharing.site_card(request.current_site)
    data = home_data(request, number, name)
    return blog_page(request, "timeline", data, feeds=list(Post.Kind), card=card)


def home_data(
    request: SiteRequest, number: int | None = None, name: str = "home"
) -> dict[str, Any]:
    """The latest posts, in the list at the route `name`."""

    posts = Post.objects.filter(site=request.current_site).public()
    posts = posts.select_related("site", "author").prefetch_related("tags", "author__links")
    found, urls = list_page(posts, posts_per_page(request.current_site), number, name)
    archive_url = list_url("archive", 1) if found else None
    return {
        "posts": public_data(request, found),
        "archive_url": archive_url,
        "is_blog": name == "blog",
        **urls,
    }


@require_safe
def tag(request: SiteRequest, slug: str, number: int | None = None) -> HttpResponse:
    if number == 1:
        return short_redirect(list_url("tag", 1, slug))

    found_tag = get_object_or_404(Tag, site=request.current_site, slug=slug)
    posts = Post.objects.filter(tags=found_tag).public()
    posts = posts.select_related("site", "author").prefetch_related("tags", "author__links")
    per_page = posts_per_page(request.current_site)
    found, urls = list_page(posts, per_page, number, "tag", slug)
    if not found:
        # Its name may belong to a draft alone.
        raise Http404

    data = {"tag": tag_data(found_tag), "posts": public_data(request, found)}
    card = sharing.tag_card(request.current_site, found_tag)
    return blog_page(request, "timeline", data | urls, feeds=[found_tag], card=card)


def verified_accounts(site: Site) -> list[str]:
    """The accounts on Mastodon that may name the blog as a verified website.

    Mastodon looks for a link back on the start page. Links to other services stay out, since
    some sign people in through them, and an author could then pose as the blog.
    """

    if not site.shows_authors or not site.verifies_authors or site.password:
        return []

    posts = Post.objects.filter(site=site).public()
    # Superadmins need no role.
    in_team = Q(memberships__site=site) | Q(is_superuser=True)
    people = User.objects.filter(in_team, is_active=True, pk__in=posts.values("author"))
    links = ProfileLink.objects.filter(user__in=people.exclude(name=""), service="mastodon")
    links = links.order_by("user", "position", "pk")
    return [social.account_url(link.handle) for link in links if link.handle]


@require_safe
def author(request: SiteRequest, slug: str, number: int | None = None) -> HttpResponse:
    """A person and their posts on this blog."""

    site = request.current_site
    person = find_author(site, slug)
    if number == 1 or person.slug != slug:
        return short_redirect(list_url("author", number or 1, str(person.slug)))

    posts = Post.objects.filter(site=site, author=person).public()
    posts = posts.select_related("site", "author").prefetch_related("tags", "author__links")
    found, urls = list_page(posts, posts_per_page(site), number, "author", slug)
    data = {
        "author": person_data(site, person, list_url("author", 1, slug)),
        "posts": public_data(request, found),
    }
    card = sharing.author_card(site, person)
    return blog_page(request, "timeline", data | urls, feeds=[person], card=card)


@require_safe
def archive(request: SiteRequest, number: int | None = None) -> HttpResponse:
    """The titles of all posts by year."""

    if number == 1:
        return short_redirect(list_url("archive", 1))

    site = request.current_site
    posts = Post.objects.filter(site=site).public()
    found, urls = list_page(posts, PER_ARCHIVE_PAGE, number, "archive")

    shown = first_images(site, found)
    years = [
        {"year": each, "posts": [archive_data(post, shown.get(post.pk)) for post in group]}
        for each, group in groupby(found, lambda post: year_of(site, post))
    ]
    return blog_page(request, "archive", {"years": years} | urls, card=sharing.site_card(site))


def year_of(site: Site, post: Post) -> int:
    return timezone.localtime(post.published_at, ZoneInfo(site.time_zone)).year


@require_safe
def photos(request: SiteRequest, number: int | None = None) -> HttpResponse:
    """All images of the public posts by year. Each one leads to its post."""

    site = request.current_site
    if number is None and Page.objects.filter(site=site, slug="photos").public().exists():
        # A page may have got this address before it was reserved.
        return entry(request, "photos")
    if number == 1:
        return short_redirect(list_url("photos", 1))

    found, urls = part_of_list(photos_of(site), PER_PHOTOS_PAGE, number, "photos")
    posts = Post.objects.in_bulk({pk for _, pk in found})
    shown = Image.objects.in_bulk({image for image, _ in found})
    names = {pk: name_of_post(post, None) for pk, post in posts.items()}
    years = [
        {
            "year": each,
            "photos": [
                {
                    "image": picture_data(images.picture(shown[image])),
                    "title": names[pk],
                    "url": entry_path(posts[pk]),
                    "date": posts[pk].published_at,
                }
                for image, pk in group
            ],
        }
        for each, group in groupby(found, lambda photo: year_of(site, posts[photo[1]]))
    ]
    return blog_page(request, "photos", {"years": years} | urls, card=sharing.site_card(site))


def photos_of(site: Site) -> list[tuple[int, int]]:
    """The number of each image in the public posts, with that of the newest post showing it."""

    placed = ImageUse.objects.filter(
        place=ImageUse.Place.PUBLIC,
        position__isnull=False,
        post__in=Post.objects.filter(site=site).public(),
    )
    newest = placed.order_by("image_id", "-post__published_at", "-post_id").distinct("image_id")
    found = ImageUse.objects.filter(pk__in=newest.values("pk"))
    found = found.order_by("-post__published_at", "-post_id", "position")
    return list(found.values_list("image", "post"))


@require_safe
def search(request: SiteRequest) -> HttpResponse:
    """The public posts and pages that fit a query, the best ones first."""

    site = request.current_site
    if Page.objects.filter(site=site, slug="search").public().exists():
        # A page may have got this address before it was reserved.
        return entry(request, "search")

    query = search_words(request)[:SEARCH_LENGTH]
    data: dict[str, Any] = {
        "query": query, "problem": "", "number": 0, "hits": [],
        "previous_url": None, "next_url": None,
    }  # fmt: skip
    status = HTTPStatus.OK
    if query:
        if HourlyCount.admits(f"searches from {passwords.reader_key(request)}", SEARCHES_PER_HOUR):
            data |= search_data(site, query, request.GET.get("page"))
        else:
            data["problem"], status = "too_many_searches", HTTPStatus.TOO_MANY_REQUESTS

    response = blog_page(request, "search", data, card=sharing.site_card(site), status=status)
    # The page cache knows no query.
    add_never_cache_headers(response)
    return unlisted(response)


def search_data(site: Site, query: str, number: str | None) -> dict[str, Any]:
    """One page of the hits. Any `number` that is none leads to the first page."""

    asked = Search(query, site.language, is_public=True)
    models = (Post, Page)
    found = []
    for model in models:
        entries = model.objects.filter(site=site).public().filter(asked.condition)
        rows = entries.order_by().values_list(asked.rank, "published_at", "pk")
        found += [(*row, model) for row in rows]
    found.sort(key=lambda row: row[:3], reverse=True)

    page = Paginator(found, PER_SEARCH_PAGE).get_page(number)
    shown, passages = {}, {}
    for model in models:
        chosen = model.objects.filter(pk__in=[row[2] for row in page if row[3] is model])
        entries = chosen.defer(*SEARCH_FIELDS).select_related("site")
        shown |= {(model, each.pk): each for each in entries}
        passages |= {(model, pk): each for pk, each in asked.passages(chosen).items()}

    # An entry may be gone since the first query.
    keys = [(row[3], row[2]) for row in page if (row[3], row[2]) in shown]
    images = first_images(site, [shown[key] for key in keys if key[0] is Post])
    hits = []
    for key in keys:
        entry = shown[key]
        if isinstance(entry, Post):
            hit = archive_data(entry, images.get(entry.pk))
        else:
            # The title of the start page is a name for the studio. Pages show no date.
            title = site.name if entry.is_start_page else entry.title
            hit = {"kind": "page", "title": title, "url": entry_path(entry), "date": None}
        hits.append(hit | {"passage": passage_html(passages.get(key, []))})

    def url(number: int) -> str:
        values = {"q": query} | ({"page": number} if number > 1 else {})
        return reverse("search", urlconf=BLOG_URLCONF, query=values)

    return {
        "number": len(found),
        "hits": hits,
        "previous_url": url(page.previous_page_number()) if page.has_previous() else None,
        "next_url": url(page.next_page_number()) if page.has_next() else None,
    }


def passage_html(pieces: list[str]) -> Markup:
    """The words that Search.passages() found, with <mark> elements."""

    mark = Markup("<mark>{}</mark>")
    return Markup("").join(mark.format(piece) if n % 2 else piece for n, piece in enumerate(pieces))


@require_safe
def series(request: SiteRequest, slug: str) -> HttpResponse:
    """The parts of a series in their order."""

    found = get_object_or_404(Series, site=request.current_site, slug=slug)
    parts = Post.objects.filter(series=found).public().in_series()
    if not parts:
        # Its name may belong to a draft alone.
        raise Http404

    shown = first_images(request.current_site, parts)
    data = {
        "series": series_data(found),
        "parts": [
            archive_data(post, shown.get(post.pk)) | {"lead": post.excerpt} for post in parts
        ],
    }
    card = sharing.series_card(request.current_site, found)
    return blog_page(request, "series", data, card=card)


@require_http_methods(["GET", "HEAD", "POST"])
def entry(request: SiteRequest, address: str) -> HttpResponse:
    """A post or page. Only the form for a password sends a POST."""

    found = find_entry(request.current_site, address, with_unlisted=True)
    if found is None:
        if is_withdrawn(request.current_site, address):
            return blog_page(request, "404", {}, status=410)
        if address == OLD_FEED:
            return short_redirect(feed_url("atom"))
        raise Http404

    if found.address != address or found.is_start_page:
        return short_redirect(entry_path(found))
    return entry_page(request, found)


def entry_page(request: SiteRequest, found: Entry) -> HttpResponse:
    is_protected = isinstance(found, Post) and found.password != ""
    if is_protected and (request.method == "POST" or not passwords.is_known(request, found)):
        return password_page(request, found)
    if request.method == "POST":
        # The form was still open when the post lost its password.
        return redirect(entry_path(found))

    data = {"entry": page_data(request, found), "mentions": mention_data(found)}
    # The image would show the title to everybody.
    card = None if is_protected else sharing.entry_card(request.current_site, found)
    response = blog_page(request, "entry", data, card=card)
    if is_protected:
        add_never_cache_headers(response)
    return unlisted(response) if data["entry"]["is_unlisted"] else response


def password_page(
    request: SiteRequest,
    protected: passwords.Protected,
    *,
    status: HTTPStatus = HTTPStatus.OK,
    action: str = "",
) -> HttpResponse:
    """The form in front of a post or the blog, which tells nothing about it, or the way in.

    It leads back to its own address, or to `action`.
    """

    problem = ""
    if request.method == "POST":
        problem = passwords.problem_with(request, protected)
        if not problem:
            response = redirect(action or request.path)
            passwords.remember(response, protected)
            return response

        is_limit = problem == "too_many_attempts"
        status = HTTPStatus.TOO_MANY_REQUESTS if is_limit else HTTPStatus.FORBIDDEN

    heading = "protected" if isinstance(protected, Post) else "protected_blog"
    data = {"heading": heading, "problem": problem, "action": action}
    response = blog_page(request, "password", data, status=status)
    add_never_cache_headers(response)
    return unlisted(response)


def unlisted(response: HttpResponse) -> HttpResponse:
    """Keep the page out of search engines."""

    response["X-Robots-Tag"] = "noindex, nofollow"
    return response


@require_safe
def site_card(request: SiteRequest, key: str) -> HttpResponse:
    card = sharing.site_card(request.current_site)
    return sharing.card_response(card, key, card_url(card, {}))


@require_safe
def tag_card(request: SiteRequest, slug: str, key: str) -> HttpResponse:
    found = get_object_or_404(Tag, site=request.current_site, slug=slug)
    if not Post.objects.filter(tags=found).public().exists():
        raise Http404

    card = sharing.tag_card(request.current_site, found)
    return sharing.card_response(card, key, card_url(card, {"tag": tag_data(found)}))


@require_safe
def series_card(request: SiteRequest, slug: str, key: str) -> HttpResponse:
    found = get_object_or_404(Series, site=request.current_site, slug=slug)
    if not Post.objects.filter(series=found).public().exists():
        raise Http404

    card = sharing.series_card(request.current_site, found)
    return sharing.card_response(card, key, card_url(card, {"series": series_data(found)}))


@require_safe
def author_card(request: SiteRequest, slug: str, key: str) -> HttpResponse:
    site = request.current_site
    found = find_author(site, slug)
    card = sharing.author_card(site, found)
    url = list_url("author", 1, str(found.slug))
    return sharing.card_response(card, key, card_url(card, {"author": {"url": url}}))


@require_safe
def entry_card(request: SiteRequest, address: str, key: str) -> HttpResponse:
    found = find_entry(request.current_site, address, with_unlisted=True)
    if found is None or (isinstance(found, Post) and found.password):
        raise Http404

    card = sharing.entry_card(request.current_site, found)
    return sharing.card_response(card, key, card_url(card, {"entry": {"address": found.address}}))


class HomeSitemap(Sitemap):
    """The lists of the latest posts. A start page is among the pages."""

    def __init__(self, site: Site) -> None:
        self.has_start_page = start_page(site) is not None

    def items(self) -> list[str]:
        return [list_url("blog" if self.has_start_page else "home", 1)]

    def location(self, item: str) -> str:
        return item


class EntrySitemap(Sitemap):
    """Needs entries that know their site already, such as `site.posts`."""

    # What the address and the date of an entry come from.
    FIELDS = ("site", "slug", "status", "published_at", "updated_at", "trashed_at")

    def __init__(self, entries: EntryQuerySet, *more: str) -> None:
        found = entries.public().only(*self.FIELDS, *more)
        # A list, since Django reads the items three times.
        self.entries = list(found.order_by("-published_at", "-pk"))

    def items(self) -> list[Entry]:
        return self.entries

    def location(self, item: Entry) -> str:
        return entry_path(item)

    def lastmod(self, item: Entry) -> datetime | None:
        return item.updated_at or item.published_at


@require_safe
def sitemap(request: SiteRequest) -> HttpResponse:
    site = request.current_site
    sections = {
        "home": HomeSitemap(site),
        "pages": EntrySitemap(site.pages),  # ty: ignore[missing-attribute]
        "posts": EntrySitemap(site.posts, "code", "secret", "is_unlisted"),  # ty: ignore[missing-attribute]
    }
    return sitemap_view(request, sections)


@require_safe
def robots(request: SiteRequest) -> HttpResponse:
    # Previews are not named here: a robot has to open one to learn that it must not list it.
    sitemap_url = request.build_absolute_uri(reverse("sitemap", urlconf=BLOG_URLCONF))
    site = request.current_site
    closed = STUDIO_PATH if is_studio(request.get_host()) else ""
    groups = [
        f"User-agent: *\nDisallow: {closed}".rstrip(),
        *([] if site.password else [f"Sitemap: {sitemap_url}"]),
    ]
    if site.ai_bots == Site.AIBots.BLOCK:
        refused = refused_names(admits_assistants=site.ai_assistants)
        names = "\n".join(f"User-agent: {name}" for name in refused if name not in AMBIGUOUS)
        groups.insert(0, f"{names}\nDisallow: /")
    return HttpResponse("\n\n".join(groups) + "\n", content_type="text/plain")


def not_found(request: HttpRequest, exception: Exception) -> HttpResponse:
    """The handler404 of the blogs. DEBUG shows Django's own page instead."""

    request = cast(SiteRequest, request)
    if passwords.is_locked(request, request.current_site):
        # The middleware sees no request that fits no route.
        status = HTTPStatus.NOT_FOUND
        return password_page(request, request.current_site, status=status, action="/")
    return blog_page(request, "404", {}, status=404)
