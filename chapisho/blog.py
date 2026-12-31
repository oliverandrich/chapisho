# SPDX-License-Identifier: AGPL-3.0-or-later
"""The public pages of a site: the timeline, posts and pages. A theme gives them their looks."""

import json
import logging
import re
from base64 import b64encode
from collections import defaultdict
from collections.abc import Generator, Iterable, Sequence
from contextlib import contextmanager
from dataclasses import asdict, replace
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
from django.utils import timezone, translation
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
    CODE_LENGTH,
    SEARCH_FIELDS,
    SECRET_LENGTH,
    Avatar,
    Draft,
    Entry,
    EntryQuerySet,
    HourlyCount,
    Image,
    ImageUse,
    Link,
    MastodonAccount,
    MastodonStatus,
    Mention,
    Page,
    Post,
    PostDetails,
    PostDraft,
    ProfileLink,
    SentMention,
    Series,
    Site,
    Tag,
    User,
)
from chapisho.policy import extend
from chapisho.search import Search

logger = logging.getLogger(__name__)

PER_PAGE = 10
PER_ARCHIVE_PAGE = 100
# Full rows of three and of four.
PER_PHOTOS_PAGE = 60
PER_SEARCH_PAGE = 20
# From one address, against programs that search without an end.
SEARCHES_PER_HOUR = 60
SEARCH_LENGTH = 200
# For a post without a title.
NAME_LENGTH = 80
FEED_TYPES = {"atom": "application/atom+xml", "json": "application/feed+json"}
DESCRIPTION_LENGTH = 200
# The newest ones below an entry.
MENTIONS_LENGTH = 200

# No text holds it, since it is escaped.
CUSTOM_HTML = '<div class="custom-html'
# All that a blog loads, by head() and by the frames of blocks for HTML.
SCRIPTS = (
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
# The code of a post, alone or behind its slug.
POST_ADDRESS = re.compile(
    rf"(?:.*-)?([a-z0-9]{{{CODE_LENGTH}}}|[a-z0-9]{{{SECRET_LENGTH}}})", re.IGNORECASE
)


def icon_link_data(link: Link | ProfileLink) -> dict[str, Any]:
    """What a theme gets of a link to a profile, of the site or of a person."""

    return {
        "title": str(link),
        "url": link.url,
        "icon": link.icon,
        "is_profile": social.service(link.service).is_profile,
    }


def picture_data(picture: content.Picture) -> dict[str, Any]:
    """What a theme gets of an image. The date is for the feeds."""

    data = asdict(picture)
    del data["texts_changed_at"]
    return data


def site_data(site: Site, *, is_locked: bool = False, path: str = "") -> dict[str, Any]:
    """What a theme gets about the site: its name, its icon and its links.

    Those to `path` in the menu and the footer are marked as the present page.
    A reader who does not know the password of the site gets its name alone.
    """

    links: dict[str, list[dict[str, Any]]] = {place.value: [] for place in Link.Place}
    data = {
        "name": site.name,
        "description": "",
        "language": site.language,
        "icon": None,
        # A blog with a password has no feeds.
        "feed_url": "" if site.password else feed_url("atom"),
        **links,
    }
    if is_locked:
        return data

    found = Link.objects.filter(site=site).select_related("page__site")
    unused = ("content", *SEARCH_FIELDS)
    for link in found.defer(*(f"page__{name}" for name in unused)):
        if link.service:
            links[link.place].append(icon_link_data(link))
        elif link.page is None:
            shown = {"title": link.title, "url": link.url, "is_current": link.url == path}
            links[link.place].append(shown)
        elif link.page.is_reachable:
            title = link.title or link.page.title or link.page.address
            url = entry_path(link.page)
            links[link.place].append({"title": title, "url": url, "is_current": url == path})

    icon = site.icon_image(site_icon.MEDIUM) if site.icon else None
    return data | links | {"description": Markup(site.description_html), "icon": icon}


# Every post, those of one kind, of one tag or of one person.
type FeedChoice = Post.Kind | Tag | User | None


def feed_url(form: str, choice: FeedChoice = None) -> str:
    """The path of a feed in the format `form`, "atom" or "json", for the posts of `choice`."""

    if isinstance(choice, Tag | User):
        name = "tag" if isinstance(choice, Tag) else "author"
        return reverse(f"{name}_{form}", args=[choice.slug], urlconf=BLOG_URLCONF)
    if choice:
        return reverse(f"kind_{form}", args=[choice.value], urlconf=BLOG_URLCONF)
    return reverse(form, urlconf=BLOG_URLCONF)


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


def card_url(card: Card, data: dict[str, Any]) -> str:
    """The path of the image for the page that `data` describes."""

    if "entry" in data:
        address = data["entry"]["address"]
        return reverse("entry_card", args=[address, card.key], urlconf=BLOG_URLCONF)
    if "tag" in data:
        slug = data["tag"]["url"].strip("/").rpartition("/")[2]
        return reverse("tag_card", args=[slug, card.key], urlconf=BLOG_URLCONF)
    if "series" in data:
        slug = data["series"]["url"].strip("/").rpartition("/")[2]
        return reverse("series_card", args=[slug, card.key], urlconf=BLOG_URLCONF)
    if "author" in data:
        slug = data["author"]["url"].strip("/").rpartition("/")[2]
        return reverse("author_card", args=[slug, card.key], urlconf=BLOG_URLCONF)
    return reverse("site_card", args=[card.key], urlconf=BLOG_URLCONF)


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
    scripts = [embed_script(site, data), html_block_script(data), lightbox(data)]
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


def lightbox(data: dict[str, Any]) -> Markup:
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
    }
    attributes = Markup("").join(
        Markup(' data-{}="{}"').format(name, text) for name, text in texts.items()
    )
    return Markup(
        '<link rel="stylesheet" href="{}"><script type="module" src="{}" data-lightbox{}></script>'
    ).format(static("css/lightbox.css"), static("js/lightbox.mjs"), attributes)


def theme_images(site: Site, found: theme.Theme, stored: object) -> dict[str, Any]:
    """What a theme gets for each of its settings for an image, or nothing without one."""

    chosen = found.images(stored)
    if not chosen:
        return {}

    shown = Image.objects.filter(site=site, pk__in=chosen.values()).in_bulk()
    return {
        key: picture_data(images.picture(shown[pk])) if pk in shown else None
        for key, pk in chosen.items()
    }


def themed(
    site: Site, name: str, template: str, data: dict[str, Any], *, is_locked: bool = False
) -> str:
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
    return found.render(template, data)


def render(site: Site, template: str, data: dict[str, Any], *, is_locked: bool = False) -> str:
    """The page in the theme of the site, or in the default theme if that one fails."""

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


@contextmanager
def localized(site: Site) -> Generator[None]:
    """Write dates as the readers of the site expect them, whatever their browser asks for."""

    with translation.override(site.language), timezone.override(site.time_zone):
        yield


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
        html = with_stylesheets(render(site, template, data, is_locked=is_locked))

    response = HttpResponse(html, status=status)
    # LocaleMiddleware would name the language that the browser asks for.
    response["Content-Language"] = site.language
    return with_sources(request, response, html, data)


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
        return stylesheets(render(site, "404", data))


def with_sources(
    request: SiteRequest, response: HttpResponse, html: str, data: dict[str, Any]
) -> HttpResponse:
    """Allow what the page needs, and nothing else.

    These are the colors of the theme, the frames of servers, such as for PeerTube, and the CSS
    and scripts of blocks for HTML.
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

    # Not every script of this host, since a theme may come from anybody. With htmx, it could send
    # requests to a studio on the same host in the name of a reader who is signed in.
    scripts = [request.build_absolute_uri(static(name)) for name in SCRIPTS]
    return extend(request, response, additions, {"script-src": scripts})


def source_hash(code: str) -> str:
    """What admits exactly this code in a policy."""

    return f"'sha256-{b64encode(sha256(code.encode()).digest()).decode()}'"


def entry_path(entry: Entry, address: str | None = None) -> str:
    """The path on the blog, or "" for a page that has no address yet.

    `address` replaces the one that readers know, such as with that of the draft.
    """

    address = entry.address if address is None else address
    if not address:
        return ""
    if entry.is_start_page:
        return list_url("home", 1)
    return reverse("entry", args=[address], urlconf=BLOG_URLCONF)


def markdown_path(entry: Entry) -> str:
    return reverse("entry_markdown", args=[entry.address], urlconf=BLOG_URLCONF)


def tag_data(tag: Tag) -> dict[str, str]:
    return {
        "name": tag.name,
        "url": list_url("tag", 1, tag.slug),
        "description": Markup(tag.description_html),
    }


def series_data(series: Series) -> dict[str, str]:
    return {
        "name": series.name,
        "url": list_url("series", 1, series.slug),
        "description": Markup(series.description_html),
    }


def series_of(text: Entry | Draft) -> content.SeriesBox | None:
    """The series of a post or of its draft, without its parts."""

    series = text.shown_series if isinstance(text, Post | PostDraft) else None
    if series is None:
        return None
    return content.SeriesBox(series.name, list_url("series", 1, series.slug), series.shows_box)


def series_box(entry: Entry, *, is_public: bool = True) -> content.SeriesBox | None:
    """The same with the public parts. The draft sees itself among them in any case."""

    post = cast(Post, entry)
    series = series_of(entry if is_public else entry.draft)
    if series is None:
        return None

    # A new series has no number and no parts.
    found = Post.objects.filter(series=post.series_id if is_public else post.draft.series_id)
    shown = Q(pk__in=found.public().values("pk"))
    if not is_public:
        shown |= Q(pk=entry.pk)
    posts = [] if post.draft.new_series and not is_public else list(found.filter(shown).in_series())
    if not is_public and post not in posts:
        # Publishing puts it there.
        posts.append(post)
    first = first_images(entry.site, posts)
    parts = [
        content.Part(
            entry.label
            if post == entry and not is_public
            else name_of_post(post, first.get(post.pk)),
            entry_path(post),
            is_current=post == entry,
        )
        for post in posts
    ]
    # The page of the series does not exist either then.
    return replace(series, parts=parts) if parts else None


def entry_data(
    entry: Entry,
    pictures: dict[int, content.Picture],
    *,
    is_public: bool = True,
    series: content.SeriesBox | None = None,
) -> dict[str, Any]:
    """What a theme gets about a post or page: the version of its readers or the draft.

    Only the page of a post passes its `series`, since lists leave the box out.
    """

    text = entry if is_public else entry.draft
    state, excerpt = text.content, text.excerpt
    with localized(entry.site):
        html = content.render(state, pictures, on_page=True, series=series)
    of_post = text if isinstance(text, Post | PostDraft) else None
    is_unlisted = of_post is not None and of_post.is_unlisted
    # The page of a tag does not show an unlisted post, and may not exist without it.
    tags = of_post.shown_tags if of_post and not is_unlisted else []
    return {
        "is_unlisted": is_unlisted,
        "is_start_page": entry.is_start_page,
        "kind": entry.kind if isinstance(entry, Post) else "page",
        "title": text.title,
        "url": entry_path(entry, text.address),
        # Unlike the URL, it stays the same for a start page.
        "address": text.address,
        "reference": reference_data(of_post),
        "author": author_data(entry),
        "date": text.published_at or timezone.now(),
        "updated": entry.updated_at or text.published_at,
        "images": [picture_data(picture) for picture in content.shown_images(state, pictures)],
        "cover": cover_data(entry, text.cover, pictures),
        "content": Markup(html),
        # The first words of the text would stand there twice.
        "lead": excerpt,
        "excerpt": excerpt or content.teaser(html, Entry.EXCERPT_LENGTH),
        # Search engines cut a longer one, but that of the author stays whole.
        "description": text.share_description
        or excerpt
        or content.teaser(html, DESCRIPTION_LENGTH),
        "share_title": text.share_title,
        "minutes": content.reading_minutes(content.plain_text(html)),
        "tags": [tag_data(tag) for tag in tags],
    }


def cover_data(
    entry: Entry, cover: dict, pictures: dict[int, content.Picture]
) -> dict[str, Any] | None:
    """The image above the text, if the site uses covers."""

    picture = pictures.get(cover.get("image", 0))
    if picture is None or not entry.may_have_cover:
        return None
    return picture_data(picture) | {"caption": cover.get("caption", "")}


def reference_data(post: PostDetails | None) -> dict[str, str] | None:
    """The page that a post answers, likes or shares. Its title comes from there."""

    if post is None or not post.reference:
        return None
    return {
        "kind": post.reference_kind,
        "url": post.reference,
        "title": post.reference_name,
        "host": post.reference_host,
    }


def author_of(entry: Entry) -> User | None:
    """The person the blog names. The username is the login, so it is no substitute for a name."""

    if not isinstance(entry, Post) or not entry.site.shows_authors:
        return None
    return entry.author if entry.author and entry.author.name else None


def author_data(entry: Entry) -> dict[str, Any] | None:
    author = author_of(entry)
    if author is None:
        return None

    # Without a public post, the person has no page. An unlisted one or a draft may be the only one.
    is_public = isinstance(entry, Post) and entry.is_reachable and not entry.is_unlisted
    url = list_url("author", 1, author.slug) if author.slug and is_public else ""
    return person_data(entry.site, author, url)


def person_data(site: Site, author: User, url: str) -> dict[str, Any]:
    """What a theme gets about a person. `url` leads to their page on the blog."""

    # The view runs in the language that the browser asks for.
    found = author.links.all()  # ty: ignore[missing-attribute]
    with translation.override(site.language):
        links = [icon_link_data(link) for link in found]
    return {
        "name": author.name,
        "url": url,
        "bio": author.bio,
        "photo": author.photo.url if author.photo else "",
        "links": links,
        "handle": next((link.handle for link in found if link.handle), ""),
    }


def page_data(request: SiteRequest, entry: Entry) -> dict[str, Any]:
    """The same for the page of its own."""

    site = request.current_site
    pictures = images.pictures(site, entry.shown_content)
    # An unlisted post stays open on a locked blog, but the titles of the others do not.
    series = None if passwords.is_locked(request, site) else series_box(entry)
    return entry_data(entry, pictures, series=series)


def public_data(request: SiteRequest, entries: Sequence[Entry]) -> list[dict[str, Any]]:
    contents = (entry.shown_content for entry in entries)
    pictures = images.pictures(request.current_site, *contents)
    return [entry_data(entry, pictures) for entry in entries]


def mention_data(entry: Entry) -> dict[str, Any]:
    """The approved reactions to a post or page. The words in them come from strangers."""

    field = "post" if isinstance(entry, Post) else "page"
    shown = Mention.objects.filter(**{field: entry}, status=Mention.Status.SHOWN)
    names = {"likes": Mention.Kind.LIKE, "reposts": Mention.Kind.REPOST}
    # Each has a limit of its own, so that many of one kind leave room for the replies.
    replies = shown.exclude(kind__in=names.values())[:MENTIONS_LENGTH]
    # Of those on a network, readers see the number alone.
    named = shown.filter(origin=Mention.Origin.WEBMENTION)
    people = {name: named.filter(kind=kind)[:MENTIONS_LENGTH] for name, kind in names.items()}
    return {
        "replies": reply_data(entry, list(replies)),
        "networks": network_data(entry, shown),
        **{
            name: [{"name": each.author_name or each.host, "url": each.url} for each in found]
            for name, found in people.items()
        },
    }


def network_data(entry: Entry, shown: QuerySet[Mention]) -> list[dict[str, Any]]:
    """The networks that a post is on, and how many people like and share it there."""

    if not isinstance(entry, Post):
        return []
    found = MastodonStatus.objects.filter(post=entry).exclude(status_id="").exclude(url="")
    status = found.exclude(problem=MastodonStatus.Problem.GONE).first()
    if status is None:
        return []

    # Those of a former status are not on the page behind the link.
    people = shown.filter(source__startswith=f"{status.source}/")
    return [
        {
            "name": Mention.Origin.MASTODON.label,
            "url": status.url,
            "likes": people.filter(kind=Mention.Kind.LIKE).count(),
            "reposts": people.filter(kind=Mention.Kind.REPOST).count(),
        }
    ]


def reply_data(entry: Entry, replies: list[Mention]) -> list[dict[str, Any]]:
    """The replies in the order of the conversation, each with its `depth` below the post.

    Liquid has no recursion for a tree that is safe with the replies of strangers.
    """

    known = {reply.source: reply for reply in replies}
    # Readers may not see a reply that another one answers.
    parents = {}
    if any(reply.answers for reply in replies):
        parents = dict(entry.mentions.exclude(answers="").values_list("source", "answers"))  # ty: ignore[missing-attribute]

    def above(reply: Mention) -> str:
        """The next reply above that readers see."""

        passed = {reply.source}
        source = reply.answers
        while source and source not in known:
            if source in passed:
                return ""
            passed.add(source)
            source = parents.get(source, "")
        return source

    below = defaultdict(list)
    # The oldest first, since a conversation starts there.
    for reply in sorted(replies, key=lambda reply: reply.published_at or reply.received_at):
        below[above(reply)].append(reply)

    people = {reply.person for reply in replies if reply.person}
    avatars = Avatar.objects.filter(site=entry.site_id, person__in=people)
    pictures = {avatar.person: avatar.file.url for avatar in avatars}

    data = []
    waiting = [(reply, 0) for reply in reversed(below.pop("", []))]
    while waiting or below:
        if not waiting:
            # Replies that answer each other in a circle, which no server should send.
            waiting = [(each, 0) for each in reversed(below.pop(next(iter(below))))]
        reply, depth = waiting.pop()
        waiting += [(each, depth + 1) for each in reversed(below.pop(reply.source, []))]
        answered = known.get(reply.answers)
        data.append(
            {
                "name": name_of(reply),
                "url": reply.url,
                "title": reply.title,
                "warning": reply.warning,
                "text": reply.text,
                "date": reply.published_at or reply.received_at,
                "avatar": pictures.get(reply.person, ""),
                "attachments": reply.attachments,
                "is_own": reply.is_own,
                "depth": depth,
                "to": name_of(answered) if answered else "",
                "on": place_of(reply),
            }
        )
    return data


def name_of(mention: Mention) -> str:
    return mention.author_name or mention.person or mention.host


def place_of(mention: Mention) -> str:
    """The network of a reply, or the site that sent it unless its host is the name already."""

    if mention.origin != Mention.Origin.WEBMENTION:
        return mention.get_origin_display()
    return mention.host.removeprefix("www.") if name_of(mention) != mention.host else ""


def list_url(name: str, number: int, *args: str) -> str:
    """The path of page `number` of a list. The first page has no number."""

    if number == 1:
        return reverse(name, args=args, urlconf=BLOG_URLCONF)
    return reverse(f"{name}_page", args=[*args, number], urlconf=BLOG_URLCONF)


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


def start_page(site: Site) -> Page | None:
    """The page at the start of the blog, if readers can open it."""

    if site.start_page_id is None:
        return None
    pages = Page.objects.filter(site=site).public().select_related("site")
    return pages.filter(pk=site.start_page_id).first()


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
    found, urls = list_page(posts, PER_PAGE, number, name)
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
    found, urls = list_page(posts, PER_PAGE, number, "tag", slug)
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


def find_author(site: Site, slug: str) -> User:
    """The person with this address, or with this former one, who has a page on the blog."""

    if not site.shows_authors:
        raise Http404
    posts = Post.objects.filter(site=site).public()
    people = User.objects.filter(pk__in=posts.values("author")).exclude(name="").exclude(slug=None)
    return get_object_or_404(people.filter(Q(slug=slug) | Q(addresses__slug=slug)).distinct())


@require_safe
def author(request: SiteRequest, slug: str, number: int | None = None) -> HttpResponse:
    """A person and their posts on this blog."""

    site = request.current_site
    person = find_author(site, slug)
    if number == 1 or person.slug != slug:
        return short_redirect(list_url("author", number or 1, str(person.slug)))

    posts = Post.objects.filter(site=site, author=person).public()
    posts = posts.select_related("site", "author").prefetch_related("tags", "author__links")
    found, urls = list_page(posts, PER_PAGE, number, "author", slug)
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


def first_images(site: Site, posts: Iterable[Post]) -> dict[int, content.Picture]:
    """The first image of each photo, with the number of the post as key."""

    # The preview of a series holds a post that may never have been public.
    photos = [post for post in posts if post.kind == Post.Kind.PHOTO and post.content]
    pictures = images.pictures(site, *(post.content for post in photos))
    shown = {post.pk: content.shown_images(post.content, pictures) for post in photos}
    return {pk: first for pk, found in shown.items() if (first := next(found, None))}


def name_of_post(post: Post, image: content.Picture | None) -> str:
    """Notes have no title, and photos may have no words but those about their images."""

    if post.title:
        return post.title

    names = (
        content.first_caption(post.content) if post.kind == Post.Kind.PHOTO else "",
        content.plain_text(content.render(post.content, {})),
        image.alt if image else "",
    )
    name = next((name for name in names if name.strip()), "")
    return content.whole_words(name, NAME_LENGTH) or post.reference_name


def archive_data(post: Post, image: content.Picture | None) -> dict[str, Any]:
    """What a theme gets of a post in the archive. `image` may name a photo without a title."""

    return {
        "kind": post.kind,
        "title": name_of_post(post, image),
        "url": entry_path(post),
        "date": post.published_at,
    }


def find_entry(site: Site, address: str, *, with_unlisted: bool = False) -> Entry | None:
    """The public post or page at `address`, or the one that a former address belongs to.

    Only a caller for readers who have the link asks for unlisted posts as well.
    """

    pages = Page.objects.filter(site=site).public().select_related("site")
    if page := pages.filter(slug=address).first():
        return page

    post = None
    if match := POST_ADDRESS.fullmatch(address):
        ending = match[1].lower()
        posts = Post.objects.filter(site=site)
        if len(ending) == SECRET_LENGTH:
            posts = posts.filter(secret=ending)
            posts = posts.reachable() if with_unlisted else posts.public()
        else:
            posts = posts.filter(code=ending).public()
        post = posts.select_related("site").first()
    if post and post.address == address:
        return post

    # The end of a former address may look like the code of a post.
    former = pages.filter(addresses__slug=address).order_by("-addresses__used_at")
    return former.first() or post


def is_withdrawn(site: Site, address: str) -> bool:
    """Whether other sites learned that the entry is gone.

    They delete a mention only if the address says that it is gone for good.
    """

    gone = SentMention.objects.filter(site=site, is_withdrawn=True)
    return gone.filter(source__endswith=f"/{address}/").exists()


@require_http_methods(["GET", "HEAD", "POST"])
def entry(request: SiteRequest, address: str) -> HttpResponse:
    """A post or page. Only the form for a password sends a POST."""

    found = find_entry(request.current_site, address, with_unlisted=True)
    if found is None:
        if is_withdrawn(request.current_site, address):
            return blog_page(request, "404", {}, status=410)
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
