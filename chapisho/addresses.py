# SPDX-License-Identifier: AGPL-3.0-or-later
"""The addresses on a blog, and what stands at one of them."""

import re
from typing import Any

from django.db.models import Q
from django.http import Http404, QueryDict
from django.shortcuts import get_object_or_404
from django.urls import reverse

from chapisho import content
from chapisho.cards import Card
from chapisho.middleware import BLOG_URLCONF
from chapisho.models import (
    CODE_LENGTH,
    SECRET_LENGTH,
    Entry,
    Page,
    Post,
    SentMention,
    Site,
    Tag,
    User,
)

# The code of a post, alone or behind its slug.
POST_ADDRESS = re.compile(
    rf"(?:.*-)?([a-z0-9]{{{CODE_LENGTH}}}|[a-z0-9]{{{SECRET_LENGTH}}})", re.IGNORECASE
)

OLD_TAG = re.compile(r"(?:category/(?:[^/]+/)*|tag/)(?!feed$)([\w-]+)(/feed)?", re.ASCII)
# Where Ghost and WordPress have their feed. Readers of an imported blog still ask there.
OLD_FEEDS = {"rss", "feed", "feed/atom", "feed/rss", "feed/rss2"}
# What the query of a WordPress blog calls the number of a post or a page.
OLD_NUMBERS = ("p", "page_id")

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


def list_url(name: str, number: int, *args: str) -> str:
    """The path of page `number` of a list. The first page has no number."""

    if number == 1:
        return reverse(name, args=args, urlconf=BLOG_URLCONF)
    return reverse(f"{name}_page", args=[*args, number], urlconf=BLOG_URLCONF)


def start_page(site: Site) -> Page | None:
    """The page at the start of the blog, if readers can open it."""

    if site.start_page_id is None:
        return None
    pages = Page.objects.filter(site=site).public().select_related("site")
    return pages.filter(pk=site.start_page_id).first()


def find_author(site: Site, slug: str) -> User:
    """The person with this address, or with this former one, who has a page on the blog."""

    if not site.shows_authors:
        raise Http404
    posts = Post.objects.filter(site=site).public()
    people = User.objects.filter(pk__in=posts.values("author")).exclude(name="").exclude(slug=None)
    return get_object_or_404(people.filter(Q(slug=slug) | Q(addresses__slug=slug)).distinct())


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
    return former.first() or find_imported(site, address) or post


def find_imported(site: Site, path: str) -> Entry | None:
    """The public post or page that had this path on the blog it was imported from."""

    for model in (Post, Page):
        found = model.objects.filter(site=site, old_addresses__site=site, old_addresses__path=path)
        found = found.public()
        if entry := found.select_related("site").first():
            return entry
    return None


def find_moved(site: Site, path: str) -> str | None:
    """Where a page of the old blog stands now, whose address is none of this one."""

    path = path.strip("/")
    if content.UNSTORABLE.search(path):
        return None
    if entry := find_imported(site, path):
        return entry_path(entry)
    if path in OLD_FEEDS:
        return feed_url("atom")

    # Categories became tags. One may stand below another.
    if match := OLD_TAG.fullmatch(path):
        slug, is_feed = match.groups()
        tag = Tag.objects.filter(site=site, slug=slug).first()
        if tag and Post.objects.filter(tags=tag).public().exists():
            return feed_url("atom", tag) if is_feed else list_url("tag", 1, slug)
    return None


def find_numbered(site: Site, query: QueryDict) -> Entry | None:
    """The entry that WordPress knows by its number, as in /?p=123."""

    found = str(next((query[name] for name in OLD_NUMBERS if name in query), ""))
    is_number = found.isascii() and found.isdecimal()
    return find_imported(site, f"?p={found}") if is_number else None


def is_withdrawn(site: Site, address: str) -> bool:
    """Whether other sites learned that the entry is gone.

    They delete a mention only if the address says that it is gone for good.
    """

    gone = SentMention.objects.filter(site=site, is_withdrawn=True)
    return gone.filter(source__endswith=f"/{address}/").exists()
