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
    below = {
        "mentions": [
            (_("To check"), "mentions"),
            (_("Checked"), "decided_mentions"),
            (_("Blocked sites"), "blocked_hosts"),
        ],
        "site_settings": [
            (_("General"), "site_settings"),
            (_("Writing"), "writing_settings"),
            (_("Look"), "look_settings"),
            (_("Preview images"), "card_settings"),
            (_("Menus"), "menu_settings"),
            (_("Access"), "access_settings"),
            (_("AI bots"), "ai_settings"),
            ("Mastodon", "mastodon_settings"),
            (_("Domains"), "domain_settings"),
        ],
    }

    def address(name: str) -> str:
        return reverse(name, args=[access.site.slug])

    items = []
    for right, label, icon, name in pages:
        if right is None or access.may(right):
            children = tuple((title, address(child)) for title, child in below.get(name, ()))
            is_open = path in dict(children).values()
            waiting = 0
            if name == "mentions":
                waiting = Mention.objects.filter(site=access.site).waiting().count()
            items.append(
                NavigationItem(label, icon, address(name), waiting, children if is_open else ())
            )
    return items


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

    # A refused form answers from an address of its own, which the navigation does not know.
    path = context.get("open_page", request.path)
    return {
        "path": path,
        "site": access.site if access else None,
        "sites": Site.objects.all().visible_to(user),
        "navigation": navigation(access, path) if access else [],
    }
