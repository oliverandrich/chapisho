# SPDX-License-Identifier: AGPL-3.0-or-later
"""The password in front of a post or a whole blog. A signed cookie remembers who knows it."""

from datetime import timedelta
from ipaddress import IPv4Address, ip_address, ip_network
from typing import Any

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.http import HttpRequest, HttpResponse
from django.utils.crypto import salted_hmac

from chapisho.models import HourlyCount, Post, Site

LIFETIME = timedelta(days=30)
# Wrong ones from one address for one post or blog.
PER_HOUR = 5

# What has a password.
type Protected = Post | Site


def cookie_name(protected: Protected) -> str:
    return f"{protected._meta.model_name}-{protected.pk}"


def salt(protected: Protected) -> str:
    """Part of the signature, so a new password ends the cookies of the old one."""

    return f"chapisho.password.{cookie_name(protected)}.{protected.password}"


def is_known(request: HttpRequest, protected: Protected) -> bool:
    """Whether the reader entered the present password before."""

    known = request.get_signed_cookie(
        cookie_name(protected), default=None, salt=salt(protected), max_age=LIFETIME
    )
    return known is not None


def is_locked(request: HttpRequest, site: Site) -> bool:
    return site.password != "" and not is_known(request, site)


def remember(response: HttpResponse, protected: Protected) -> None:
    response.set_signed_cookie(
        cookie_name(protected),
        "known",
        salt=salt(protected),
        max_age=LIFETIME,
        secure=settings.SESSION_COOKIE_SECURE,
        httponly=True,
        samesite="Lax",
    )


def changed(present: str, details: dict[str, Any]) -> str:
    """The hash to store after somebody sent the fields of studio/_password.html.

    `present` is the stored one, which an empty field keeps.
    """

    if details["password"]:
        # The editor repeats a request without an answer, which must change nothing then.
        if present and check_password(details["password"], present):
            return present
        return make_password(details["password"])
    return "" if details["removes_password"] else present


def network_of(request: HttpRequest) -> str:
    """The address of the reader. With IPv6 a household has a whole network of them."""

    try:
        address = ip_address(request.META.get("REMOTE_ADDR", ""))
    except ValueError:
        # A server on a socket knows none.
        return ""

    if isinstance(address, IPv4Address):
        return str(address)
    # Such as ::ffff:192.0.2.7. All of these lie in one network.
    if address.ipv4_mapped:
        return str(address.ipv4_mapped)
    return str(ip_network((address, 64), strict=False))


def reader_key(request: HttpRequest) -> str:
    """Stands for the address of the reader in a HourlyCount, since the database holds none."""

    reader = salted_hmac("chapisho.password.reader", network_of(request), algorithm="sha256")
    return reader.hexdigest()[:32]


def problem_with(request: HttpRequest, protected: Protected) -> str:
    """The key of a text in the theme, or "" for the right password."""

    key = f"passwords of {cookie_name(protected)} from {reader_key(request)}"
    # Counted before the comparison, so attempts at the same time cannot exceed the limit.
    if not HourlyCount.admits(key, PER_HOUR):
        return "too_many_attempts"

    # The form of the studio removes these spaces too.
    if not check_password(request.POST.get("password", "").strip(), protected.password):
        return "wrong_password"

    # Many people may share an address, such as in an office.
    HourlyCount.take_back(key)
    return ""
