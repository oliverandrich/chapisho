# SPDX-License-Identifier: AGPL-3.0-or-later
"""The studio's list of received webmentions. mentions.py receives and checks them."""

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Count
from django.http import HttpRequest, HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from chapisho.mentions import is_shared
from chapisho.models import Mention
from chapisho.rights import Access, Right, site_view
from chapisho.studio import site_page

PER_PAGE = 50
Status = Mention.Status


@site_view(Right.EDIT_OTHERS)
def mentions(request: HttpRequest, access: Access) -> HttpResponse:
    checked = Mention.objects.filter(site=access.site).exclude(status=Status.NEW)
    counts = dict(checked.order_by().values_list("status").annotate(Count("pk")))
    status = request.GET.get("status", "")
    if status not in {Status.WAITING, Status.SHOWN, Status.HIDDEN}:
        # What needs a decision comes first.
        status = Status.WAITING if counts.get(Status.WAITING) else Status.SHOWN

    found = checked.filter(status=status).select_related("post", "page")
    context = {
        "page": Paginator(found, PER_PAGE).get_page(request.GET.get("page")),
        "status": status,
        "statuses": [
            (each.value, each.label, counts.get(each.value, 0))
            for each in (Status.WAITING, Status.SHOWN, Status.HIDDEN)
        ],
    }
    return site_page(request, access, "studio/mentions.html", context)


@site_view(Right.EDIT_OTHERS)
@require_POST
def change_mention(request: HttpRequest, access: Access, pk: int) -> HttpResponse:
    found = Mention.objects.filter(site=access.site).exclude(status=Status.NEW)
    mention = get_object_or_404(found, pk=pk)
    # A check may run at the same time, so only the status is written.
    same = Mention.objects.filter(pk=pk)

    match request.POST.get("action"):
        # A hidden one without an address is empty, since its page no longer links here.
        case "show" if mention.url:
            same.update(status=Status.SHOWN)
            message = _("Readers see it now. New mentions from %(host)s appear at once.")
            if is_shared(mention.host):
                message = _("Readers see it now.")
            messages.success(request, message % {"host": mention.host})
        case "hide":
            same.update(status=Status.HIDDEN)
            messages.success(request, _("Hidden. Readers do not see it any more."))
        case "delete":
            same.delete()
            messages.success(request, _("Deleted."))
        case _other:
            return HttpResponseBadRequest()

    url = reverse("mentions", args=[access.site.slug])
    return redirect(f"{url}?status={mention.status}")
