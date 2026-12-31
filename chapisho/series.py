# SPDX-License-Identifier: AGPL-3.0-or-later
"""The studio's list of series and the page of each."""

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import ngettext, pgettext
from django.views.decorators.http import require_POST

from chapisho import page_cache
from chapisho.blog import list_url
from chapisho.forms import NewSeriesForm, SeriesForm
from chapisho.lists import filtered, search_words, selected
from chapisho.models import Post, Series, Site, containing_words, unused_slug
from chapisho.rights import Access, Right, site_view
from chapisho.studio import blog_url, move_by_one, site_page

PER_PAGE = 100


def back_to_list(request: HttpRequest, access: Access) -> HttpResponse:
    return redirect(reverse("series", args=[access.site.slug], query=request.GET))


@site_view(Right.EDIT_OTHERS)
@filtered
def series(request: HttpRequest, access: Access) -> HttpResponse:
    return list_page(request, access, NewSeriesForm(instance=Series(site=access.site)))


def list_page(request: HttpRequest, access: Access, form: NewSeriesForm) -> HttpResponse:
    """The list with the form for a new series, which may be a refused one."""

    query = search_words(request)
    found = containing_words(Series.objects.filter(site=access.site), query, ["name"])
    # A query that counts ignores the order of the model.
    kept = Q(parts__trashed_at__isnull=True)
    found = found.annotate(post_count=Count("parts", filter=kept)).order_by("name")

    page = Paginator(found, PER_PAGE).get_page(request.GET.get("page"))
    context = {
        "title": pgettext("several", "Series"),
        "query": query,
        "is_filtered": bool(query),
        "page": page,
        "rows": page,
        "form": form,
        "selection_url": reverse("delete_series", args=[access.site.slug], query=request.GET),
    }
    return site_page(request, access, "studio/series_list.html", context)


@site_view(Right.EDIT_OTHERS)
@transaction.atomic
def add_series(request: HttpRequest, access: Access) -> HttpResponse:
    if request.method != "POST":
        return back_to_list(request, access)

    # Another request with the same name finishes first.
    Site.objects.select_for_update(no_key=True).get(pk=access.site.pk)
    form = NewSeriesForm(request.POST, instance=Series(site=access.site))
    if not form.is_valid():
        return list_page(request, access, form)

    form.instance.slug = unused_slug(Series, access.site, form.instance.name)
    form.save()
    return back_to_list(request, access)


@site_view(Right.EDIT_OTHERS)
@transaction.atomic
def edit_series(request: HttpRequest, access: Access, pk: int) -> HttpResponse:
    """Changes the texts and the box. The address stays, so links to the series keep working."""

    if request.method == "POST":
        # Post.set_series() waits here too, so no post adds the new name meanwhile.
        Site.objects.select_for_update(no_key=True).get(pk=access.site.pk)
    found = get_object_or_404(Series, site=access.site, pk=pk)
    # The form changes its instance, even if it refuses a value.
    title = found.name

    form = SeriesForm(request.POST or None, instance=found)
    if form.is_valid():
        form.save()
        messages.success(request, _("Saved."))
        return back_to_list(request, access)

    parts = Post.objects.filter(series=found).in_series()
    context = {
        "title": title,
        "series": found,
        "form": form,
        "parts": parts.select_related("site"),
        "back_url": reverse("series", args=[access.site.slug], query=request.GET),
        # The blog has no page for a series without public posts.
        "public_url": blog_url(access.site, list_url("series", 1, found.slug))
        if parts.public().exists()
        else None,
    }
    return site_page(request, access, "studio/series.html", context)


@site_view(Right.EDIT_OTHERS)
@require_POST
@transaction.atomic
def move_part(request: HttpRequest, access: Access, pk: int, post_pk: int) -> HttpResponse:
    # Another change of the order finishes first.
    Site.objects.select_for_update(no_key=True).get(pk=access.site.pk)
    found = get_object_or_404(Series, site=access.site, pk=pk)
    part = get_object_or_404(Post, series=found, pk=post_pk)

    parts = list(Post.objects.filter(series=found).in_series().defer("content", "public_content"))
    move_by_one(parts, part, request.POST.get("direction"))
    for position, each in enumerate(parts, start=1):
        each.series_position = position
    Post.objects.bulk_update(parts, ["series_position"])
    # bulk_update() sends no signal.
    page_cache.renew_entries([part])
    return redirect("edit_series", site=access.site.slug, pk=pk)


@site_view(Right.EDIT_OTHERS)
@require_POST
@transaction.atomic
def delete_series(request: HttpRequest, access: Access) -> HttpResponse:
    """Deletes one series from its row, or the selected ones."""

    # A post that is being saved with one of them finishes first.
    Site.objects.select_for_update(no_key=True).get(pk=access.site.pk)
    _total, deleted = Series.objects.filter(site=access.site, pk__in=selected(request)).delete()

    if number := deleted.get(Series._meta.label, 0):
        text = ngettext("%(number)s series is deleted.", "%(number)s series are deleted.", number)
        messages.success(request, text % {"number": number})
    return back_to_list(request, access)
