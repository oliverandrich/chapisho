# SPDX-License-Identifier: AGPL-3.0-or-later
"""The services of the social media menu, with their icons.

The logos come from Simple Icons, vendored in vendor/simple_icons. The others come from Lucide.
"""

import re
from functools import cache
from pathlib import Path
from typing import NamedTuple
from urllib.parse import urlsplit

from django.utils.functional import Promise
from django.utils.translation import gettext_lazy as _
from django.utils.translation import pgettext_lazy
from lucide.templatetags.lucide import lucide
from markupsafe import Markup

from chapisho.content import host_name
from chapisho.hosts import covering_hosts

LOGOS = Path(__file__).parent / "vendor/simple_icons"
SIZE = 20


class Service(NamedTuple):
    label: str | Promise
    # A link to one of these hosts, or to a host below it, belongs to the service.
    hosts: tuple[str, ...] = ()
    # The icon of Lucide for a service without a logo.
    icon: str = ""
    # Whether its links lead to a person, which a theme marks with rel="me".
    is_profile: bool = True


SERVICES = {
    "mastodon": Service("Mastodon"),
    "bluesky": Service("Bluesky", ("bsky.app",)),
    "pixelfed": Service("Pixelfed", ("pixelfed.social", "pixelfed.de")),
    "peertube": Service("PeerTube", icon="circle-play"),
    "github": Service("GitHub", ("github.com",)),
    "gitlab": Service("GitLab", ("gitlab.com",)),
    "codeberg": Service("Codeberg", ("codeberg.org",)),
    "instagram": Service("Instagram", ("instagram.com",)),
    "threads": Service("Threads", ("threads.net", "threads.com")),
    "facebook": Service("Facebook", ("facebook.com",)),
    "x": Service("X", ("x.com", "twitter.com")),
    "youtube": Service("YouTube", ("youtube.com", "youtu.be")),
    "twitch": Service("Twitch", ("twitch.tv",)),
    "flickr": Service("Flickr", ("flickr.com",)),
    "linkedin": Service("LinkedIn", ("linkedin.com",), "briefcase-business"),
    "email": Service(pgettext_lazy("link", "Email"), icon="mail"),
    "feed": Service("RSS", icon="rss", is_profile=False),
    "website": Service(_("Website"), icon="globe"),
}

# They have addresses like those of Mastodon, which runs on any host.
OTHERS = {"medium.com", "substack.com", "tiktok.com"}


def service(name: str) -> Service:
    """The service of a stored link, also if a later version of Chapisho no longer knows it."""

    return SERVICES.get(name, SERVICES["website"])


def detect(url: str) -> str:
    """The service an address belongs to, or "website"."""

    parts = urlsplit(url)
    if parts.scheme == "mailto":
        return "email"
    if re.search(r"\.(xml|rss|atom)$", parts.path):
        return "feed"

    hosts = set(covering_hosts(host_name(url)))
    for name, each in SERVICES.items():
        if hosts.intersection(each.hosts):
            return name

    is_handle = re.fullmatch(r"/@[^/@]+(@[^/@]+)?/?", parts.path)
    return "mastodon" if is_handle and not hosts & OTHERS else "website"


def handle(url: str) -> str:
    """The name of a person on Mastodon, such as "@ada@chaos.social", or "" for another address."""

    # The page of somebody on another server names that server too.
    found = re.fullmatch(r"/(@\w[\w.-]*)(@[\w.-]+)?/?", urlsplit(url).path, re.ASCII)
    host = host_name(url)
    return f"{found[1]}{found[2] or f'@{host}'}" if found and host else ""


def account_url(handle: str) -> str:
    """The page of an account on Mastodon as its server writes it, since others compare it."""

    name, _at, host = handle.rpartition("@")
    return f"https://{host}/{name}"


def profile_url(typed: str) -> str:
    """The address of a profile that somebody names by its handle. Other text stays as it is."""

    if handle := re.fullmatch(r"@([\w.-]+)@([\w.-]+)", typed):
        return f"https://{handle[2]}/@{handle[1]}"

    # A handle at Bluesky is a domain.
    if handle := re.fullmatch(r"@((?:[\w-]+\.)+[\w-]+)", typed):
        return f"https://bsky.app/profile/{handle[1]}"
    return typed


def title(name: str, url: str) -> str:
    """What the icon means, in the active language. A website is called by its host."""

    return (host_name(url) if name == "website" else "") or str(service(name).label)


@cache
def icon(name: str) -> Markup:
    """The icon as SVG, in the color of the text around it."""

    if lucide_name := service(name).icon:
        return Markup(lucide(lucide_name, size=SIZE, aria_hidden="true"))

    path = (LOGOS / f"{name}.path").read_text("utf-8").strip()
    return Markup(
        '<svg width="{0}" height="{0}" viewBox="0 0 24 24" fill="currentColor"'
        ' aria-hidden="true"><path d="{1}"/></svg>'
    ).format(SIZE, path)
