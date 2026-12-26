# SPDX-License-Identifier: AGPL-3.0-or-later
"""The frame around every page of the studio, including ithibati's account pages."""

from dataclasses import dataclass
from typing import cast

from django import template
from django.urls import reverse
from django.utils.translation import gettext as _

from chapisho.models import Mention, Site, User
from chapisho.rights import Access, Right, find_access
from chapisho.studio import last_site

register = template.Library()


@dataclass(frozen=True)
class NavigationItem:
    label: str
    icon: str
    url: str
    waiting: int = 0
    # The pages below it, while one of them is open.
    children: tuple[tuple[str, str], ...] = ()


def navigation(access: Access, path: str) -> list[NavigationItem]:
    """The pages of a site that the account may open. `path` is the open one."""

    pages = [
        (None, _("Overview"), "house", "site"),
        (Right.WRITE, _("Posts"), "square-pen", "posts"),
        (Right.EDIT_OTHERS, _("Pages"), "file", "pages"),
        (Right.EDIT_OTHERS, _("Tags"), "tag", "tags"),
        (Right.EDIT_OTHERS, _("Webmentions"), "messages-square", "mentions"),
        (Right.WRITE, _("Media"), "images", "media"),
        (Right.MANAGE_TEAM, _("Team"), "users", "team"),
        (Right.CHANGE_SITE, _("Settings"), "settings", "site_settings"),
    ]
    items = []
    for right, label, icon, name in pages:
        if right is None or access.may(right):
            extra = mention_pages(access.site, path) if name == "mentions" else {}
            url = reverse(name, args=[access.site.slug])
            items.append(NavigationItem(label, icon, url, **extra))
    return items


def mention_pages(site: Site, path: str) -> dict:
    children = tuple(
        (label, reverse(name, args=[site.slug]))
        for label, name in (
            (_("To check"), "mentions"),
            (_("Checked"), "decided_mentions"),
            (_("Blocked sites"), "blocked_hosts"),
        )
    )
    is_open = path in dict(children).values()
    waiting = Mention.objects.filter(site=site).waiting().count()
    return {"waiting": waiting, "children": children if is_open else ()}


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
        "navigation": navigation(access, request.path) if access else [],
    }
