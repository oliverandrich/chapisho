# SPDX-License-Identifier: AGPL-3.0-or-later
"""What an account may do on a site. Every studio view about a site goes through site_view()."""

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from functools import wraps
from typing import cast

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpRequest, HttpResponse

from chapisho.models import Membership, Site, User

Role = Membership.Role


class Right(StrEnum):
    # Drafts of one's own, including their submission for review.
    WRITE = "write"
    # Posts of one's own.
    PUBLISH = "publish"
    # Edit and publish the posts of others, and all pages.
    EDIT_OTHERS = "edit_others"
    CHANGE_SITE = "change_site"
    MANAGE_TEAM = "manage_team"
    CHANGE_DOMAINS = "change_domains"
    DELETE_SITE = "delete_site"


CONTRIBUTOR = frozenset({Right.WRITE})
AUTHOR = CONTRIBUTOR | {Right.PUBLISH}
EDITOR = AUTHOR | {Right.EDIT_OTHERS}
ADMIN = EDITOR | {Right.CHANGE_SITE, Right.MANAGE_TEAM}

RIGHTS = {
    Role.CONTRIBUTOR: CONTRIBUTOR,
    Role.AUTHOR: AUTHOR,
    Role.EDITOR: EDITOR,
    Role.ADMIN: ADMIN,
}


@dataclass(frozen=True)
class Access:
    """An account's access to one site. A superadmin needs no role."""

    site: Site
    role: str | None
    is_superadmin: bool = False

    @property
    def rights(self) -> frozenset[Right]:
        if self.is_superadmin:
            return frozenset(Right)
        return RIGHTS[Role(self.role)] if self.role else frozenset()

    def may(self, right: Right) -> bool:
        return right in self.rights


def site_view(right: Right | None = None) -> Callable:
    """Passes the Access to the site its URL names as `site`, and requires `right` on it.

    Without `right`, any role suffices. A site the account may not see answers like a missing one.
    """

    def decorator(view: Callable[..., HttpResponse]) -> Callable[..., HttpResponse]:
        @login_required
        @wraps(view)
        def wrapper(request: HttpRequest, *args, site: str, **kwargs) -> HttpResponse:
            user = cast(User, request.user)
            found = Site.objects.all().visible_to(user).filter(slug=site).first()
            if found is None:
                raise Http404("No such site.")
            membership = Membership.objects.filter(site=found, user=user).first()
            access = Access(
                site=found,
                role=membership.role if membership else None,
                is_superadmin=user.is_superuser,
            )
            if right is not None and not access.may(right):
                raise PermissionDenied
            return view(request, access, *args, **kwargs)

        # A test looks for it on every URL that names a site.
        wrapper.checks_site = True  # ty: ignore[missing-attribute]
        return wrapper

    return decorator
