# SPDX-License-Identifier: AGPL-3.0-or-later
"""The import of a blog from Ghost or WordPress into a site.

The worker brings each post in with a task of its own.

An entry arrives with its images or is reported, and its old address leads to the new one.
A second import leaves everything alone that is there, whatever somebody changed about it.
Neither webmentions nor Mastodon announce what readers of the old blog know already.
"""

import time
from collections import Counter
from datetime import UTC, datetime
from http import HTTPStatus
from typing import Any
from urllib.parse import unquote, urlsplit

import structlog
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile, UploadedFile
from django.db import DatabaseError, transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.tasks import TaskResultStatus, task
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.utils.text import slugify
from django.utils.translation import gettext as _
from django_tasks_db.models import DBTaskResult

from chapisho import (
    bookmarks,
    content,
    embeds,
    fragments,
    ghost,
    images,
    old_blogs,
    outbound,
    social_posts,
    versions,
    wordpress,
)
from chapisho.fragments import Node
from chapisho.forms import ImportForm
from chapisho.models import (
    SLUG_LENGTH,
    BlogImport,
    Domain,
    Entry,
    ImportedEntry,
    OldAddress,
    Page,
    Post,
    PostDraft,
    Site,
    Tag,
    User,
    called,
    clean_name,
    number_until_free,
)
from chapisho.old_blogs import Problem
from chapisho.rights import Access, Right, Role, site_view
from chapisho.studio import settings_page

logger = structlog.get_logger(__name__)

State = ImportedEntry.State
# Each module has read_entries() and a Translator.
PROGRAMS = {"ghost": ghost, "wordpress": wordpress}

# For one image, which may come from a small server.
IMAGE_SECONDS = 30
# What an export with other values than those of the program leads to.
UNREADABLE = (ValueError, TypeError, KeyError, AttributeError, RecursionError, ValidationError)


class Loader:
    """The old_blogs.Files of one entry. What it loads belongs to the person who imports."""

    def __init__(self, access: Access) -> None:
        self.access = access
        # Two blocks may show the same image.
        self.numbers: dict[str, int] = {}

    def image(self, address: str, alt: str) -> int:
        if address not in self.numbers:
            self.numbers[address] = self._load(address, alt)
        return self.numbers[address]

    def _load(self, address: str, alt: str) -> int:
        try:
            answer = outbound.request(
                address, accept="image/*", seconds=IMAGE_SECONDS, limit=images.MAX_BYTES
            )
        except outbound.FAILURES:
            return 0
        if answer.status != HTTPStatus.OK:
            return 0

        name = unquote(urlsplit(address).path).rpartition("/")[2] or "image"
        try:
            upload = SimpleUploadedFile(name, answer.body)
            return images.store(self.access, upload, alt=content.one_line(alt)).pk
        except ValidationError:
            # Such as an SVG.
            return 0

    def address(self, image: int) -> str:
        return self.access.images().get(pk=image).file.url

    def preview(self, address: str) -> int:
        data = bookmarks.read_image(address, time.monotonic() + bookmarks.SECONDS)
        return bookmarks.store_image(self.access, "", data)["image"]

    def embed(self, url: str) -> Node | None:
        # Any other page would become a card, which old_blogs.py makes without a visit.
        is_framed = any(each.pattern.fullmatch(url) for each in embeds.FRAME_LINKS)
        if not (is_framed or content.find_video(url) or content.find_post(url)):
            return None
        try:
            found = embeds.fetch(url)
        except outbound.FAILURES:
            return None

        if found.post:
            fields = social_posts.store(self.access, found.post, found.files)
            # Only the open editor needs these.
            fields = {k: v for k, v in fields.items() if k not in {"pictures", "isIncomplete"}}
            return {"type": "social-post", "version": 1, **fields}
        if found.kind != "embed":
            return None
        image = bookmarks.store_image(self.access, found.title, found.data)["image"]
        return {
            **{"type": "embed", "version": 1, "url": found.url, "platform": found.platform},
            **{"image": image, "title": found.title, "size": "regular"},
            **{"height": found.height, "narrowHeight": found.narrow_height},
        }


@task(priority=-10)
def import_entry(pk: int) -> None:
    """Bring one post or page in. Whatever happens, its row tells it."""

    found = ImportedEntry.objects.select_related("blog_import__site", "blog_import__user")
    item = found.filter(pk=pk, state=State.WAITING).first()
    if item is None:
        return

    try:
        bring_in(item)
    except (*UNREADABLE, DatabaseError):
        logger.exception("import_failed", title=item.title)
        finish(item, State.SKIPPED, [(Problem.FAILED.value, "")])


def finish(item: ImportedEntry, state: State, problems: list[tuple[str, str]]) -> None:
    item.state, item.problems = state, problems
    # The text may be one that nobody else should read.
    item.data = {}
    # A new import may have replaced this one.
    ImportedEntry.objects.filter(pk=item.pk).update(
        state=state, problems=problems, data={}, post=item.post, page=item.page
    )


def bring_in(item: ImportedEntry) -> None:
    site, data = item.blog_import.site, item.data
    if known := known_entry(site, data):
        name_entry(item, known)
        return finish(item, State.KNOWN, [])
    if data["refusal"]:
        return finish(item, State.SKIPPED, [data["refusal"]])

    # The slow part, before anything is locked.
    access = Access(site, item.blog_import.user_id, Role.ADMIN)
    program = PROGRAMS[data["program"]]
    translator = program.Translator(item.blog_import.address, Loader(access), data)
    state = translator.translate(data["text"]) if data["text"].strip() else {}
    # Raises ContentError for what the blog could not show.
    content.render(state, {})
    cover = data["cover"]
    number = translator.load(cover["src"], cover["alt"])
    caption = fitting(fragments.words(cover["caption"]), content.COVER_TEXT_LENGTH)
    shown = {"image": number, "caption": caption} if number else {}
    if data["has_code"]:
        translator.problem(Problem.CODE)
    if data["hidden"]:
        translator.problem(Problem(data["hidden"]))

    with transaction.atomic():
        # Two tasks for the same address wait for each other here.
        Site.objects.select_for_update(no_key=True).get(pk=site.pk)
        # A new import may have replaced this one meanwhile.
        ImportedEntry.objects.select_for_update().get(pk=item.pk)
        if known := known_entry(site, data):
            name_entry(item, known)
            return finish(item, State.KNOWN, [])
        entry = store(item, state, shown)
        name_entry(item, entry)
        finish(item, State.DONE, translator.problems)


def known_entry(site: Site, data: dict[str, Any]) -> Entry | None:
    """What an earlier import made of it, even if it lies in the trash."""

    model = Page if data["is_page"] else Post
    return model.everything.filter(
        site=site, old_addresses__site=site, old_addresses__path=data["key"]
    ).first()


def name_entry(item: ImportedEntry, entry: Entry) -> None:
    if isinstance(entry, Post):
        item.post = entry
    else:
        item.page = entry  # ty: ignore[invalid-assignment]


def store(item: ImportedEntry, state: dict[str, Any], cover: dict[str, Any]) -> Entry:
    site, data = item.blog_import.site, item.data
    members = User.objects.filter(memberships__site=site).exclude(email="")
    author = next(
        filter(None, (members.filter(email__iexact=mail).first() for mail in data["mails"])),
        item.blog_import.user,
    )
    entry = (Page if data["is_page"] else Post)(site=site, author=author)
    entry.save()

    draft = entry.draft
    draft.title = fitting(data["title"], draft.TITLE_LENGTH)
    draft.excerpt = fitting(data["excerpt"], draft.EXCERPT_LENGTH)
    draft.content, draft.cover = state, cover
    draft.slug = number_until_free(short_slug(data["slug"]) or entry.free_slug(), entry.is_taken)
    draft.share_title = fitting(data["share_title"], draft.TITLE_LENGTH)
    draft.share_description = fitting(data["share_description"], draft.EXCERPT_LENGTH)
    # The lists hide an entry that nobody has saved.
    draft.revision, draft.edited_by = 1, item.blog_import.user
    if isinstance(draft, PostDraft):
        draft.shares_on_mastodon = False
        draft.set_tags([tag_name(site, tag) for tag in data["tags"]])
    draft.save()

    published = read_date(data["published_at"])
    if data["is_public"] and not data["hidden"] and published:
        publish(entry, published, read_date(data["updated_at"]))
    kind = "post" if isinstance(entry, Post) else "page"
    OldAddress.objects.bulk_create(
        [
            OldAddress(site=site, path=path, **{kind: entry})
            for path in dict.fromkeys([data["key"], *data["paths"]])
        ],
        # Two old blogs in one site may have used the same address. The first one keeps it.
        ignore_conflicts=True,
    )
    return entry


def publish(entry: Entry, published: datetime, updated: datetime | None) -> None:
    entry.publish(published)
    versions.record_seen(entry)
    # publish() names the present moment. With the second date, announcing.py finds nothing new.
    updated = max(published, updated or published)
    type(entry).objects.filter(pk=entry.pk).update(updated_at=updated, announced_at=updated)


def fitting(words: str, length: int) -> str:
    return content.fitting_line(words, length)


def short_slug(slug: str) -> str:
    return slugify(slug)[:SLUG_LENGTH].strip("-")


def read_date(value: str | None) -> datetime | None:
    """A date of the export, which names UTC or nothing."""

    found = parse_datetime(value) if value else None
    return found.replace(tzinfo=UTC) if found and timezone.is_naive(found) else found


def tag_name(site: Site, tag: dict[str, str]) -> str:
    """The name of the tag on this site. A new one gets its old address, so links to it work."""

    # A comma separates tags in the studio.
    name = clean_name(tag["name"].replace(",", " "))[: Tag.NAME_LENGTH].strip()
    tags = Tag.objects.filter(site=site)
    if name and not called(tags, name).exists():
        slug = short_slug(tag["slug"]) or "tag"
        free = number_until_free(slug, lambda each: tags.filter(slug=each).exists())
        Tag.objects.create(site=site, name=name, slug=free)
    return name


def read_export(upload: UploadedFile) -> list[dict[str, Any]]:
    """The entries in the file, oldest first. Raises ValidationError for any other file."""

    try:
        files = old_blogs.unpack(upload)
        is_xml = files[0].lstrip(b"\xef\xbb\xbf \t\r\n").startswith(b"<")
        name = "wordpress" if is_xml else "ghost"
        entries = [
            old_blogs.storable(entry) | {"program": name}
            for entry in PROGRAMS[name].read_entries(files)
        ]
    except (ValueError, KeyError, IndexError, TypeError, AttributeError, RecursionError) as error:
        raise ValidationError(_("This is no export of Ghost or WordPress.")) from error
    if len(entries) > old_blogs.MAX_ENTRIES:
        raise ValidationError(_("The export has too many posts."))
    return entries


@site_view(Right.CHANGE_SITE)
def import_settings(request: HttpRequest, access: Access) -> HttpResponse:
    """The form, and how the last import goes or went."""

    form = ImportForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        try:
            start(access, form.cleaned_data["address"], read_export(form.cleaned_data["export"]))
        except ValidationError as error:
            form.add_error(None, error)
        else:
            return redirect("import_settings", site=access.site.slug)

    context = {"form": form, **report(access.site)}
    return settings_page(request, access, "import_settings", context)


def start(access: Access, address: str, entries: list[dict[str, Any]]) -> None:
    """Hand the entries to the worker. Raises ValidationError without the old blog."""

    host = urlsplit(address).hostname or ""
    if Domain.objects.filter(host=host, site=access.site).exists():
        # Its images would be looked for here.
        raise ValidationError(
            _("This domain leads to the new blog already. Import first, then move the domain.")
        )
    outbound.release_connection()
    try:
        answer = outbound.request(address, is_cut=True)
    except outbound.FAILURES as error:
        raise ValidationError(_("The old blog does not answer at this address.")) from error
    if answer.status != HTTPStatus.OK:
        raise ValidationError(_("The old blog does not answer at this address."))

    with transaction.atomic():
        BlogImport.objects.filter(site=access.site).delete()
        found = BlogImport.objects.create(site=access.site, user_id=access.user_id, address=address)
        items = ImportedEntry.objects.bulk_create(
            ImportedEntry(blog_import=found, title=each["title"], data=each) for each in entries
        )
        # Not after the transaction, since stop_waiting() looks for the tasks of these.
        for item in items:
            import_entry.enqueue(item.pk)


def stop_waiting(found: BlogImport) -> None:
    """Give up what no task will bring in, such as after a crash of the worker."""

    unfinished = [TaskResultStatus.READY, TaskResultStatus.RUNNING]
    path = import_entry.module_path
    if not DBTaskResult.objects.filter(task_path=path, status__in=unfinished).exists():
        ImportedEntry.objects.filter(blog_import=found, state=State.WAITING).update(
            state=State.SKIPPED, problems=[(Problem.FAILED.value, "")], data={}
        )


def report(site: Site) -> dict[str, Any]:
    found = BlogImport.objects.filter(site=site).first()
    if found is None:
        return {"blog_import": None}

    stop_waiting(found)
    items = ImportedEntry.objects.filter(blog_import=found).defer("data").order_by("pk")
    items = items.select_related("post", "page")
    numbers = Counter(item.state for item in items)
    return {
        "blog_import": found,
        "total": len(items),
        "waiting": numbers[State.WAITING],
        "finished": len(items) - numbers[State.WAITING],
        "imported": numbers[State.DONE],
        "known": numbers[State.KNOWN],
        "skipped": numbers[State.SKIPPED],
        "remarks": [
            {
                "title": item.title or _("Untitled"),
                "url": edit_url(site, item),
                "problems": [(Problem(kind).label, words) for kind, words in item.problems],
            }
            for item in items
            if item.problems
        ],
    }


def edit_url(site: Site, item: ImportedEntry) -> str:
    """Where somebody can put it right, unless it is missing or in the trash."""

    entry = item.post or item.page
    if entry is None or entry.trashed_at:
        return ""
    return reverse("edit_post" if item.post else "edit_page", args=[site.slug, entry.pk])
