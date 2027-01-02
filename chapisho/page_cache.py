# SPDX-License-Identifier: AGPL-3.0-or-later
"""Keeps the finished pages of the blogs for a short time.

What readers see drops as little as it can:
- A mention drops the page of its post.
- A post drops its own page, and all lists and feeds of the site through `Site.lists_version`.
- An image drops the posts that show it, and the whole site if a page or the site itself does.
- Everything else drops the whole site through `Site.pages_version`, such as a page, whose title
  may stand in each menu.
- What readers never saw drops nothing, such as a draft or a new image.

Both versions change in the transaction of the change. The short time covers what changes without
a request, such as a planned post.

Django's own middleware does not fit. It stores a page for each language of a browser, and lets
the browser show it again without asking.
"""

from collections.abc import Collection, Generator, Iterable
from contextlib import contextmanager
from functools import cache as cache_result
from functools import partial
from hashlib import sha256
from importlib.metadata import distributions
from pathlib import Path
from typing import Any, cast
from uuid import uuid4

from django.conf import settings
from django.contrib.staticfiles.storage import staticfiles_storage
from django.core.cache import cache
from django.db import transaction
from django.db.models import Model, QuerySet
from django.http import HttpRequest, HttpResponse, HttpResponseBase
from django.middleware.http import ConditionalGetMiddleware
from django.utils.cache import has_vary_header, patch_cache_control, set_response_etag

from chapisho import addresses, bots
from chapisho.markdown_pages import wants_markdown
from chapisho.middleware import SiteRequest
from chapisho.models import (
    SEARCH_FIELDS,
    Entry,
    Image,
    MastodonAccount,
    Mention,
    Post,
    ProfileLink,
    Series,
    Site,
    SiteQuerySet,
    Tag,
    User,
)

# The pages of a single post or page. All others show several.
OF_ENTRY = {"entry", "entry_markdown"}
# Fields of which readers see nothing. A save that names others drops the pages.
UNSEEN: dict[type[Model], set[str]] = {
    Entry: {
        *("announced_at", *SEARCH_FIELDS),
    },
    # An address with the secret works only once `is_unlisted` changes too.
    Post: {"shares_on_mastodon", "mastodon_text", "secret"},
    Image: {
        *("unused_since", "trashed_at", "is_fetched"),
        *("name", "created_at", "folder", "fingerprint"),
    },
    MastodonAccount: {"shares_by_default", "notified_id", "is_refused"},
    User: {"last_login", "is_staff"},
}
# Readers see a new one only after a post, a page or a setting names it.
UNSEEN_WHEN_NEW = (Image, Series, Tag)


class PageCacheMiddleware(ConditionalGetMiddleware):
    """Stands right after HostMiddleware, so a kept page has the headers of all others."""

    def process_request(self, request: HttpRequest) -> HttpResponse | None:
        site = getattr(request, "current_site", None)
        if site is None or request.method != "GET" or not settings.PAGE_CACHE_SECONDS:
            return None
        if getattr(request, "is_for_file", False):
            return None
        # The one query that leads to another page.
        if request.path == "/" and addresses.find_numbered(site, request.GET):
            return None
        # AIBotMiddleware and SitePasswordMiddleware answer these.
        if site.password or bots.is_refused(request, site):
            return None

        is_markdown = site.ai_bots == Site.AIBots.SUPPORT and wants_markdown(request)
        key = page_key(site, request, is_markdown=is_markdown)
        names = change_keys(site.pk, path_names(request.path))
        found = cache.get_many([key, *names])
        changes = [found.get(name) for name in names]
        # Read before the page is built, so a change meanwhile drops it.
        request.page_state = key, changes  # ty: ignore[missing-attribute]
        if key not in found:
            return None

        response, lists_version, known_changes = found[key]
        is_current = lists_version in (None, site.lists_version) and known_changes == changes
        return response if is_current else None

    def process_response(
        self, request: HttpRequest, response: HttpResponseBase
    ) -> HttpResponseBase:
        if getattr(request, "current_site", None) is None:
            return response

        # What must not be kept, such as a preview, names its own rule. So does a kept page.
        if response.status_code == 200 and not response.has_header("Cache-Control"):
            # A browser asks each time, and gets a 304 while nothing has changed.
            patch_cache_control(response, no_cache=True)
            state = getattr(request, "page_state", None)
            is_personal = response.cookies or has_vary_header(response, "Cookie")
            if state and isinstance(response, HttpResponse) and not is_personal:
                set_response_etag(response)
                key, changes = state
                match = request.resolver_match
                is_of_entry = match is not None and match.url_name in OF_ENTRY
                site = cast(SiteRequest, request).current_site
                lists_version = None if is_of_entry else site.lists_version
                cache.set(key, (response, lists_version, changes), settings.PAGE_CACHE_SECONDS)
        return super().process_response(request, response)


def page_key(site: Site, request: HttpRequest, *, is_markdown: bool) -> str:
    """Names one page. The host is part of it, since the page contains it as the client sent it."""

    address = (request.scheme, request.get_host(), request.path)
    parts = (release(), site.pk, str(site.pages_version), *address, is_markdown)
    return f"page.{sha256(repr(parts).encode()).hexdigest()}"


def path_names(path: str) -> list[str]:
    """What an entry at this path may be called, see entry_names()."""

    address = path.strip("/").removesuffix(".md").lower()
    match = addresses.POST_ADDRESS.fullmatch(address)
    return [address, match[1]] if match else [address]


def entry_names(entry: Entry) -> list[str]:
    """A post keeps its code under each address, also under a former one."""

    if isinstance(entry, Post):
        return [name for name in (entry.code, entry.secret) if name]
    # The Markdown of the start page stays at its own address.
    return [addresses.entry_path(entry).strip("/"), entry.slug]


def change_keys(site_id: int, names: Iterable[str]) -> list[str]:
    digests = (sha256(name.encode()).hexdigest() for name in names)
    return [f"page.change.{site_id}.{digest}" for digest in digests]


def release() -> str:
    """Changes with a deployment, also one with other static files alone."""

    return f"{fingerprint()}.{getattr(staticfiles_storage, 'manifest_hash', '')}"


@cache_result
def fingerprint(folder: Path = Path(__file__).parent) -> str:
    """Names the code, the templates and the installed packages.

    `__version__` does not suffice. An image that somebody builds from the source has none.
    """

    packages = sorted(f"{each.metadata['Name']} {each.version}" for each in distributions())
    found = sha256(repr(packages).encode())
    for file in sorted(folder.rglob("*")):
        if file.is_file() and "__pycache__" not in file.parts:
            found.update(str(file.relative_to(folder)).encode())
            found.update(sha256(file.read_bytes()).digest())
    return found.hexdigest()[:20]


def drop(entries: Iterable[Entry]) -> None:
    """Drop the pages of these entries alone."""

    keys = [key for entry in entries for key in change_keys(entry.site_id, entry_names(entry))]
    # Longer than any page that was built before.
    cache.set_many({key: uuid4().hex for key in keys}, 2 * settings.PAGE_CACHE_SECONDS)


@contextmanager
def dropping_pages(mentions: QuerySet[Mention]) -> Generator[None]:
    """Changes the mentions in one transaction, and drops the pages that show them afterwards."""

    found = mentions.select_related("post__site", "page__site")
    with (
        transaction.atomic(),
        dropping_entries({entry for each in found if (entry := each.post or each.page)}),
    ):
        yield


@contextmanager
def dropping_entries(entries: Collection[Entry], *, at_once: bool = True) -> Generator[None]:
    """As dropping_pages(), for entries whose mention may be new.

    Without `at_once`, the files wait for update_pages(). Many reactions then lead to one build.
    """

    with transaction.atomic():
        transaction.on_commit(partial(drop, entries))
        renew_versions(entries)
        if at_once:
            Site.objects.filter(pk__in={entry.site_id for entry in entries}).report()
        yield


def renew_versions(entries: Iterable[Entry]) -> None:
    """Name a new state of these pages, which page_files.py compares."""

    for entry in entries:
        type(entry).objects.filter(pk=entry.pk).update(page_version=uuid4())


def renew_entries(entries: Iterable[Entry]) -> None:
    """Drop what shows these posts and pages, after a change that sent no signal."""

    # Nobody ever published the others.
    found = [entry for entry in entries if entry.updated_at]
    posts = [entry for entry in found if isinstance(entry, Post)]
    pages = [entry for entry in found if not isinstance(entry, Post)]
    # Each part of a series names the others.
    numbers = {post.series_id for post in posts} - {None}
    if numbers:
        others = Post.objects.filter(series__in=numbers).exclude(pk__in=[post.pk for post in posts])
        posts += others.only("pk", "site", "code", "secret")
    if posts:
        renew_versions(posts)
        Site.objects.filter(pk__in={post.site_id for post in posts}).renew_lists()
        transaction.on_commit(partial(drop, posts))
    if pages:
        Site.objects.filter(pk__in={page.site_id for page in pages}).renew_pages()


@transaction.atomic
def renew_image(image: Image) -> None:
    """Drop what shows this image."""

    # Here, since media.py imports modules that import this one.
    from chapisho import media

    # A publication meanwhile would show the old state. It waits here, or the search finds it.
    site = Site.objects.select_for_update(no_key=True).get(pk=image.site_id)
    if image.pk in media.shown_by_site(site):
        Site.objects.filter(pk=site.pk).renew_pages()
    else:
        renew_entries(media.uses(image))


def sites_showing(instance: Any) -> SiteQuerySet:
    if isinstance(instance, Site):
        return Site.objects.filter(pk=instance.pk)
    if isinstance(instance, User | ProfileLink):
        person = instance.pk if isinstance(instance, User) else instance.user_id
        posts = Post.objects.filter(author=person)
        return Site.objects.filter(pk__in=posts.values("site"))
    return Site.objects.filter(pk=instance.site_id)


def renew(
    sender: type[Model],
    instance: Any,
    update_fields: frozenset[str] | None = None,
    *,
    created: bool = False,
    **_kwargs: Any,
) -> None:
    """Receives the signals about everything that a blog shows."""

    if created and issubclass(sender, UNSEEN_WHEN_NEW):
        return
    # A post has the fields of every entry and its own.
    unseen = set().union(*(names for model, names in UNSEEN.items() if issubclass(sender, model)))
    if update_fields is not None and not update_fields - unseen:
        return
    if isinstance(instance, Entry):
        renew_entries([instance])
    elif isinstance(instance, Image):
        renew_image(instance)
    else:
        sites_showing(instance).renew_pages()
