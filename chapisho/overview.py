# SPDX-License-Identifier: AGPL-3.0-or-later
"""The first page of a site in the studio: what to go on with, and what happens next."""

from dataclasses import dataclass, field

from django.http import HttpRequest, HttpResponse
from django.utils.translation import gettext as _

from chapisho.models import Entry, EntryQuerySet, Mention, Post
from chapisho.moderation import mention_rows
from chapisho.rights import Access, Right, site_view
from chapisho.studio import blog_url, site_page
from chapisho.writing import entry_rows, list_context

Status = Entry.Status

PER_SECTION = 5


@dataclass
class Section:
    title: str
    # One more than the page shows tells whether there is a rest.
    posts: list[Post]
    # The filter of the list that shows the rest.
    status: str = ""
    rows: list = field(default_factory=list)
    mentions: list = field(default_factory=list)
    waiting_mentions: int = 0

    @property
    def has_more(self) -> bool:
        return len(self.posts) > PER_SECTION


def first_of(posts: EntryQuerySet) -> list[Post]:
    return list(posts.with_drafts().select_related("author", "site")[: PER_SECTION + 1])


def sections_of(access: Access) -> list[Section]:
    posts = access.posts().written()
    decides = access.may(Right.EDIT_OTHERS)

    # The posts of the others wait for somebody else, but may still change.
    unfinished = [Status.DRAFT] if decides else [Status.DRAFT, Status.REVIEW]
    own = posts.filter(author=access.user_id, status__in=unfinished).last_written_first()
    sections = [Section(_("Go on writing"), first_of(own), Status.DRAFT if decides else "")]
    if decides:
        reviews = first_of(posts.at_stage(Status.REVIEW).last_written_first())
        waiting = Mention.objects.filter(site=access.site).waiting()
        first = waiting.with_entries()[:PER_SECTION]
        sections.append(
            Section(
                _("Waiting for you"),
                reviews,
                Status.REVIEW,
                mentions=mention_rows(access.site, first),
                waiting_mentions=waiting.count(),
            )
        )

    planned = posts.at_stage(Entry.SCHEDULED).order_by("published_at", "pk")
    published = posts.reachable().order_by("-published_at", "-pk")
    sections += [
        Section(_("Appearing next"), first_of(planned), Entry.SCHEDULED),
        Section(_("Published last"), first_of(published), Status.PUBLISHED),
    ]

    return sections


@site_view()
def overview(request: HttpRequest, access: Access) -> HttpResponse:
    sections = sections_of(access)
    # All rows at once, since their images take one query.
    shown = [post for section in sections for post in section.posts[:PER_SECTION]]
    rows = {row.entry.pk: row for row in entry_rows(request, access, shown)}
    for section in sections:
        section.rows = [rows[post.pk] for post in section.posts[:PER_SECTION]]

    context = list_context(access, Post) | {
        "address": blog_url(access.site, "/"),
        "sections": [each for each in sections if each.rows or each.mentions],
        # The template calls it only if there is no section.
        "has_posts": access.posts().written().exists,
    }
    return site_page(request, access, "studio/overview.html", context)
