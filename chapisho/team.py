# SPDX-License-Identifier: AGPL-3.0-or-later
"""The studio's team page, and the way of an existing account into a site."""

from typing import cast

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import QuerySet, Value
from django.db.models.functions import Coalesce, Lower, NullIf
from django.http import HttpRequest, HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST
from ithibati import conf, mail
from ithibati.models import Invitation

from chapisho.forms import InvitationForm, RoleForm
from chapisho.invitations import invite, join, open_invitations
from chapisho.models import Membership, User
from chapisho.rights import Access, Right, site_view
from chapisho.studio import site_page


@site_view(Right.MANAGE_TEAM)
@never_cache
def team(request: HttpRequest, access: Access) -> HttpResponse:
    """The members and open invitations of a site, and the form that invites a person."""

    user = cast(User, request.user)
    form = InvitationForm(request.POST or None, site=access.site)
    limit = conf.invitations_per_day()
    if form.is_valid() and Invitation.sent_today(user) >= limit:
        form.add_error(
            None, _("You can create %(limit)d invitations in 24 hours.") % {"limit": limit}
        )

    shown = {}
    if form.is_valid():
        planned, token = invite(site=access.site, invited_by=user, **form.cleaned_data)
        address = planned.invitation.identifier
        link = Invitation.link(token)
        mailed = {"link": link, "invitation": planned.invitation, "site": access.site}
        if address and mail.send("invitation", address, mailed):
            messages.success(
                request, _("The invitation went to %(sent_to)s.") % {"sent_to": address}
            )
            return redirect("team", site=access.site.slug)

        # Shown in this answer only; the database keeps the digest.
        shown = {"link": link, "failed_to": address}
        form = InvitationForm(site=access.site)

    members = Membership.objects.filter(site=access.site).select_related("user")
    shown_name = Coalesce(NullIf("user__name", Value("")), f"user__{User.USERNAME_FIELD}")
    planned = open_invitations(access.site)
    context = {
        "form": form,
        "members": members.order_by(Lower(shown_name), f"user__{User.USERNAME_FIELD}"),
        "planned": planned.select_related("invitation").order_by("invitation__expires_at"),
        "roles": Membership.Role.choices,
    }
    response = site_page(request, access, "studio/team.html", context | shown)
    if shown:
        # The link stands at the top, far above the form. See scroll.js.
        response["HX-Reswap"] = "innerHTML show:top"
    return response


@site_view(Right.MANAGE_TEAM)
@require_POST
def withdraw_invitation(request: HttpRequest, access: Access, pk: int) -> HttpResponse:
    get_object_or_404(open_invitations(access.site), pk=pk).invitation.withdraw()
    return redirect("team", site=access.site.slug)


def others(request: HttpRequest, access: Access) -> QuerySet[Membership]:
    """The members an admin may change. Without oneself, nobody locks themselves out."""

    return Membership.objects.filter(site=access.site).exclude(user=cast(User, request.user))


@site_view(Right.MANAGE_TEAM)
@require_POST
@transaction.atomic
def change_role(request: HttpRequest, access: Access, pk: int) -> HttpResponse:
    # Locked, since save() would insert a row again that another admin removed meanwhile.
    membership = get_object_or_404(others(request, access).select_for_update(), pk=pk)
    form = RoleForm(request.POST, instance=membership)
    if not form.is_valid():
        return HttpResponseBadRequest()

    form.save()
    messages.success(request, _("Saved."))
    return redirect("team", site=access.site.slug)


@site_view(Right.MANAGE_TEAM)
@require_POST
def remove_member(request: HttpRequest, access: Access, pk: int) -> HttpResponse:
    membership = get_object_or_404(others(request, access), pk=pk)
    membership.delete()

    text = _("%(name)s no longer belongs to the site.")
    messages.success(request, text % {"name": membership.user.unique_name})
    return redirect("team", site=access.site.slug)


@login_required
def join_site(request: HttpRequest) -> HttpResponse:
    """Accepts an invitation with the signed-in account. The invite page posts the link's token."""

    if request.method != "POST":
        # The way back from a sign-in; the browser tab still holds the token.
        return redirect("ithibati:invite")

    try:
        membership, created = join(cast(User, request.user), request.POST.get("token", ""))
    except ValidationError as error:
        messages.error(request, error.message)
        return redirect("ithibati:invite")

    text = _("Welcome to %(site)s.") if created else _("You already belong to %(site)s.")
    messages.success(request, text % {"site": membership.site})
    return redirect("site", site=membership.site.slug)
