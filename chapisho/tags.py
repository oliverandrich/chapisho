# SPDX-License-Identifier: AGPL-3.0-or-later
"""The studio's list of tags and the page of each. New ones come from the details of a post."""

from collections.abc import Iterable

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, F, IntegerField, OuterRef, Q, QuerySet, Subquery
from django.db.models.functions import Coalesce
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _lazy
from django.utils.translation import ngettext, pgettext
from django.views.decorators.http import require_POST

from chapisho.addresses import list_url
from chapisho.forms import TagForm
from chapisho.lists import chosen, filtered, search_words, selected
from chapisho.models import Post, PostDraft, Site, Tag, containing_words
from chapisho.rights import Access, Right, site_view
from chapisho.studio import blog_url, site_page

PER_PAGE = 100
USES = [("used", _lazy("With posts")), ("unused", _lazy("Without posts"))]


def back_to_tags(request: HttpRequest, access: Access) -> HttpResponse:
    return redirect(reverse("tags", args=[access.site.slug], query=request.GET))


@site_view(Right.EDIT_OTHERS)
@filtered
def tags(request: HttpRequest, access: Access) -> HttpResponse:
    query = search_words(request)
    found = containing_words(Tag.objects.filter(site=access.site), query, ["name"])
    found = with_post_count(found, "tags").order_by("name")
    if use := chosen(request, "use", dict(USES)):
        found = found.filter(post_count=0) if use == "unused" else found.exclude(post_count=0)

    page = Paginator(found, PER_PAGE).get_page(request.GET.get("page"))
    context = {
        "title": _("Tags"),
        "query": query,
        "selects": [("use", pgettext("filter", "Use"), use, [("", _("All tags")), *USES])],
        "is_filtered": bool(query or use),
        "page": page,
        "rows": page,
        "selection_url": reverse("delete_tags", args=[access.site.slug], query=request.GET),
    }
    return site_page(request, access, "studio/tags.html", context)


def with_post_count(found: QuerySet, field: str) -> QuerySet:
    """Tags or series with the number of posts that have them, for readers or in their draft."""

    own = OuterRef("pk")
    posts = Post.objects.filter(Q(**{field: own}) | Q(**{f"draft__{field}": own}))
    # Of one site, so this gives one row.
    number = posts.order_by().values("site").annotate(number=Count("pk", distinct=True))
    counted = Subquery(number.values("number"), output_field=IntegerField())
    return found.annotate(post_count=Coalesce(counted, 0))


def outdate_drafts(tags: Iterable[int]) -> None:
    """An open editor sends the names of the tags, and would bring the former ones back."""

    found = PostDraft.objects.filter(pk__in=PostDraft.objects.filter(tags__in=tags).values("pk"))
    found.update(revision=F("revision") + 1)


@site_view(Right.EDIT_OTHERS)
@transaction.atomic
def edit_tag(request: HttpRequest, access: Access, pk: int) -> HttpResponse:
    """Changes the name and the description. The address stays, so links to the tag keep working."""

    if request.method == "POST":
        # Post.set_tags() waits here too, so no post adds the new name meanwhile.
        Site.objects.select_for_update(no_key=True).get(pk=access.site.pk)
    tag = get_object_or_404(Tag, site=access.site, pk=pk)
    # The form changes its instance, even if it refuses a value.
    title = tag.name

    form = TagForm(request.POST or None, instance=tag)
    if form.is_valid():
        form.save()
        if "name" in form.changed_data:
            outdate_drafts([tag.pk])
        messages.success(request, _("Saved."))
        return back_to_tags(request, access)

    # The blog has no page for a tag without public posts.
    is_public = Post.objects.filter(tags=tag).public().exists()
    context = {
        "title": title,
        "form": form,
        "back_url": reverse("tags", args=[access.site.slug], query=request.GET),
        "public_url": blog_url(access.site, list_url("tag", 1, tag.slug)) if is_public else None,
    }
    return site_page(request, access, "studio/tag.html", context)


@site_view(Right.EDIT_OTHERS)
@require_POST
@transaction.atomic
def delete_tags(request: HttpRequest, access: Access) -> HttpResponse:
    """Deletes one tag from its row, or the selected ones."""

    # A post that is being saved with one of them finishes first.
    Site.objects.select_for_update(no_key=True).get(pk=access.site.pk)
    chosen = Tag.objects.filter(site=access.site, pk__in=selected(request))
    outdate_drafts(chosen.values_list("pk", flat=True))
    _total, deleted = chosen.delete()

    # The total also counts the links to posts.
    if number := deleted.get(Tag._meta.label, 0):
        text = ngettext("%(number)s tag is deleted.", "%(number)s tags are deleted.", number)
        messages.success(request, text % {"number": number})
    return back_to_tags(request, access)
