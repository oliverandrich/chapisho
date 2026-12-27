# SPDX-License-Identifier: AGPL-3.0-or-later
"""The studio's list of tags. New ones come from the details of a post."""

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _lazy
from django.utils.translation import ngettext, pgettext
from django.views.decorators.http import require_POST

from chapisho.forms import TagForm
from chapisho.lists import chosen, filtered, search_words, selected
from chapisho.models import Site, Tag, containing_words
from chapisho.rights import Access, Right, site_view
from chapisho.studio import site_page

PER_PAGE = 100
USES = [("used", _lazy("With posts")), ("unused", _lazy("Without posts"))]


def back_to_tags(request: HttpRequest, access: Access) -> HttpResponse:
    return redirect(reverse("tags", args=[access.site.slug], query=request.GET))


@site_view(Right.EDIT_OTHERS)
@filtered
def tags(request: HttpRequest, access: Access) -> HttpResponse:
    return listing(request, access)


def listing(request: HttpRequest, access: Access, refused: TagForm | None = None) -> HttpResponse:
    """`refused` holds the name that one of the tags could not get."""

    query = search_words(request)
    found = containing_words(Tag.objects.filter(site=access.site), query, ["name"])
    # A query that counts ignores the order of the model.
    kept = Q(posts__trashed_at__isnull=True)
    found = found.annotate(post_count=Count("posts", filter=kept)).order_by("name")
    if use := chosen(request, "use", dict(USES)):
        found = found.filter(post_count=0) if use == "unused" else found.exclude(post_count=0)

    page = Paginator(found, PER_PAGE).get_page(request.GET.get("page"))
    forms = {refused.instance.pk: refused} if refused else {}
    context = {
        "title": _("Tags"),
        "query": query,
        "selects": [("use", pgettext("filter", "Use"), use, [("", _("All tags")), *USES])],
        "is_filtered": bool(query or use),
        "page": page,
        "rows": [(tag, forms.get(tag.pk) or TagForm(instance=tag)) for tag in page],
        "selection_url": reverse("delete_tags", args=[access.site.slug], query=request.GET),
    }
    response = site_page(request, access, "studio/tags.html", context)
    if refused:
        # A morph keeps the popover of the form open.
        response["HX-Reswap"] = "innerMorph show:none"
    return response


@site_view(Right.EDIT_OTHERS)
@transaction.atomic
def rename_tag(request: HttpRequest, access: Access, pk: int) -> HttpResponse:
    """Changes the name alone. The address stays, so links to the tag keep working."""

    # The filters ask for this address after a refused name.
    if request.method != "POST":
        return back_to_tags(request, access)

    # Post.set_tags() waits here too, so no post adds the new name meanwhile.
    Site.objects.select_for_update().get(pk=access.site.pk)
    tag = get_object_or_404(Tag, site=access.site, pk=pk)
    form = TagForm(request.POST, instance=tag)
    if form.is_valid():
        form.save()
        messages.success(request, _("Saved."))
        return back_to_tags(request, access)

    return listing(request, access, form)


@site_view(Right.EDIT_OTHERS)
@require_POST
@transaction.atomic
def delete_tags(request: HttpRequest, access: Access) -> HttpResponse:
    """Deletes one tag from its row, or the selected ones."""

    # A post that is being saved with one of them finishes first.
    Site.objects.select_for_update().get(pk=access.site.pk)
    _total, deleted = Tag.objects.filter(site=access.site, pk__in=selected(request)).delete()

    # The total also counts the links to posts.
    if number := deleted.get(Tag._meta.label, 0):
        text = ngettext("%(number)s tag is deleted.", "%(number)s tags are deleted.", number)
        messages.success(request, text % {"number": number})
    return back_to_tags(request, access)
