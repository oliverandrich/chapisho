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

from chapisho.models import (
    Entry,
    EntryQuerySet,
    Image,
    Membership,
    Page,
    Post,
    Site,
    TrashQuerySet,
    User,
)

Role = Membership.Role


class Right(StrEnum):
    # Drafts of one's own, including their submission for review.
    WRITE = "write"
    # Posts of one's own.
    PUBLISH = "publish"
    # Edit and publish the posts of others, and all pages.
    EDIT_OTHERS = "edit_others"
    # The blocks for HTML, which can change a whole page of the blog.
    WRITE_CODE = "write_code"
    CHANGE_SITE = "change_site"
    MANAGE_TEAM = "manage_team"
    CHANGE_DOMAINS = "change_domains"
    DELETE_SITE = "delete_site"


CONTRIBUTOR = frozenset({Right.WRITE})
AUTHOR = CONTRIBUTOR | {Right.PUBLISH}
EDITOR = AUTHOR | {Right.EDIT_OTHERS, Right.WRITE_CODE}
ADMIN = EDITOR | {Right.CHANGE_SITE, Right.MANAGE_TEAM}

RIGHTS = {
    Role.CONTRIBUTOR: CONTRIBUTOR,
    Role.AUTHOR: AUTHOR,
    Role.EDITOR: EDITOR,
    Role.ADMIN: ADMIN,
}


def roles_with(right: Right) -> list[Role]:
    return [role for role, rights in RIGHTS.items() if right in rights]


@dataclass(frozen=True)
class Access:
    """An account's access to one site. A superadmin needs no role."""

    site: Site
    user_id: int
    role: str | None
    is_superadmin: bool = False

    @property
    def rights(self) -> frozenset[Right]:
        if self.is_superadmin:
            return frozenset(Right)
        return RIGHTS[Role(self.role)] if self.role else frozenset()

    def may(self, right: Right) -> bool:
        return right in self.rights

    def _owns(self, entry: Entry) -> bool:
        # Pages have an author too, but belong to the editors.
        return isinstance(entry, Post) and entry.author_id == self.user_id

    def may_edit(self, entry: Entry) -> bool:
        if entry.site_id != self.site.pk:
            return False
        if self.may(Right.EDIT_OTHERS):
            return True

        # A contributor's post is out of their hands once an editor published it.
        right = Right.PUBLISH if entry.status == Entry.Status.PUBLISHED else Right.WRITE
        return self._owns(entry) and self.may(right)

    def may_publish(self, entry: Entry) -> bool:
        if entry.site_id != self.site.pk:
            return False
        return self.may(Right.EDIT_OTHERS) or (self._owns(entry) and self.may(Right.PUBLISH))

    def posts(self) -> EntryQuerySet:
        """The posts the studio shows: every one to editors, to others their own."""

        return self._shown(Post.objects.all())

    def pages(self) -> EntryQuerySet:
        return self._shown(Page.objects.all())

    def trashed(self, model: type[Entry]) -> EntryQuerySet:
        """The posts or pages in the trash that the studio shows."""

        return self._shown(model.everything.all().trashed())

    def _shown(self, found: EntryQuerySet) -> EntryQuerySet:
        found = found.filter(site=self.site)
        if self.may(Right.EDIT_OTHERS):
            return found
        return found.none() if found.model is Page else found.filter(author=self.user_id)

    def images(self) -> TrashQuerySet:
        """The images the account may use: every one to editors, to others their own uploads.

        Media is served without a sign-in, so an address reveals the image of a draft.
        """

        return self.images_with_trash().kept()

    def images_with_trash(self) -> TrashQuerySet:
        """The same and those in the trash, for what may bring one back."""

        images = Image.objects.filter(site=self.site)
        if self.may(Right.EDIT_OTHERS):
            return images
        return images.filter(uploaded_by=self.user_id)


def find_access(user: User, slug: str) -> Access | None:
    """The account's access to the site `slug`, or None for a site it may not see."""

    site = Site.objects.all().visible_to(user).filter(slug=slug).first()
    if site is None:
        return None

    membership = Membership.objects.filter(site=site, user=user).first()
    role = membership.role if membership else None
    return Access(site=site, user_id=user.pk, role=role, is_superadmin=user.is_superuser)


def site_view(right: Right | None = None) -> Callable:
    """Passes the Access to the site its URL names as `site`, and requires `right` on it.

    Without `right`, any role suffices. A site the account may not see answers like a missing one.
    """

    def decorator(view: Callable[..., HttpResponse]) -> Callable[..., HttpResponse]:
        @login_required
        @wraps(view)
        def wrapper(request: HttpRequest, *args, site: str, **kwargs) -> HttpResponse:
            access = find_access(cast(User, request.user), site)
            if access is None:
                raise Http404("No such site.")
            if right is not None and not access.may(right):
                raise PermissionDenied
            return view(request, access, *args, **kwargs)

        # A test looks for it on every URL that names a site.
        wrapper.checks_site = True  # ty: ignore[missing-attribute]
        return wrapper

    return decorator
