# SPDX-License-Identifier: AGPL-3.0-or-later
"""The feeds of a blog, as Atom and as JSON Feed, with the whole text of its newest posts."""

import re
import uuid
from dataclasses import dataclass, replace
from datetime import datetime
from typing import cast

from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404
from django.utils import translation
from django.utils.feedgenerator import Atom1Feed
from django.utils.html import escape, format_html
from django.utils.translation import pgettext
from django.views.decorators.http import require_safe

from chapisho import content, images
from chapisho.addresses import FeedChoice, entry_path, feed_url, find_author, list_url
from chapisho.blog import feed_title
from chapisho.middleware import SiteRequest, short_redirect
from chapisho.models import Post, Tag, User
from chapisho.theme_data import author_of, localized, series_of

LENGTH = 20

# Characters that no XML document may hold.
FORBIDDEN = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")
# Attributes hold no bare ">". The text of a block for HTML may hold quotes, so only tags count.
TAG = re.compile(r"<[a-z][^>]*>", re.IGNORECASE)
# A path or a fragment at the start of an attribute, or a path after a comma in a srcset.
LOCAL_URL = re.compile(r'(\s(?:src|href|poster|action|srcset)=")(/(?!/)|#)')
SRCSET = re.compile(r'\ssrcset="[^"]*"')
CANDIDATE = re.compile(r"(,\s*)(/(?!/))")


def with_full_urls(tag: str, starts: dict[str, str]) -> str:
    """The tag with complete addresses. `starts` holds what stands for a leading / and #."""

    def complete(match: re.Match[str]) -> str:
        return match[1] + starts[match[2]]

    tag = SRCSET.sub(lambda match: CANDIDATE.sub(complete, match[0]), tag)
    return LOCAL_URL.sub(complete, tag)


@dataclass(frozen=True)
class Item:
    """A post as a feed shows it. Every address is complete."""

    id: str
    url: str
    title: str
    # The page that a link shares, or nothing.
    external_url: str
    # The title, or else the first words.
    name: str
    # What the author wrote as one, or nothing.
    summary: str
    html: str
    published: datetime
    updated: datetime
    tags: list[str]
    # Empty if the blog names nobody.
    author: str
    author_url: str
    avatar: str
    # The cover, if the blog shows covers.
    image: str


@dataclass(frozen=True)
class About:
    """The feed itself. Every address is complete, and those of the icon may be empty."""

    title: str
    # Plain words, or nothing.
    description: str
    language: str
    home: str
    url: str
    icon: str
    small_icon: str


def post_id(post: Post) -> str:
    """The same for good, even if the address or the domain changes. Readers know it as read."""

    return uuid.uuid5(uuid.NAMESPACE_OID, f"chapisho {post.created_at.isoformat()} {post.pk}").urn


def clean(text: str) -> str:
    return FORBIDDEN.sub("", text)


def reference_line(post: Post, language: str) -> str:
    """The page that the post answers, likes or shares, which its text may not mention."""

    if post.kind == Post.Kind.LINK:
        # The title says the rest.
        link = format_html('<a href="{}">{}</a>', post.reference, post.reference_host)
        return format_html("<p>{}</p>", link)

    with translation.override(language):
        texts = {
            Post.Reference.REPLY: pgettext("feed", "In reply to {page}"),
            Post.Reference.LIKE: pgettext("feed", "Liked: {page}"),
            Post.Reference.REPOST: pgettext("feed", "Shared: {page}"),
        }
        text = texts[Post.Reference(post.reference_kind)]
    link = format_html('<a href="{}">{}</a>', post.reference, post.reference_name)
    return format_html("<p>{}</p>", format_html(text, page=link))


def items(request: SiteRequest, posts: list[Post]) -> list[Item]:
    contents = [post.shown_content for post in posts]
    found = images.pictures(request.current_site, *contents)
    # Few feed readers choose between the sizes of an image.
    pictures = {
        pk: replace(picture, src=request.build_absolute_uri(picture.src), srcset="")
        for pk, picture in found.items()
    }

    feed = []
    for post, shown in zip(posts, contents, strict=True):
        url = request.build_absolute_uri(entry_path(post))
        with localized(request.current_site):
            html = content.render(shown, pictures, series=series_of(post))
        starts = {"/": request.build_absolute_uri("/"), "#": f"{url}#"}
        html = TAG.sub(lambda tag, starts=starts: with_full_urls(tag[0], starts), html)
        name = post.title or content.excerpt_of(content.plain_text(html), 80)
        if post.reference:
            html = reference_line(post, request.current_site.language) + html
        # A public post has a date.
        published = cast(datetime, post.published_at)
        author = author_of(post)
        has_photo = author is not None and author.photo
        author_path = list_url("author", 1, author.slug) if author and author.slug else ""
        cover = pictures.get(post.cover["image"]) if post.cover and post.may_have_cover else None
        # Feed readers load a known post again only if it changed.
        texts = [picture.texts_changed_at for picture in content.shown_images(shown, found)]
        updated = max(filter(None, [published, post.updated_at, *texts]))
        feed.append(
            Item(
                id=post_id(post),
                url=url,
                external_url=post.reference if post.kind == Post.Kind.LINK else "",
                title=clean(post.title),
                name=clean(name or content.excerpt_of(content.plain_text(html), 80)),
                summary=clean(post.excerpt),
                html=clean(html),
                published=published,
                updated=updated,
                tags=[clean(tag.name) for tag in post.tags.all()],
                author=clean(author.name) if author else "",
                author_url=request.build_absolute_uri(author_path) if author_path else "",
                avatar=request.build_absolute_uri(author.photo.url) if has_photo else "",
                image=cover.src if cover else "",
            )
        )
    return feed


class FullAtomFeed(Atom1Feed):
    """Django's feed has a place for a summary alone, and none for an icon."""

    def add_root_elements(self, handler):
        super().add_root_elements(handler)
        if self.feed["icon"]:
            handler.addQuickElement("icon", self.feed["icon"])

    def add_item_elements(self, handler, item):
        super().add_item_elements(handler, item)
        handler.addQuickElement("content", item["html"], {"type": "html"})


def atom(about: About, found: list[Item]) -> HttpResponse:
    feed = FullAtomFeed(
        about.title,
        about.home,
        "",
        language=about.language,
        feed_url=about.url,
        feed_guid=about.url,
        author_name=about.title,
        icon=about.small_icon,
    )
    for item in found:
        feed.add_item(
            title=item.name,
            link=item.url,
            # An empty text would become an empty summary.
            # Django marks a summary as HTML.
            description=escape(item.summary) or None,  # ty: ignore[invalid-argument-type]
            unique_id=item.id,
            pubdate=item.published,
            updateddate=item.updated,
            categories=item.tags,
            # Without one, the post belongs to the author of the feed.
            author_name=item.author or None,
            html=item.html,
        )
    return HttpResponse(feed.writeString("utf-8"), content_type=feed.content_type)


def json_feed(about: About, found: list[Item]) -> HttpResponse:
    entries = []
    for item in found:
        entry = {
            "id": item.id,
            "url": item.url,
            "content_html": item.html,
            "date_published": item.published.isoformat(),
            "date_modified": item.updated.isoformat(),
            "tags": item.tags,
        }
        if item.author:
            author = {"name": item.author, "url": item.author_url, "avatar": item.avatar}
            entry["authors"] = [{name: text for name, text in author.items() if text}]
        # A note goes without a title, and most posts without a summary.
        optional = {
            "title": item.title,
            "summary": item.summary,
            "external_url": item.external_url,
            "image": item.image,
        }
        entries.append(entry | {name: text for name, text in optional.items() if text})

    feed = {
        "version": "https://jsonfeed.org/version/1.1",
        "title": about.title,
        "home_page_url": about.home,
        "feed_url": about.url,
        "language": about.language,
        "items": entries,
    }
    if about.description:
        feed["description"] = about.description
    if about.icon:
        feed |= {"icon": about.icon, "favicon": about.small_icon}
    return JsonResponse(feed, content_type="application/feed+json")


@require_safe
def feed(
    request: SiteRequest,
    form: str,
    kind: str | None = None,
    slug: str | None = None,
    author: str | None = None,
) -> HttpResponse:
    site = request.current_site
    posts = Post.objects.filter(site=site).public()
    choice: FeedChoice = None
    home = list_url("home", 1)
    if kind:
        if kind not in Post.Kind:
            raise Http404
        choice = Post.Kind(kind)
        posts = posts.filter(kind=choice)
    elif slug:
        choice, home = get_object_or_404(Tag, site=site, slug=slug), list_url("tag", 1, slug)
        posts = posts.filter(tags=choice)
    elif author:
        choice = find_author(site, author)
        if choice.slug != author:
            return short_redirect(feed_url(form, choice))
        home, posts = list_url("author", 1, author), posts.filter(author=choice)

    newest = posts.order_by("-published_at", "-pk")
    newest = newest.select_related("site", "author", "series").prefetch_related("tags")
    found = items(request, list(newest[:LENGTH]))
    if slug and not found:
        # The name of the tag may belong to a draft alone.
        raise Http404

    with translation.override(site.language):
        title = clean(feed_title(site, choice))
    description = site.description_text
    if isinstance(choice, Tag):
        description = choice.description_text or description
    elif isinstance(choice, User):
        description = choice.bio or description
    urls = [request.build_absolute_uri(path) for path in (home, feed_url(form, choice))]
    icons = ["", ""]
    if site.icon:
        icons = [request.build_absolute_uri(url) for url in (site.icon.url, site.small_icon_url)]
    write = atom if form == "atom" else json_feed
    return write(About(title, clean(description), site.language, *urls, *icons), found)
