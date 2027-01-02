# SPDX-License-Identifier: AGPL-3.0-or-later
"""The studio's lists of posts and pages, and the editor.

The views serve both kinds. `model` comes from the URLconf, which names the routes after it.
"""

import json
import re
import secrets
from base64 import b64encode
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from functools import wraps
from hashlib import sha256
from http import HTTPStatus
from typing import Any, NamedTuple
from zoneinfo import ZoneInfo

from django.core import signing
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.db.models.functions import TruncMonth
from django.http import (
    Http404,
    HttpRequest,
    HttpResponse,
    HttpResponseBadRequest,
    JsonResponse,
)
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.csp import CSP
from django.utils.safestring import mark_safe
from django.utils.translation import gettext as _
from django.utils.translation import gettext_noop
from django.views.decorators.cache import never_cache
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.csp import csp_override, csp_report_only_override
from django.views.decorators.http import require_POST
from lucide.templatetags.lucide import lucide

from chapisho import (
    cards,
    content,
    custom_html,
    diagrams,
    embeds,
    markdown_text,
    highlighting,
    images,
    locks,
    outbound,
    sharing,
    versions,
)
from chapisho.addresses import entry_path
from chapisho.blog import link_title, theme_stylesheets
from chapisho.comparison import lead_to_blog
from chapisho.descriptions import TOOLBAR_ICONS, TOOLBAR_TEXTS
from chapisho.details import (
    details_form,
    lock_site,
    state_badges,
    state_of,
    store_changed,
    usable_images,
)
from chapisho.forms import DetailsForm, LinkPostForm
from chapisho.lists import chosen, filtered, search_words
from chapisho.models import (
    WINDOW_LENGTH,
    Domain,
    Entry,
    EntryQuerySet,
    Image,
    Page,
    Post,
    PostDraft,
    Site,
    Tag,
)
from chapisho.policy import allow_frames
from chapisho.references import title_at
from chapisho.rights import Access, Right, site_view
from chapisho.search import Search
from chapisho.studio import blog_url, site_page
from chapisho.theme_data import entry_data, series_box

PER_PAGE = 50

# The page of the editor holds them all.
MAX_TAGS = 1000

# Every text of assets/js/editor. The page hands their translations to the editor.
EDITOR_TEXTS = [
    *TOOLBAR_TEXTS,
    gettext_noop("Add images"),
    gettext_noop("Alt text missing"),
    gettext_noop("An image is still uploading. Please try again in a moment."),
    gettext_noop("Align left"),
    gettext_noop("Align right"),
    gettext_noop("Automatic"),
    gettext_noop("Block"),
    gettext_noop("Caption (optional)"),
    gettext_noop("Center"),
    gettext_noop("Content"),
    gettext_noop("Delete block"),
    gettext_noop("Delete column"),
    gettext_noop("Delete row"),
    gettext_noop("Describe the diagram for people who cannot see it"),
    gettext_noop("Description (optional)"),
    gettext_noop("Description of the page"),
    gettext_noop("Diagram"),
    gettext_noop("Diagram as Mermaid text"),
    gettext_noop("Divider"),
    gettext_noop("Embed"),
    gettext_noop("Find a language"),
    gettext_noop("From the media"),
    gettext_noop("Full width"),
    gettext_noop("Gallery"),
    gettext_noop("Header column"),
    gettext_noop("Header row"),
    gettext_noop("Heading"),
    gettext_noop("Image"),
    gettext_noop("Image details"),
    gettext_noop("Info box"),
    gettext_noop("Insert"),
    gettext_noop("Insert a block"),
    gettext_noop("Insert column left"),
    gettext_noop("Insert column right"),
    gettext_noop("Insert image"),
    gettext_noop("Insert row above"),
    gettext_noop("Insert row below"),
    gettext_noop("HTML, also with <style> and <script>"),
    gettext_noop("Language"),
    gettext_noop("Left"),
    gettext_noop("Link card"),
    gettext_noop("Link to the page"),
    gettext_noop("Link to embed"),
    gettext_noop("List"),
    gettext_noop("Load again"),
    gettext_noop("Loading the page …"),
    gettext_noop("Loading the preview image …"),
    gettext_noop("Move down"),
    gettext_noop("Move left"),
    gettext_noop("Move right"),
    gettext_noop("Move up"),
    gettext_noop("Name or source"),
    gettext_noop("No language"),
    gettext_noop("Normal"),
    gettext_noop("Not saved yet. The next attempt follows in a moment."),
    gettext_noop("Numbered list"),
    gettext_noop("Paste a link or an embed code"),
    gettext_noop("Paste the address of a page"),
    gettext_noop("Preview"),
    gettext_noop("Quote"),
    gettext_noop("Remove image"),
    gettext_noop("Remove images"),
    gettext_noop("Remove tag"),
    gettext_noop("Right"),
    gettext_noop("Merge cells"),
    gettext_noop("Rows and columns"),
    gettext_noop("Split cell"),
    gettext_noop("Run JavaScript"),
    gettext_noop("Saved"),
    gettext_noop("Saving …"),
    gettext_noop("Sensitive images"),
    gettext_noop("Series"),
    gettext_noop("Some images could not be loaded. The old post stays."),
    gettext_noop("Source"),
    gettext_noop("Start writing, or type / to insert a block"),
    gettext_noop("Subheading"),
    gettext_noop("Suggestions"),
    gettext_noop("Table"),
    gettext_noop("The post could not be loaded. The old text stays."),
    gettext_noop("The preview image could not be loaded."),
    gettext_noop("The server does not answer. Please try again in a moment."),
    gettext_noop("The upload failed. Please try again."),
    gettext_noop("This code holds no address of a page. Please paste the link instead."),
    gettext_noop("This image is too small."),
    gettext_noop("This image no longer exists."),
    gettext_noop("This link is not supported."),
    gettext_noop("This post belongs to no series yet. Choose one in the details."),
    gettext_noop("Title"),
    gettext_noop("Title card"),
    gettext_noop("Title of the content"),
    gettext_noop("Title of the page"),
    gettext_noop("Turn into a link card"),
    gettext_noop("Untitled"),
    gettext_noop("Upload"),
    gettext_noop("Upload an image"),
    gettext_noop("Wide"),
    gettext_noop("You are signed out. Sign in again in another tab, then go on here."),
    gettext_noop("You may no longer change this text."),
    gettext_noop("or drop an image here"),
    gettext_noop("or drop images here"),
    gettext_noop("View on {site}"),
]

# Every icon of assets/js/editor, by its name in Lucide.
EDITOR_ICONS = [
    *TOOLBAR_ICONS,
    "arrow-down",
    "arrow-up",
    "chevron-down",
    "code-xml",
    "ellipsis",
    "file-down",
    "heading",
    "heading-2",
    "heading-3",
    "image",
    "image-off",
    "images",
    "info",
    "library",
    "list",
    "list-ordered",
    "minus",
    "move-horizontal",
    "panel-left",
    "panel-right",
    "pencil",
    "plus",
    "rectangle-horizontal",
    "refresh-cw",
    "square",
    "square-play",
    "table",
    "text-align-center",
    "text-align-end",
    "text-align-start",
    "text-quote",
    "user",
    "workflow",
    "x",
]


def entry_view(view: Callable[..., HttpResponse]) -> Callable[..., HttpResponse]:
    """A site view about posts or pages. Pages belong to the editors."""

    @site_view(Right.WRITE)
    @wraps(view)
    def wrapper(request: HttpRequest, access: Access, *args, model: type[Entry], **kwargs):
        if model is Page and not access.may(Right.EDIT_OTHERS):
            raise PermissionDenied
        return view(request, access, *args, model=model, **kwargs)

    return wrapper


def entries(access: Access, model: type[Entry]) -> EntryQuerySet:
    return access.pages() if model is Page else access.posts()


def editable(access: Access, found: EntryQuerySet, pk: int) -> Entry:
    entry = get_object_or_404(found, pk=pk)
    if not access.may_edit(entry):
        raise PermissionDenied
    return entry


def entry_url(name: str, entry: Entry, query: Mapping[str, Any] | None = None) -> str:
    args = [entry.site.slug, entry.pk]
    return reverse(f"{name}_{entry._meta.model_name}", args=args, query=query)


def list_url(site: Site, model: type[Entry], query: Mapping[str, Any] | None = None) -> str:
    return reverse(f"{model._meta.model_name}s", args=[site.slug], query=query)


def trash_url(site: Site, query: Mapping[str, Any] | None = None) -> str:
    return reverse("trash", args=[site.slug], query=query)


def list_context(access: Access, model: type[Entry]) -> dict[str, Any]:
    """What `_entries.html` and `_new_entry.html` need besides the rows.

    With a `selection_url`, each row also gets a box and its buttons.
    """

    return {
        "is_posts": model is Post,
        "kinds": Post.Kind,
        "new_url": reverse(f"new_{model._meta.model_name}", args=[access.site.slug]),
        "shows_authors": access.may(Right.EDIT_OTHERS),
    }


class Row(NamedTuple):
    """An entry in a list."""

    entry: Entry
    # Of its editor. Empty if the account may not open it.
    url: str
    # On the blog. Empty while readers cannot open it.
    public_url: str
    # Finding it may render the whole text, so nothing does it twice.
    label: str
    thumbnail: content.Picture | None
    may_edit: bool
    # The words of the text that a search found. Every second piece is one of them.
    passage: list[str]


def entry_rows(
    request: HttpRequest,
    access: Access,
    shown: Iterable[Entry],
    passages: Mapping[int, list[str]] | None = None,
) -> list[Row]:
    shown = list(shown)
    thumbnails = sharing.thumbnails(access.site, shown)
    # Asked once, since each call reads the domain from the database.
    blog = blog_url(access.site, "/")
    rows = []
    for entry in shown:
        # Its page asks the site for each entry.
        entry.site = access.site
        may_edit = access.may_edit(entry)
        is_open = may_edit and entry.trashed_at is None
        url = entry_url("edit", entry, query=request.GET) if is_open else ""
        public_url = (
            blog + entry_path(entry).removeprefix("/") if blog and entry.is_reachable else ""
        )
        thumbnail = thumbnails.get(entry.pk)
        passage = (passages or {}).get(entry.pk, [])
        rows.append(Row(entry, url, public_url, entry.label, thumbnail, may_edit, passage))
    return rows


def read_period(value: str, zone: ZoneInfo) -> tuple[datetime, datetime] | None:
    """The start of a year or a month, such as "2026" or "2026-05", and that of the next one."""

    match = re.fullmatch(r"([12][0-9]{3})(?:-(0[1-9]|1[0-2]))?", value)
    if match is None:
        return None

    year, month = int(match[1]), int(match[2] or 1)
    start = datetime(year, month, 1, tzinfo=zone)
    if match[2] and month < 12:
        return start, start.replace(month=month + 1)
    return start, datetime(year + 1, 1, 1, tzinfo=zone)


@dataclass
class CalendarYear:
    """A year with its months. Each one comes with whether it has an entry."""

    # A text, as in the address, since a template would write 2,026 in English.
    number: str
    months: list[tuple[date, bool]]
    is_open: bool


def calendar_of(
    found: EntryQuerySet, zone: ZoneInfo, chosen: datetime | None
) -> list[CalendarYear]:
    """The years that have an entry and the chosen one, the latest first."""

    months = found.dated().annotate(month=TruncMonth("date", tzinfo=zone)).order_by()
    used = {month.date() for month in months.values_list("month", flat=True).distinct()}
    years = {month.year for month in used} | ({chosen.year} if chosen else set())
    shown = chosen.year if chosen else max(years, default=0)
    return [
        CalendarYear(
            number=str(year),
            months=[(month, month in used) for month in (date(year, n, 1) for n in range(1, 13))],
            is_open=year == shown,
        )
        for year in sorted(years, reverse=True)
    ]


@entry_view
@filtered
def listing(request: HttpRequest, access: Access, model: type[Entry]) -> HttpResponse:
    status = chosen(request, "status", dict(Entry.STAGES))
    listed = entries(access, model).written()

    query = search_words(request)
    search = Search(query, access.site.language)
    found = listed.filter(search.condition).last_written_first()
    if status:
        found = found.at_stage(status)
    kind = chosen(request, "kind", Post.Kind.values) if model is Post else ""
    if kind:
        found = found.filter(kind=kind)

    zone = ZoneInfo(access.site.time_zone)
    period = request.GET.get("period", "")
    if span := read_period(period, zone):
        found = found.dated().filter(date__gte=span[0], date__lt=span[1])
    else:
        period = ""
    start = span[0] if span else None

    if search.wanted:
        found = found.order_by(search.rank.desc(), "-draft__updated_at", "-pk")
    # Counting the entries apart from loading them would search all texts twice.
    page = Paginator(list(found.values_list("pk", flat=True)), PER_PAGE).get_page(
        request.GET.get("page")
    )
    shown_entries = listed.filter(pk__in=page.object_list)
    shown = shown_entries.with_drafts().select_related("author", "site").in_bulk()
    page.object_list = [shown[pk] for pk in page.object_list if pk in shown]
    selects = [("status", _("Status"), status, [("", _("Every status")), *Entry.STAGES])]
    if model is Post:
        selects.append(("kind", _("Kind"), kind, [("", _("Every kind")), *Post.Kind.choices]))
    context = list_context(access, model) | {
        "title": _("Posts") if model is Post else _("Pages"),
        "query": query,
        "selects": selects,
        "period": period,
        "chosen": start,
        "calendar": calendar_of(listed, zone, start),
        "is_filtered": bool(query or status or kind or period),
        "page": page,
        "rows": entry_rows(request, access, page, search.passages(shown_entries)),
        "selection_url": reverse(
            f"change_{model._meta.model_name}s", args=[access.site.slug], query=request.GET
        ),
    }
    return site_page(request, access, "studio/entries.html", context)


@entry_view
@require_POST
def new_entry(request: HttpRequest, access: Access, model: type[Entry]) -> HttpResponse:
    kind = {}
    if model is Post and "kind" in request.POST:
        kind = {"kind": request.POST["kind"]}
        # A link needs an address, which new_link() asks for.
        if kind["kind"] not in Post.Kind or kind["kind"] == Post.Kind.LINK:
            return HttpResponseBadRequest("Unknown kind.")

    # The lists leave it out until it is saved, and a task deletes it if that never happens.
    entry = model.objects.create(site=access.site, author_id=access.user_id, **kind)
    return redirect(entry_url("edit", entry))


@site_view(Right.WRITE)
def new_link(request: HttpRequest, access: Access) -> HttpResponse:
    """Asks for the address of a page, and creates a draft with it and the title of the page."""

    form = LinkPostForm(request.POST or None)
    if not form.is_valid():
        return site_page(request, access, "studio/new_link.html", {"form": form})

    outbound.release_connection()
    address = form.cleaned_data["reference"]
    title = title_at(address)

    entry = Post.objects.create(
        site=access.site,
        author_id=access.user_id,
        kind=Post.Kind.LINK,
    )
    draft = entry.draft
    draft.reference, draft.reference_title = address, title
    draft.reference_kind = Post.Reference.REPOST
    draft.title, draft.edited_by_id = title, access.user_id
    # The lists show it at once, since somebody chose the page.
    draft.revision = 1
    draft.save()
    return redirect(entry_url("edit", entry))


@entry_view
# The Back button would otherwise show the text of the first visit, with an outdated revision.
@never_cache
def edit(request: HttpRequest, access: Access, pk: int, model: type[Entry]) -> HttpResponse:
    entry = editable(access, entries(access, model), pk)
    draft = entry.draft
    if locks.is_held(draft) and draft.held_by_id != access.user_id:
        return locked_page(request, access, entry)

    # Another window of the same account looks like this one until lock.mjs sends its name.
    return editor_page(request, access, entry)


def locked_page(request: HttpRequest, access: Access, entry: Entry) -> HttpResponse:
    """Who edits the entry, and its text to read."""

    draft = entry.draft
    state = content.with_cover(draft.content, draft.cover)
    pictures = images.pictures(access.site, state)
    html = content.render(state, pictures, on_page=True, in_studio=True)
    context = {
        "entry": entry,
        "draft": draft,
        "is_post": isinstance(entry, Post),
        "is_held": locks.is_held(draft),
        "is_own": draft.held_by_id == access.user_id,
        "may_take": locks.may_take(access, draft),
        "name": locks.holder_name(access, draft),
        "html": lead_to_blog(html, blog_url(access.site, "/")),
        "back_url": list_url(access.site, type(entry), query=request.GET),
        "edit_url": entry_url("edit", entry, query=request.GET),
        "locked_url": entry_url("locked", entry, query=request.GET),
        "take_url": entry_url("take", entry, query=request.GET),
    }
    return site_page(request, access, "studio/locked.html", context)


@entry_view
@never_cache
def show_locked(request: HttpRequest, access: Access, pk: int, model: type[Entry]) -> HttpResponse:
    return locked_page(request, access, editable(access, entries(access, model), pk))


def refuse_held(request: HttpRequest, entry: Entry) -> HttpResponse:
    """The answer to a form that would change an entry which another window holds."""

    messages.error(request, _("Another window has this open, so nothing was changed."))
    return redirect(entry_url("locked", entry, query=request.GET))


def held_elsewhere() -> JsonResponse:
    message = _("This is open in another window now. Nothing is saved here any more.")
    return refused(message, HTTPStatus.LOCKED)


@entry_view
@require_POST
@transaction.atomic
def lock(request: HttpRequest, access: Access, pk: int, model: type[Entry]) -> HttpResponse:
    """The request of an open editor, which it repeats, and the one with `leaves` at its end."""

    window, former = request.POST.get("window", ""), request.POST.get("former", "")
    if not 0 < len(window) <= WINDOW_LENGTH or content.UNSTORABLE.search(window):
        return HttpResponseBadRequest("The window has no name.")

    entry = editable(access, entries(access, model).select_for_update(of=("self",)), pk)
    draft = entry.draft
    if "leaves" in request.POST:
        if draft.window == window:
            locks.release(draft)
        return HttpResponse(status=HTTPStatus.NO_CONTENT)

    if locks.is_held(draft, window) and draft.window != former:
        return held_elsewhere()
    # A save of the same window may be on its way.
    if draft.window != window and request.POST.get("revision") != str(draft.revision):
        return outdated()

    locks.hold(draft, access.user_id, window, former)
    return JsonResponse({})


@entry_view
@require_POST
@transaction.atomic
def take(request: HttpRequest, access: Access, pk: int, model: type[Entry]) -> HttpResponse:
    """Goes on here with what another window holds, which can save nothing from then on."""

    entry = editable(access, entries(access, model).select_for_update(of=("self",)), pk)
    draft = entry.draft
    if locks.is_held(draft):
        if not locks.may_take(access, draft):
            raise PermissionDenied
        versions.record_before_change(entry, at_once=True)

    # The other window must not get the entry back before the editor has loaded.
    window = secrets.token_urlsafe(16)
    locks.hold(draft, access.user_id, window)
    request.session["window"] = window
    return redirect(entry_url("edit", entry, query=request.GET))


def suggested_tags(access: Access) -> list[str]:
    """The names of tags in use, the most used one first.

    The tag of a draft that the account may not open would tell about its text.
    """

    own = access.posts().values("pk")
    seen = own.union(Post.objects.filter(site=access.site).public().values("pk"))
    in_drafts = PostDraft.objects.filter(entry__in=own, tags__isnull=False).values("tags")
    known = Tag.objects.filter(site=access.site).filter(Q(posts__in=seen) | Q(pk__in=in_drafts))
    found = known.annotate(uses=Count("posts", distinct=True))
    return list(found.order_by("-uses", "name").values_list("name", flat=True)[:MAX_TAGS])


def editor_page(
    request: HttpRequest, access: Access, entry: Entry, form: DetailsForm | None = None
) -> HttpResponse:
    """The editor. `form` holds details that were refused."""

    draft = entry.draft
    shown = images.pictures(access.site, content.with_cover(draft.content, draft.cover))
    form = form or details_form(access, entry)
    # A refused form may hold a new one.
    if (number := str(form["card_image"].value() or "")).isdecimal():
        found = usable_images(access, entry).filter(pk=number)
        shown |= {image.pk: images.picture(image) for image in found}
    own = set(access.images().filter(pk__in=shown).values_list("pk", flat=True))
    data = {
        "kind": entry.kind if isinstance(entry, Post) else "",
        "title": draft.title,
        "content": draft.content,
        "revision": draft.revision,
        "window": secrets.token_urlsafe(16),
        # From take(), which holds the entry for this page.
        "former": request.session.pop("window", ""),
        "excerpt": draft.excerpt,
        "hasExcerpt": entry.has_excerpt,
        "cover": draft.cover if entry.may_have_cover else None,
        "slug": entry.free_slug(),
        "shown": sign_images(entry),
        "mayCode": access.may(Right.WRITE_CODE),
        "shownCode": sign_code(entry),
        "tags": suggested_tags(access) if isinstance(entry, Post) else [],
        "series": series_data(entry),
        "images": {
            number: images.block_data(picture) | {"isFixed": number not in own}
            for number, picture in shown.items()
        },
        "videos": [
            {
                "name": each.name,
                "pattern": each.pattern.pattern,
            }
            for each in content.VIDEOS
        ],
        "frames": [each.pattern.pattern for each in embeds.FRAME_LINKS],
        "languages": {"names": highlighting.LANGUAGES, "aliases": highlighting.ALIASES},
        "card": {"width": cards.MIN_WIDTH, "height": cards.MIN_HEIGHT},
        "urls": {
            "card": entry_url("card", entry),
            "save": entry_url("save", entry),
            "lock": entry_url("lock", entry),
            "locked": entry_url("locked", entry, query=request.GET),
            "edit": entry_url("edit", entry),
            "images": reverse("upload_image", args=[access.site.slug]),
            # The number of an image follows.
            "details": reverse("media", args=[access.site.slug]),
            "media": reverse("choose_images", args=[access.site.slug]),
            "embeds": reverse("load_embed", args=[access.site.slug]),
            "bookmarks": reverse("load_bookmark", args=[access.site.slug]),
            "diagrams": reverse("draw_diagram", args=[access.site.slug]),
            "highlights": reverse("highlight_code", args=[access.site.slug]),
            "markdown": reverse("read_markdown", args=[access.site.slug]),
            "code": reverse("check_code", args=[access.site.slug]),
            "codeFrame": reverse("code_frame", args=[access.site.slug]),
        },
        "texts": {text: _(text) for text in EDITOR_TEXTS},
        "icons": {name: lucide(name) for name in EDITOR_ICONS},
    }
    may_publish = access.may_publish(entry)
    public_url = blog_url(access.site, entry_path(entry))
    context = {
        "entry": entry,
        "is_post": isinstance(entry, Post),
        "is_note": isinstance(entry, Post) and entry.kind == Post.Kind.NOTE,
        "is_link": isinstance(entry, Post) and entry.kind == Post.Kind.LINK,
        "back_url": list_url(access.site, type(entry), query=request.GET),
        "change_url": entry_url("change", entry, query=request.GET),
        "form": form,
        "cover_picture": shown.get(draft.cover.get("image", 0)),
        "cover_text_length": content.COVER_TEXT_LENGTH,
        "preview_url": entry_url("preview", entry) if public_url else "",
        "public_url": public_url if entry.is_reachable else "",
        "versions_url": entry_url("versions", entry, query=request.GET),
        "may_publish": may_publish,
        "data": data,
    }
    response = site_page(request, access, "studio/editor.html", context)
    # The editor measures the height of a frame, which may come from any site. The preview of a
    # block for HTML comes from the studio.
    return allow_frames(request, response, [CSP.SELF, "https:"])


def series_data(entry: Entry) -> dict[str, Any] | None:
    """The box that the editor shows, with the series of the draft."""

    box = series_box(entry, is_public=False)
    if box is None:
        return None
    parts = [{"title": part.title, "isCurrent": part.is_current} for part in box.parts]
    return {"name": box.name, "parts": parts}


@entry_view
@never_cache
def show_card(request: HttpRequest, access: Access, pk: int, model: type[Entry]) -> JsonResponse:
    """What other sites would show with a link to the draft, for a choice nobody saved.

    The texts are those that stand there without a title and a description of their own.
    """

    entry = editable(access, entries(access, model).select_related("site"), pk)
    number, usable = request.GET.get("image", ""), usable_images(access, entry)
    if number and not number.isdecimal():
        raise Http404
    entry.draft.card_image = get_object_or_404(usable, pk=number) if number else None
    entry.draft.card_is_drawn = bool(request.GET.get("drawn"))

    entry.draft.share_title = request.GET.get("title", "")[: Entry.TITLE_LENGTH]
    card = sharing.draft_card(access.site, entry)
    image = b64encode(sharing.made(card, cards.render)).decode()

    entry.draft.share_title = entry.draft.share_description = ""
    pictures = images.pictures(access.site, entry.draft.shown_content)
    data = entry_data(entry, pictures, is_public=False)
    return JsonResponse(
        {
            "image": f"data:image/jpeg;base64,{image}",
            "title": link_title(data) or access.site.name,
            "description": data["description"],
        }
    )


@site_view(Right.WRITE)
@require_POST
def draw_diagram(request: HttpRequest, access: Access) -> JsonResponse:
    """The drawing for the text in a block, or the reason why there is none."""

    # A form sends each line break as two characters, unlike the stored text.
    code = request.POST.get("code", "").replace("\r\n", "\n")
    drawing = diagrams.draw(code.strip())
    blank_lines = code[: -len(code.lstrip()) or None].count("\n")
    return JsonResponse({"svg": drawing.svg, "error": diagrams.explain(drawing.error, blank_lines)})


@site_view(Right.WRITE)
@require_POST
def highlight_code(request: HttpRequest, access: Access) -> JsonResponse:
    """The parts of a code block that have a color, as pairs of their kind and their text."""

    code = request.POST.get("code", "").replace("\r\n", "\n")
    parts = highlighting.find_parts(code, request.POST.get("language", ""))
    return JsonResponse({"parts": parts or []})


@site_view(Right.WRITE)
@require_POST
def read_markdown(request: HttpRequest, access: Access) -> JsonResponse:
    """The blocks for a text in Markdown."""

    text = request.POST.get("text", "").replace("\r\n", "\n")
    if len(text) > markdown_text.MAX_LENGTH:
        return JsonResponse({"message": _("This text is too long.")}, status=400)
    try:
        return JsonResponse({"blocks": markdown_text.blocks(text)})
    except content.ContentError:
        return JsonResponse({"message": _("This text is nested too deeply.")}, status=400)


@site_view(Right.WRITE)
@require_POST
def check_code(request: HttpRequest, access: Access) -> JsonResponse:
    """The code of a block for HTML as the blog shows it, and what the blog leaves out."""

    try:
        code = content.read_code(json.loads(request.POST.get("code", "")))
    except AttributeError, ValueError:
        return refused(_("This code cannot be shown."), HTTPStatus.BAD_REQUEST)

    hosts = set(Domain.objects.filter(site=access.site).values_list("host", flat=True))
    return JsonResponse(
        {
            "html": custom_html.for_page(code),
            "problems": custom_html.problems(code, hosts),
        }
    )


@site_view(Right.WRITE)
@xframe_options_sameorigin
@csp_report_only_override({})
@csp_override(
    {
        # The code must not act with the rights of the account, so it belongs to no origin.
        "sandbox": ["allow-scripts", "allow-forms"],
        "default-src": [CSP.NONE],
        "script-src": [CSP.SELF, "blob:"],
        "style-src": [CSP.SELF, CSP.UNSAFE_INLINE],
        "font-src": [CSP.SELF],
        "img-src": [CSP.SELF, "data:"],
        "media-src": [CSP.SELF],
        "form-action": [CSP.NONE],
        "frame-ancestors": [CSP.SELF],
    }
)
def code_frame(request: HttpRequest, access: Access) -> HttpResponse:
    """An empty page with the CSS of the theme, into which the editor puts the code of a block."""

    links = mark_safe(theme_stylesheets(access.site))
    return render(request, "html_block.html", {"stylesheets": links, "is_preview": True})


def entry_key(entry: Entry) -> str:
    return f"{entry._meta.model_name}-{entry.pk}"


def sign_images(entry: Entry) -> str:
    """The images the page showed. An author may cut one that an editor chose, and put it back."""

    return signing.dumps(sorted(entry.draft.image_ids), salt=f"images-{entry_key(entry)}")


def signed_images(entry: Entry, signature: object) -> set[int]:
    try:
        return set(signing.loads(str(signature), salt=f"images-{entry_key(entry)}"))
    except signing.BadSignature:
        return set()


def code_digests(state: dict) -> set[str]:
    return {sha256(json.dumps(code).encode()).hexdigest() for code in content.codes(state)}


def sign_code(entry: Entry) -> str:
    """The code the page showed. An author may cut a block of an editor, and put it back."""

    return signing.dumps(sorted(code_digests(entry.draft.content)), salt=f"code-{entry_key(entry)}")


def signed_code(entry: Entry, signature: object) -> set[str]:
    try:
        return set(signing.loads(str(signature), salt=f"code-{entry_key(entry)}"))
    except signing.BadSignature:
        return set()


def shows_foreign_images(access: Access, added: set[int]) -> bool:
    """Whether the account may not use one of the images. Its address would become visible."""

    foreign = Image.objects.filter(site=access.site, pk__in=added)
    return foreign.exclude(pk__in=access.images_with_trash().values("pk")).exists()


def refused(message: str, status: HTTPStatus) -> JsonResponse:
    return JsonResponse({"message": message}, status=status)


@dataclass
class State:
    """What the editor sends.

    `excerpt` and `cover` are None if it has no place for them, such as before a deploy.
    `window` is the name of its page, or nothing before a deploy.
    `shown` are the signed images of its page, and `shown_code` the signed code.
    `details` holds the fields of the panel as a query, or None if nobody changed them.
    """

    title: str
    excerpt: str | None
    cover: dict | None
    content: dict
    revision: int
    window: object
    shown: object
    shown_code: object
    details: str | None


def read_state(body: bytes) -> State:
    """Raises ValueError for anything but a state of the editor."""

    state = json.loads(body)
    if not isinstance(state, dict):
        raise ValueError("The state is no object.")

    title, revision = state.get("title"), state.get("revision")
    if not isinstance(title, str) or not isinstance(revision, int):
        raise ValueError("The state has no title or no revision.")
    details = state.get("details")
    if details is not None and not isinstance(details, str):
        raise ValueError("The details are no text.")

    title = " ".join(title.split())
    if len(title) > Entry.TITLE_LENGTH or content.UNSTORABLE.search(title):
        raise ValueError("The title cannot be stored.")

    excerpt = state.get("excerpt")
    if excerpt is not None:
        if not isinstance(excerpt, str):
            raise ValueError("The excerpt is no text.")
        excerpt = " ".join(excerpt.split())
        if len(excerpt) > Entry.EXCERPT_LENGTH or content.UNSTORABLE.search(excerpt):
            raise ValueError("The excerpt cannot be stored.")

    cover = state.get("cover")
    if cover is not None:
        cover = content.read_cover(cover)

    # Refuses everything that no page could show later.
    if len(content.render(state.get("content"), {})) > content.MAX_HTML:
        raise content.TooLongError("The content is too long.")
    return State(
        title,
        excerpt,
        cover,
        state["content"],
        revision,
        state.get("window", ""),
        state.get("shown"),
        state.get("shownCode"),
        details,
    )


def answer_with(entry: Entry, access: Access, details: str | None) -> dict[str, Any]:
    """Put the details into the draft, without saving it, and return what the editor shows then."""

    errors = {} if details is None else store_changed(access, entry, details)
    draft = entry.draft
    # The address follows the title, and only the server knows how.
    answer = {"revision": draft.revision, "slug": entry.free_slug(), "state": state_badges(entry)}
    if details is not None:
        answer["details"] = {
            "errors": errors,
            "ending": draft.ending if isinstance(draft, PostDraft) else "",
            "series": series_data(entry),
            "has_password": isinstance(draft, PostDraft) and draft.password != "",
        }
    return answer


def outdated() -> JsonResponse:
    message = _("Somebody changed this text in another window. Your changes are not saved.")
    return refused(message, HTTPStatus.CONFLICT)


@entry_view
@require_POST
@transaction.atomic
def save(request: HttpRequest, access: Access, pk: int, model: type[Entry]) -> JsonResponse:
    """The editor sends the draft after every pause. Readers see it after publishing."""

    try:
        state = read_state(request.body)
    except content.TooLongError:
        message = _("This text is too long. Please split it.")
        return refused(message, HTTPStatus.BAD_REQUEST)
    except ValueError:
        # An editor newer or older than the server, such as after a deploy.
        message = _("This text could not be saved. Please copy it and reload the page.")
        return refused(message, HTTPStatus.BAD_REQUEST)

    if state.details is not None:
        lock_site(access)
    # Its draft is read after the lock. A join would give the state before the wait.
    entry = editable(access, entries(access, model).select_for_update(), pk)
    draft = entry.draft
    # Nobody may hold it any more, since a window that closes sends its text last.
    if locks.is_held(draft, str(state.window)):
        return held_elsewhere()

    if state.excerpt is None or not entry.has_excerpt:
        state.excerpt = draft.excerpt
    if state.cover is None or not entry.may_have_cover:
        state.cover = draft.cover
    sent = (state.title, state.excerpt, state.cover, state.content)
    if state.revision != draft.revision:
        # The same state again: the answer to the first request got lost. After any further change,
        # such as one of the details, this window would show an older state.
        is_next = draft.revision == state.revision + 1
        if is_next and sent == (draft.title, draft.excerpt, draft.cover, draft.content):
            stored = state_of(draft)
            answer = answer_with(entry, access, state.details)
            if state_of(draft) == stored:
                return JsonResponse(answer)

            transaction.set_rollback(True)
        return outdated()

    if not access.may(Right.WRITE_CODE):
        known_code = code_digests(draft.content) | signed_code(entry, state.shown_code)
        if code_digests(state.content) - known_code:
            message = _("Only editors and admins may add or change a block with HTML.")
            return refused(message, HTTPStatus.BAD_REQUEST)

    versions.record_before_change(entry)

    known = draft.image_ids
    draft.title, draft.excerpt, draft.cover, draft.content = sent
    added = draft.image_ids - known
    if shows_foreign_images(access, added - signed_images(entry, state.shown)):
        message = _("An image in this text belongs to somebody else. Please upload your own.")
        return refused(message, HTTPStatus.BAD_REQUEST)

    missing = added - images.lock_for_use(access.site.pk, added)

    draft.revision += 1
    draft.edited_by_id = access.user_id
    answer = answer_with(entry, access, state.details)
    draft.save()
    if missing:
        # Such as an image deleted on the media page, which the browser's undo brings back.
        answer["missing"] = sorted(missing)
    return JsonResponse(answer)
