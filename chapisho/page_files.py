# SPDX-License-Identifier: AGPL-3.0-or-later
"""Writes the finished pages of the blogs as files, which Caddy serves without Django.

Only the worker writes them, after each change and once a minute. It compares what the database
asks for with what is there, and builds the difference. So a post that is due, a deleted one and
a change during an outage of the worker need no rule of their own.

What is withdrawn does not wait for the worker: withdraw() deletes its files at once.

A version of a blog is a folder below VERSIONS. Pages without a change are hard links to the
former version. The symlink with the name of the host then leads to the new folder at once.
"""

import fcntl
import json
import os
import re
import shutil
import time
from collections import defaultdict
from collections.abc import Generator, Iterable
from contextlib import contextmanager, suppress
from contextvars import copy_context
from functools import cache as remembered
from functools import partial
from hashlib import sha256
from http import HTTPStatus
from math import ceil
from pathlib import Path
from typing import cast
from uuid import uuid4

import brotli
import structlog
from django.conf import settings
from django.core.cache import cache
from django.core.handlers.base import BaseHandler
from django.db import transaction
from django.db.models import Count
from django.http import HttpResponseBase
from django.tasks import task
from django.test import RequestFactory
from django.urls import resolve, reverse
from django.utils.csp import CSP
from django.utils.html import format_html

from chapisho import addresses, blog
from chapisho.middleware import BLOG_URLCONF
from chapisho.models import Domain, Page, Post, Series, Site, Tag, User
from chapisho.page_cache import OF_ENTRY, release

logger = structlog.get_logger(__name__)

# Caddy sends this copy to a browser that reads Brotli. Each page is compressed once, so it gets the
# highest level, which takes too long for a server that compresses during each request.
COMPRESSED = ".br"

# No host starts with a dot.
VERSIONS = ".versions"
STATIC = ".static"
STATIC_DAYS = 30
MANIFEST = ".manifest.json"
# Leads the AI bots to Django, which refuses them. See docker/compose-complete.yaml.
REFUSES_BOTS = ".refuses-bots"

# The address in the head of a page, without its host.
CARD = re.compile(
    rb'<meta property="og:image" content="https?://[^/"]+(/card/(?:[\w-]+/)*[\w-]+\.jpg)"'
)
DRAWING_SECONDS = 1

ATTRIBUTES = r"""(?:\s+[\w:-]+(?:\s*=\s*(?:"[^"]*"|'[^']*'|[^\s"'=<>`]+))?)*\s*"""
# Only what nothing can hide in. A comment ends the match, since browsers read some otherwise.
START = re.compile(
    rf"\s*(?:<!doctype\s+html\s*>)?(?:\s*<html{ATTRIBUTES}>)?(?:\s*<head{ATTRIBUTES}>)?",
    re.IGNORECASE,
)


# Behind what somebody just did, and in turn with the tasks for Mastodon.
IN_BACKGROUND = -10


@task
def update_pages_of(site_pk: int, *, is_repeated: bool = False) -> None:
    """Several changes in a row need one build. The tasks after it find nothing to do."""

    try:
        update(site_pk)
    except Exception:
        if not is_repeated:
            raise
        # A blog that fails each minute would fill the list of failed tasks.
        logger.exception("page_files_failed", site=site_pk)


def renew(sites: Iterable[int], **_kwargs: object) -> None:
    """Receives `pages_outdated`."""

    if settings.PAGES_ROOT is None:
        return
    for pk in sites:
        # The change itself is complete, so an error of the disk goes to the log.
        transaction.on_commit(partial(withdraw, pk), robust=True)
        transaction.on_commit(partial(enqueue, pk))


def enqueue(site_pk: int, *, in_background: bool = False) -> None:
    if in_background:
        update_pages_of.using(priority=IN_BACKGROUND).enqueue(site_pk, is_repeated=True)
    else:
        update_pages_of.enqueue(site_pk)


def forget(instance: Site, **_kwargs: object) -> None:
    """Receives the signal about a deleted site."""

    renew([instance.pk])


def update_all() -> None:
    """Find the blogs whose files are outdated. Other tasks take their turn between two of them."""

    # A deleted blog has a folder if its task got lost.
    folders = {int(folder.name) for folder in (settings.PAGES_ROOT / VERSIONS).glob("*")}
    for site_pk in sorted(folders.union(Site.objects.values_list("pk", flat=True))):
        try:
            if is_outdated(site_pk):
                enqueue(site_pk, in_background=True)
        except Exception:
            # The next run tries it again.
            logger.exception("page_files_failed", site=site_pk)


def find_site(site_pk: int) -> tuple[Site | None, Domain | None]:
    """The blog and the domain that has files. A blog with a password has none."""

    site = Site.objects.filter(pk=site_pk).first()
    return site, site.primary_domain if site and not site.password else None


def is_outdated(site_pk: int) -> bool:
    folder = settings.PAGES_ROOT / VERSIONS / str(site_pk)
    site, domain = find_site(site_pk)
    if site is None:
        return folder.exists()
    if domain is None:
        return any(folder.glob("*/"))

    link = settings.PAGES_ROOT / domain.host
    version = link.resolve()
    manifest = read_manifest(version if link.is_symlink() else None)
    if manifest["wanted"] != wanted_pages(site, domain.host):
        return True
    return not all((version / file_name(card)).exists() for card in manifest["cards"].values())


def update(site_pk: int) -> None:
    """Build a new version of the blog if the present one is not what readers should see."""

    folder = settings.PAGES_ROOT / VERSIONS / str(site_pk)
    folder.mkdir(parents=True, exist_ok=True)
    with locked(folder) as is_free:
        if not is_free:
            # The other worker looks for changes after its build, so none gets lost.
            return

        site, domain = find_site(site_pk)
        if site is None or domain is None:
            withdraw(site_pk)
            clear(folder)
            if site is None:
                shutil.rmtree(folder)
            return

        link = settings.PAGES_ROOT / domain.host
        former = link.resolve() if link.is_symlink() else None
        known = read_manifest(former)
        wanted = wanted_pages(site, domain.host)
        if former is None or known["wanted"] != wanted:
            new = folder / uuid4().hex
            try:
                build(site, new, wanted, former, known)
            except BaseException:
                shutil.rmtree(new, ignore_errors=True)
                raise
            switch(link, new)
            clear(folder, keep=new)
            former = new

        is_complete = draw_cards(site, former)
    # Something may have been withdrawn during the build.
    withdraw(site_pk)
    # Not a look at the manifest. It lacks the pages that failed, and would never fit.
    site, domain = find_site(site_pk)
    if site is None or domain is None or wanted_pages(site, domain.host) != wanted:
        enqueue(site_pk)
    elif not is_complete:
        enqueue(site_pk, in_background=True)


def withdraw(site_pk: int) -> None:
    """Delete the files that nobody may see any more. Django answers these addresses then."""

    site, domain = find_site(site_pk)
    folder = settings.PAGES_ROOT / VERSIONS / str(site_pk)
    for link in settings.PAGES_ROOT.glob("[!.]*"):
        if link.is_symlink() and link.resolve().parent == folder.resolve():
            if domain is None or link.name != domain.host:
                link.unlink()

    if site is None or domain is None:
        return
    version = (settings.PAGES_ROOT / domain.host).resolve()
    if version.is_dir():
        mark(site, version)
    manifest = read_manifest(version)
    files = manifest["wanted"]
    wanted = wanted_pages(site, domain.host)
    if files.keys() <= wanted.keys():
        return

    # The lists, the feeds and the other parts of its series may name it too.
    for path, state in files.items():
        if wanted.get(path) != state or resolve(path, BLOG_URLCONF).url_name not in OF_ENTRY:
            delete(version / file_name(path))
        if path not in wanted and (card := manifest["cards"].get(path)):
            # It shows the title.
            (version / file_name(card)).unlink(missing_ok=True)
    delete(version / "index.md")


@contextmanager
def locked(folder: Path) -> Generator[bool]:
    """One build at a time, or False if there is one. The system drops the lock of a dead worker."""

    with (folder / ".lock").open("w") as file:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
        else:
            yield True


def clear(folder: Path, keep: Path | None = None) -> None:
    for version in folder.iterdir():
        if version.is_dir() and version != keep:
            shutil.rmtree(version)


def read_manifest(version: Path | None) -> dict:
    empty = {"wanted": {}, "cards": {}}
    try:
        return empty | json.loads((version / MANIFEST).read_text()) if version else empty
    except FileNotFoundError:
        return empty


def wanted_pages(site: Site, host: str) -> dict[str, str]:
    """The address of each page with a key, which changes with everything that the page shows."""

    pages = list(Page.objects.filter(site=site).public().order_by("pk"))
    posts = Post.objects.filter(site=site).reachable().filter(password="").order_by("pk")
    names = ("pk", "slug", "code", "secret", "is_unlisted", "page_version", "series", "site")
    posts = list(posts.only(*names))
    start = addresses.start_page(site)

    # A page that is due may appear in each menu.
    everywhere = (release(), site.pages_version, host, [page.pk for page in pages])
    in_lists = [post.pk for post in posts if not post.is_unlisted]
    listed = key(everywhere, site.lists_version, in_lists)
    # A part that is due appears in the box of all others.
    parts = defaultdict(list)
    for post in posts:
        if post.series_id and not post.is_unlisted:
            parts[post.series_id].append(post.pk)
    has_markdown = site.ai_bots == Site.AIBots.SUPPORT

    # The worker comes each minute, and only a change of the lists needs a new look at the texts.
    count = cache.get_or_set(f"photos:{listed}", lambda: len(blog.photos_of(site)), 24 * 60 * 60)
    photos = cast(int, count)
    lists = list_paths(site, len(in_lists), photos, has_start_page=start is not None)
    found = dict.fromkeys(lists, listed)
    for entry in (*pages, *posts):
        in_box = parts.get(entry.series_id) if isinstance(entry, Post) else None
        own = key(everywhere, entry.page_version, in_box)
        if start is None or entry != start:
            found[address("entry", entry.address)] = own
        if has_markdown and not (isinstance(entry, Post) and entry.is_unlisted):
            found[address("entry_markdown", entry.address)] = own
    if start:
        # The first public post of somebody adds their account.
        accounts = blog.verified_accounts(site)
        found[address("home")] = key(everywhere, start.page_version, accounts)
    if has_markdown:
        found[address("llms")] = listed
    return found


def key(*parts: object) -> str:
    return sha256(repr(parts).encode()).hexdigest()[:20]


def address(name: str, *args: object) -> str:
    return reverse(name, args=args, urlconf=BLOG_URLCONF)


def list_paths(site: Site, number: int, photos: int, *, has_start_page: bool) -> list[str]:
    """The lists and feeds of a blog with this number of posts and photos in them."""

    def pages(name: str, items: int, size: int, *args: str) -> list[str]:
        numbers = range(1, max(ceil(items / size), 1) + 1)
        return [addresses.list_url(name, each, *args) for each in numbers]

    per_page = blog.posts_per_page(site)
    posts = Post.objects.filter(site=site).public()
    tags = Tag.objects.filter(posts__in=posts).annotate(number=Count("posts"))
    paths = [
        *(address(name) for name in ("home", "atom", "json", "sitemap", "robots")),
        *(address(f"kind_{form}", kind) for form in ("atom", "json") for kind in Post.Kind.values),
        *pages("blog" if has_start_page else "home", number, per_page),
        *pages("archive", number, blog.PER_ARCHIVE_PAGE),
        *pages("photos", photos, blog.PER_PHOTOS_PAGE),
    ]
    for slug, tagged in tags.values_list("slug", "number"):
        paths += pages("tag", tagged, per_page, slug)
        paths += [address("tag_atom", slug), address("tag_json", slug)]
    if site.shows_authors:
        people = User.objects.filter(posts__in=posts).exclude(slug=None).exclude(name="")
        for slug, written in people.values_list("slug").annotate(number=Count("posts")):
            paths += pages("author", written, per_page, slug)
            paths += [address("author_atom", slug), address("author_json", slug)]
    series = Series.objects.filter(parts__in=posts).distinct()
    paths += [address("series", slug) for slug in series.values_list("slug", flat=True)]
    return paths


def build(site: Site, new: Path, wanted: dict[str, str], former: Path | None, known: dict) -> None:
    """Write a version. `known` is the manifest of the former one."""

    new.mkdir()
    done = {}
    # The address of the image that other sites show with a link to the page.
    cards = {}
    for path, page_key in wanted.items():
        file = new / file_name(path)
        file.parent.mkdir(parents=True, exist_ok=True)
        if former and known["wanted"].get(path) == page_key:
            # It is missing if nobody but Django may answer.
            with suppress(FileNotFoundError):
                link(former / file_name(path), file)
            if card := known["cards"].get(path):
                cards[path] = card
        else:
            response = fetch(site, path)
            if response.status_code >= HTTPStatus.INTERNAL_SERVER_ERROR:
                # Django answers this one, until a later run succeeds.
                logger.error("page_file_failed", site=site.slug, path=path)
                continue
            if is_for_everybody(response):
                write(file, content := body(response))
                if match := CARD.search(content):
                    cards[path] = match[1].decode()
        done[path] = page_key

    start = addresses.start_page(site)
    if start:
        # Caddy answers the address of the start with it too. Most blogs have no Markdown.
        with suppress(FileNotFoundError):
            link(new / file_name(address("entry_markdown", start.address)), new / "index.md")

    if former:
        for name in map(file_name, set(cards.values())):
            # Its address changes with everything that it shows. draw_cards() adds a missing one.
            (new / name).parent.mkdir(parents=True, exist_ok=True)
            with suppress(FileNotFoundError):
                os.link(former / name, new / name)

    mark(site, new)
    (new / MANIFEST).write_text(json.dumps({"wanted": done, "cards": cards}))


def copy_of(file: Path) -> Path:
    return file.with_name(file.name + COMPRESSED)


def write(file: Path, content: bytes) -> None:
    file.write_bytes(content)
    copy_of(file).write_bytes(brotli.compress(content))


def link(file: Path, new: Path) -> None:
    os.link(file, new)
    os.link(copy_of(file), copy_of(new))


def delete(file: Path) -> None:
    for each in (file, copy_of(file)):
        each.unlink(missing_ok=True)


def draw_cards(site: Site, version: Path) -> bool:
    """Add the images that are missing. Until then, Django answers their addresses.

    Drawing one takes longer than a page, so the pages do not wait. Returns whether all are done.
    """

    end = time.monotonic() + DRAWING_SECONDS
    for card in dict.fromkeys(read_manifest(version)["cards"].values()):
        file = version / file_name(card)
        if file.exists():
            continue

        response = fetch(site, card)
        if response.status_code != HTTPStatus.OK:
            # A redirect leads to a newer image, which the next build adds.
            if response.status_code >= HTTPStatus.INTERNAL_SERVER_ERROR:
                logger.error("card_file_failed", site=site.slug, path=card)
            continue

        file.parent.mkdir(parents=True, exist_ok=True)
        # The version is live already, so nobody may get half of an image.
        part = file.with_name(f".{file.name}.part")
        part.write_bytes(response.content)  # ty: ignore[missing-attribute]
        part.replace(file)
        # Each run adds one at least, so failing images cannot keep the tasks going for ever.
        if time.monotonic() >= end:
            return False
    return True


def mark(site: Site, version: Path) -> None:
    if site.ai_bots == Site.AIBots.BLOCK:
        (version / REFUSES_BOTS).touch()


def file_name(path: str) -> str:
    """`/fog/` and `/fog.md` share a folder, so Caddy can answer one address with either."""

    if path.endswith("/"):
        return f"{path[1:]}index.html"
    return f"{path[1:-3]}/index.md" if path.endswith(".md") else path[1:]


@remembered
def handler() -> BaseHandler:
    found = BaseHandler()
    found.load_middleware()
    return found


def fetch(site: Site, path: str) -> HttpResponseBase:
    """The answer that a reader gets, through all middleware."""

    domain = site.primary_domain
    request = RequestFactory().get(
        path, secure=settings.SECURE_SSL_REDIRECT, headers={"host": domain.host if domain else ""}
    )
    # page_cache.py may still hold the lists from before a post was due.
    request.is_for_file = True  # ty: ignore[missing-attribute]
    # A request sets the addresses, the language and the context of the log. In a context of its
    # own, it leaves those of the task alone.
    return copy_context().run(handler().get_response, request)


def is_for_everybody(response: HttpResponseBase) -> bool:
    """page_cache.py gives this header to the same pages that it keeps."""

    is_kept = response.headers.get("Cache-Control") == "no-cache" and not response.cookies
    return response.status_code == HTTPStatus.OK and is_kept


def body(response: HttpResponseBase) -> bytes:
    content = response.content  # ty: ignore[missing-attribute]
    if not response.headers["Content-Type"].startswith("text/html"):
        return content

    html = content.decode()
    if robots := response.headers.get("X-Robots-Tag"):
        html = with_meta(html, format_html('<meta name="robots" content="{}">', robots))
    if policy := response.headers.get(CSP.HEADER_ENFORCE):
        html = with_policy(html, policy)
    return html.encode()


def with_policy(html: str, policy: str) -> str:
    """The page with its Content Security Policy inside, since a file has no headers."""

    # Browsers ignore this one in an element, so Caddy sends it.
    parts = [part for part in policy.split("; ") if not part.startswith("frame-ancestors")]
    meta = format_html('<meta http-equiv="Content-Security-Policy" content="{}">', "; ".join(parts))
    return with_meta(html, meta)


def with_meta(html: str, meta: str) -> str:
    match = START.match(html)
    end = match.end() if match and match.group().strip() else 0
    return html[:end] + meta + html[end:]


def switch(link: Path, version: Path) -> None:
    """Lead the host to the new version. A rename replaces the link in one step."""

    following = link.with_name(f".{link.name}")
    following.unlink(missing_ok=True)
    # Relative, since Caddy may see the folder at another place.
    following.symlink_to(version.relative_to(link.parent))
    following.replace(link)


def copy_static() -> None:
    """Give Caddy the static files too, so the blogs keep their design while the app is stopped."""

    target = settings.PAGES_ROOT / STATIC
    for source in Path(settings.STATIC_ROOT).rglob("*"):
        if source.is_file():
            file = target / source.relative_to(settings.STATIC_ROOT)
            file.parent.mkdir(parents=True, exist_ok=True)
            # Browsers keep a static file for years, so nobody may get half of one.
            part = file.with_name(f".{file.name}.part")
            shutil.copyfile(source, part)
            part.replace(file)


def prune_static() -> None:
    """Delete the files of former releases. Each start of the app dates those of its own anew."""

    target = settings.PAGES_ROOT / STATIC
    limit = time.time() - STATIC_DAYS * 24 * 3600
    for file in target.rglob("*"):
        is_present = (Path(settings.STATIC_ROOT) / file.relative_to(target)).exists()
        if file.is_file() and not is_present and file.stat().st_mtime < limit:
            file.unlink()
