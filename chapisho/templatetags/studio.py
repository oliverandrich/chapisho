# SPDX-License-Identifier: AGPL-3.0-or-later
"""The frame around every page of the studio, including ithibati's account pages."""

from dataclasses import dataclass
from typing import cast

from django import template
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import pgettext
from django_tasks_db.models import DBTaskResult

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
    # What `waiting` counts, for screen readers.
    counted: str = ""


@dataclass(frozen=True)
class NavigationGroup:
    # Empty for a page that stands alone.
    title: str
    items: list[NavigationItem]


def navigation(access: Access, path: str) -> list[NavigationGroup]:
    """The pages of a site that the account may open. `path` is the open one."""

    groups = [
        ("", [(None, _("Overview"), "house", "site")]),
        (
            pgettext("navigation", "Content"),
            [
                (Right.WRITE, _("Posts"), "square-pen", "posts"),
                (Right.EDIT_OTHERS, _("Pages"), "file", "pages"),
                (Right.WRITE, _("Media"), "images", "media"),
                (Right.EDIT_OTHERS, _("Tags"), "tag", "tags"),
                (Right.EDIT_OTHERS, pgettext("several", "Series"), "library", "series"),
            ],
        ),
        ("", [(Right.EDIT_OTHERS, _("Reactions"), "messages-square", "mentions")]),
        (
            pgettext("navigation", "Site administration"),
            [
                (Right.MANAGE_TEAM, _("Team"), "users", "team"),
                (Right.CHANGE_SITE, _("Settings"), "settings", "site_settings"),
            ],
        ),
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

    def item(label: str, icon: str, name: str) -> NavigationItem:
        children = tuple((title, address(child)) for title, child in below.get(name, ()))
        is_open = path in dict(children).values()
        waiting = 0
        if name == "mentions":
            waiting = Mention.objects.filter(site=access.site).waiting().count()
        return NavigationItem(
            label, icon, address(name), waiting, children if is_open else (), _("waiting")
        )

    found = []
    for title, pages in groups:
        items = [item(*page) for right, *page in pages if right is None or access.may(right)]
        if items:
            found.append(NavigationGroup(title, items))
    return found


def global_navigation(path: str) -> NavigationGroup:
    """What superadmins manage for all sites. See administration.py."""

    tasks = reverse("background_tasks")
    pages = ((_("Regular tasks"), tasks), (_("Failures"), reverse("task_failures")))
    is_open = path in dict(pages).values()
    failures = DBTaskResult.objects.all().failed().count()
    items = [
        NavigationItem(_("Accounts"), "contact-round", reverse("accounts")),
        NavigationItem(
            _("Background tasks"),
            "list-checks",
            tasks,
            failures,
            pages if is_open else (),
            pgettext("after a number", "failures"),
        ),
        NavigationItem(_("Themes"), "palette", reverse("theme_plugins")),
    ]
    return NavigationGroup(_("Global administration"), items)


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
    groups = navigation(access, path) if access else []
    if user.is_superuser:
        groups.append(global_navigation(path))
    return {
        "path": path,
        "site": access.site if access else None,
        "sites": Site.objects.all().visible_to(user),
        "navigation": groups,
    }
