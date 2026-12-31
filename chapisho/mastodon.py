# SPDX-License-Identifier: AGPL-3.0-or-later
"""The account on Mastodon that belongs to a blog.

Everybody may run a server, so each request goes through outbound.request(). The clients for
Mastodon on PyPI open connections of their own, which could reach the server's own network.
See https://docs.joinmastodon.org/client/authorized/ for the steps of the connection.
"""

import json
import re
import secrets
from base64 import urlsafe_b64encode
from contextlib import suppress
from hashlib import sha256
from http import HTTPStatus
from typing import Any
from urllib.parse import urlencode

from django.conf import settings
from django.http import HttpRequest
from django.urls import reverse
from django.utils import timezone

from chapisho import content, encryption, outbound
from chapisho.hosts import covering_hosts
from chapisho.models import MastodonAccount, MastodonStatus, Site
from chapisho.rights import Access
from chapisho.social_posts import safe_address

# Who the account is, the reactions to its posts, and posts of its own with images.
# The search finds the post of another server that a post answers.
SCOPES = (
    "read:accounts read:notifications read:search read:statuses write:media write:statuses push"
)
SESSION_KEY = "mastodon"
# The last two concern an image that the server still works on.
DONE = {HTTPStatus.OK, HTTPStatus.ACCEPTED, HTTPStatus.PARTIAL_CONTENT}
USERNAME = re.compile(r"\w(?:[\w.-]{0,253}\w)?", re.ASCII)


class MastodonError(Exception):
    """The server did not answer, or not as Mastodon does. `status` is 0 without an answer."""

    def __init__(self, message: str, status: int = 0) -> None:
        super().__init__(message)
        self.status = status


def call(
    server: str,
    path: str,
    data: dict[str, Any] | bytes | None = None,
    *,
    token: str = "",
    shape: type = dict,
    **options: Any,
) -> Any:
    """The answer of the API, which has to be of the type `shape`.

    Without `data` it is a GET. `options` go to outbound.request().
    """

    outbound.release_connection()
    url = f"https://{server}{path}"
    try:
        # A redirect could take the secrets to another server.
        answer = outbound.request(
            url, data=data, token=token, accept="application/json", redirects=0, **options
        )
        if answer.status not in DONE:
            raise MastodonError(f"{path} answered {answer.status}.", answer.status)
        found = json.loads(answer.body)
    # Python raises the last one for arrays inside arrays without end.
    except (*outbound.FAILURES, RecursionError) as error:
        raise MastodonError(str(error)) from error

    if not isinstance(found, shape):
        raise MastodonError(f"{path} answered with something else.")
    return found


def text_of(answer: dict[str, Any], name: str) -> str:
    value = answer.get(name)
    if not isinstance(value, str) or not value or content.UNSTORABLE.search(value):
        raise MastodonError(f"The answer has no {name}.")
    return value


def callback_url(access: Access) -> str:
    return settings.SITE_URL + reverse("mastodon_callback", args=[access.site.slug])


def begin(request: HttpRequest, access: Access, server: str) -> str:
    """Register Chapisho at the server. Returns its page where somebody allows the access.

    Each connection registers anew, since servers delete the apps that nobody uses.
    """

    back = callback_url(access)
    data = {
        "client_name": "Chapisho",
        "redirect_uris": back,
        "scopes": SCOPES,
        "website": settings.SITE_URL,
    }
    app = call(server, "/api/v1/apps", data)
    client_id, client_secret = text_of(app, "client_id"), text_of(app, "client_secret")

    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
    request.session[SESSION_KEY] = {
        "site": access.site.pk,
        "server": server,
        "client_id": client_id,
        "client_secret": encryption.encrypt(client_secret),
        "state": state,
        "verifier": verifier,
    }
    # Servers before Mastodon 4.3 ignore the challenge.
    challenge = urlsafe_b64encode(sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    query = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": back,
        "scope": SCOPES,
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    return f"https://{server}/oauth/authorize?{urlencode(query)}"


def complete(access: Access, begun: dict[str, str], code: str) -> None:
    """Exchange the code for the access, and store the account."""

    server = begun["server"]
    client_secret = encryption.decrypt(begun["client_secret"])
    if client_secret is None:
        raise MastodonError("The secret key has changed.")

    data = {
        "grant_type": "authorization_code",
        "code": code,
        "client_id": begun["client_id"],
        "client_secret": client_secret,
        "redirect_uri": callback_url(access),
        "code_verifier": begun["verifier"],
    }
    token = text_of(call(server, "/oauth/token", data), "access_token")
    fields = {
        "server": server,
        "client_id": begun["client_id"],
        "client_secret": begun["client_secret"],
        "token": encryption.encrypt(token),
    }
    try:
        fields |= read_account(server, token)
    except MastodonError:
        end_access(MastodonAccount(**fields))
        raise

    replace_account(access.site, fields)


def replace_account(site: Site, fields: dict[str, str]) -> None:
    """Store the account. Another tab may have connected one since."""

    former = MastodonAccount.objects.filter(site=site).first()
    values: dict[str, Any] = fields | {"is_refused": False}
    names = ("server", "username")
    if former and any(getattr(former, name) != fields[name] for name in names):
        # The numbers of notifications belong to the account.
        values["notified_id"] = ""
    account, _is_new = MastodonAccount.objects.update_or_create(site=site, defaults=values)
    if former:
        end_access(former)
    resume(account)


def resume(account: MastodonAccount) -> None:
    """Send again what the former access of the same account did not admit."""

    lost = MastodonStatus.objects.filter(
        site=account.site_id,
        server=account.server,
        username=account.username,
        problem=MastodonStatus.Problem.ACCESS,
    )
    # The server forgets images that no status shows for a day.
    lost.filter(status_id="").update(media={})
    lost.update(problem="", due_at=timezone.now(), tries=0)


def read_account(server: str, token: str) -> dict[str, str]:
    found = call(server, "/api/v1/accounts/verify_credentials", token=token)
    username = text_of(found, "username")
    if not USERNAME.fullmatch(username):
        raise MastodonError("The account has no usable name.")

    address = found.get("url")
    url = safe_address(address) if isinstance(address, str) else ""
    return {"username": username, "url": url or f"https://{server}/@{username}"}


def allows_credit(account: MastodonAccount, domain: str) -> bool:
    """Whether the server names the account below links to this domain."""

    token = encryption.decrypt(account.token)
    if token is None:
        return False
    try:
        found = call(account.server, "/api/v1/accounts/verify_credentials", token=token)
    except MastodonError:
        return False

    # Mastodon has the list since version 4.4. It counts everything below a domain too.
    source = found.get("source")
    allowed = source.get("attribution_domains") if isinstance(source, dict) else None
    # The first one is the domain with "www.", which Mastodon does not add.
    _www, *hosts = covering_hosts(domain)
    return isinstance(allowed, list) and any(host in allowed for host in hosts)


def verification_url(server: str) -> str:
    """The page of Mastodon where somebody allows the domains."""

    return f"https://{server}/settings/verification"


def end_access(account: MastodonAccount) -> None:
    """Revoke an access that nobody uses any more. Nobody waits for the answer of the server."""

    with suppress(MastodonError):
        revoke(account)


def revoke(account: MastodonAccount) -> None:
    client_secret, token = map(encryption.decrypt, (account.client_secret, account.token))
    if client_secret is None or token is None:
        raise MastodonError("The secret key has changed.")

    data = {"client_id": account.client_id, "client_secret": client_secret, "token": token}
    call(account.server, "/oauth/revoke", data)
