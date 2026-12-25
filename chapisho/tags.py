# SPDX-License-Identifier: AGPL-3.0-or-later
"""The studio's list of tags. New ones come from the details of a post."""

from copy import copy

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from chapisho.forms import TagForm
from chapisho.models import Site, Tag
from chapisho.rights import Access, Right, site_view
from chapisho.studio import site_page

PER_PAGE = 100


def tags_url(access: Access) -> str:
    return reverse("tags", args=[access.site.slug])


@site_view(Right.EDIT_OTHERS)
def tags(request: HttpRequest, access: Access) -> HttpResponse:
    found = Tag.objects.filter(site=access.site).annotate(post_count=Count("posts"))
    page = Paginator(found, PER_PAGE).get_page(request.GET.get("page"))
    context = {"page": page, "rows": [(tag, TagForm(instance=tag)) for tag in page]}
    return site_page(request, access, "studio/tags.html", context)


@site_view(Right.EDIT_OTHERS)
@transaction.atomic
def rename_tag(request: HttpRequest, access: Access, pk: int) -> HttpResponse:
    """Changes the name alone. The address stays, so links to the tag keep working."""

    # Post.set_tags() waits here too, so no post adds the new name meanwhile.
    Site.objects.all().lock(access.site.pk)
    found = Tag.objects.filter(site=access.site).annotate(post_count=Count("posts"))
    tag = get_object_or_404(found, pk=pk)
    if request.method != "POST":
        return redirect(tags_url(access))

    # A copy, since validation writes refused values into the instance the page shows.
    form = TagForm(request.POST, instance=copy(tag))
    if form.is_valid():
        form.save()
        messages.success(request, _("Saved."))
        return redirect(tags_url(access))

    return site_page(request, access, "studio/tags.html", {"rows": [(tag, form)]})


@site_view(Right.EDIT_OTHERS)
@require_POST
@transaction.atomic
def delete_tag(request: HttpRequest, access: Access, pk: int) -> HttpResponse:
    # A post that is being saved with this tag finishes first.
    Site.objects.all().lock(access.site.pk)
    get_object_or_404(Tag, site=access.site, pk=pk).delete()
    messages.success(request, _("Deleted."))
    return redirect(tags_url(access))
