# SPDX-License-Identifier: AGPL-3.0-or-later
"""The frame around every page of the studio, including ithibati's account pages."""

from dataclasses import dataclass
from typing import cast

from django import template
from django.urls import reverse
from django.utils.translation import gettext as _

from chapisho.models import Site, User
from chapisho.rights import Access, Right, find_access
from chapisho.studio import last_site

register = template.Library()


@dataclass(frozen=True)
class NavigationItem:
    label: str
    icon: str
    url: str


def navigation(access: Access) -> list[NavigationItem]:
    """The pages of a site that the account may open."""

    pages = [
        (None, _("Overview"), "home", "site"),
        (Right.WRITE, _("Posts"), "pencil-square", "posts"),
        (Right.EDIT_OTHERS, _("Pages"), "document-text", "pages"),
        (Right.EDIT_OTHERS, _("Tags"), "tag", "tags"),
        (Right.EDIT_OTHERS, _("Webmentions"), "chat-bubble-left-right", "mentions"),
        (Right.WRITE, _("Media"), "photo", "media"),
        (Right.MANAGE_TEAM, _("Team"), "users", "team"),
        (Right.CHANGE_SITE, _("Settings"), "cog-6-tooth", "site_settings"),
    ]
    return [
        NavigationItem(label, icon, reverse(name, args=[access.site.slug]))
        for right, label, icon, name in pages
        if right is None or access.may(right)
    ]


@register.simple_tag(takes_context=True)
def studio_frame(context) -> dict:
    """The site, the sites to switch to and the navigation.

    A page about no site, such as the passkeys, shows the site used last.
    """

    request = context["request"]
    user = cast(User, request.user)
    access = context.get("access")
    if access is None and (site := last_site(request)):
        access = find_access(user, site.slug)

    return {
        "site": access.site if access else None,
        "sites": Site.objects.all().visible_to(user),
        "navigation": navigation(access) if access else [],
    }
