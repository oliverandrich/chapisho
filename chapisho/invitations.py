# SPDX-License-Identifier: AGPL-3.0-or-later
"""Invitations to a site. ithibati holds the link; SiteInvitation adds the site and the role."""

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Exists, OuterRef, Q, QuerySet
from django.utils import timezone
from django.utils.translation import gettext as _
from ithibati.models import Invitation

from chapisho.models import Membership, Site, SiteInvitation, User
from chapisho.rights import Right, roles_with


def authorized(planned: QuerySet[SiteInvitation]) -> QuerySet[SiteInvitation]:
    """The invitations whose sender may still invite to the site.

    Checked when a link is used, since a sender can lose the right in many ways.
    """

    inviters = Membership.objects.filter(
        site=OuterRef("site"),
        user=OuterRef("invitation__invited_by"),
        role__in=roles_with(Right.MANAGE_TEAM),
    )
    return planned.filter(
        Q(invitation__invited_by__is_superuser=True) | Exists(inviters),
        invitation__invited_by__is_active=True,
    )


def open_invitations(site: Site) -> QuerySet[SiteInvitation]:
    """The invitations to `site` whose link works."""

    return authorized(SiteInvitation.objects.all().usable().filter(site=site))


@transaction.atomic
def invite(
    *, site: Site, role: str, invited_by: User, note: str = "", identifier: str = ""
) -> tuple[SiteInvitation, str]:
    """A new invitation and the token of its link, which is stored nowhere."""

    invitation, token = Invitation.issue(note=note, identifier=identifier, invited_by=invited_by)
    planned = SiteInvitation.objects.create(invitation=invitation, site=site, role=role)
    return planned, token


@transaction.atomic
def join(user: User, token: str) -> tuple[Membership, bool]:
    """The membership of an existing account through a link, and whether it is new.

    A member keeps their role, and the link stays usable. Raises ValidationError.
    """

    # Locked like in ithibati's registration, so one link admits one person.
    found = Invitation.find(token)
    usable = Invitation.objects.all().usable().select_for_update()
    invitation = usable.filter(pk=found.pk).first() if found else None

    planned = authorized(SiteInvitation.objects.filter(invitation=invitation)).first()
    if invitation is None or planned is None:
        raise ValidationError(_("This invitation is unknown, expired or already used."))

    if invitation.identifier and invitation.identifier != user.get_username():
        raise ValidationError(_("This invitation belongs to another address."))

    membership, created = Membership.objects.get_or_create(
        user=user, site=planned.site, defaults={"role": planned.role}
    )
    if created:
        invitation.accepted_at = timezone.now()
        invitation.save(update_fields=["accepted_at"])

    return membership, created


def give_role(sender, user, invitation, **kwargs) -> None:
    """Gives a new account its role."""

    if invitation.grants_admin:
        # From `claim`, for a superadmin, who needs no role.
        return

    planned = authorized(SiteInvitation.objects.filter(invitation=invitation)).first()
    if planned is None:
        # Undoes the registration, which would leave an account without a site.
        raise PermissionDenied

    Membership.objects.create(user=user, site_id=planned.site_id, role=planned.role)


# The checks above already refuse the links that these receivers withdraw. With them, a person
# learns it from ithibati before the registration starts.


def withdraw(planned: QuerySet[SiteInvitation]) -> None:
    for each in planned.select_related("invitation"):
        each.invitation.withdraw()


def withdraw_unauthorized(sender, instance: Membership, *, created=False, **kwargs) -> None:
    """Ends the invitations of people who may no longer invite to the site."""

    if not created:
        planned = SiteInvitation.objects.all().usable().filter(site=instance.site_id)
        withdraw(planned.exclude(pk__in=authorized(planned)))


def withdraw_of_sender(user: User) -> None:
    """Ends the invitations of an account that may no longer invite to their sites."""

    planned = SiteInvitation.objects.all().usable().filter(invitation__invited_by=user)
    withdraw(planned.exclude(pk__in=authorized(planned)))


def withdraw_of_deleted(sender, instance: User, **kwargs) -> None:
    """Ends all invitations of a deleted account, whose sender nobody could find afterwards."""

    withdraw(SiteInvitation.objects.all().usable().filter(invitation__invited_by=instance))


def withdraw_addressed(sender, instance: Membership, **kwargs) -> None:
    """Ends the invitations to the address of a removed member, who could return with them."""

    planned = SiteInvitation.objects.all().usable().filter(site=instance.site_id)
    withdraw(planned.filter(invitation__identifier=instance.user.get_username()))


def withdraw_of_site(sender, instance: Site, **kwargs) -> None:
    """Ends the invitations to a deleted site."""

    withdraw(SiteInvitation.objects.all().usable().filter(site=instance))
