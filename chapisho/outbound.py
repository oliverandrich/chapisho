# SPDX-License-Identifier: AGPL-3.0-or-later
"""Requests to other servers, whose addresses may come from anybody.

Such an address must not reach the server's own network. Every host is resolved once, each
of its IP addresses is checked, and the connection goes to a checked one.
A redirect starts over with the same checks.
"""

import socket
import ssl
import time
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import dataclass
from email.message import Message
from http import HTTPStatus
from http.client import HTTPConnection, HTTPException, HTTPResponse, HTTPSConnection
from ipaddress import IPv4Address, IPv4Network, IPv6Address, IPv6Network, ip_address
from queue import Empty, Queue
from threading import Thread, Timer
from typing import Any
from urllib.parse import urlencode, urljoin, urlsplit

from django import db
from django.conf import settings
from django.utils.encoding import iri_to_uri

from chapisho import __version__
from chapisho.hosts import normalize_host

MAX_BYTES = 1024 * 1024
SECONDS = 10
REDIRECTS = 5
# Another port may belong to a service that only the server itself reaches.
PORTS = (80, 443)
USER_AGENT = f"Chapisho/{__version__.partition('+')[0]} (Webmention)"
# IPv6 addresses that contain an IPv4 address, for networks without IPv4.
NAT64 = IPv6Network("64:ff9b::/96")
# The former relays of 6to4, which Python counts as public.
RELAYS = IPv4Network("192.88.99.0/24")

# What a request raises: no connection, no HTTP, or an address that is not admitted.
FAILURES = (OSError, HTTPException, ValueError)


class RefusedError(ValueError):
    """The server must not visit this address."""


@dataclass(frozen=True)
class Answer:
    # After all redirects.
    url: str
    status: int
    headers: Message
    body: bytes


def is_public(address: IPv4Address | IPv6Address) -> bool:
    if isinstance(address, IPv6Address):
        if inner := address.ipv4_mapped or address.sixtofour:
            return is_public(inner)
        if address.teredo:
            return False
        if address in NAT64:
            return is_public(IPv4Address(int(address) & 0xFFFFFFFF))
        # Python counts some of these as global, such as fec0::1 and ::10.0.0.1.
        if address.is_site_local or address.is_reserved:
            return False
    elif address in RELAYS:
        return False
    return address.is_global and not address.is_multicast


def look_up(host: str, port: int, seconds: float) -> list[Any]:
    """socket.getaddrinfo() with a limit, which it does not offer itself."""

    answers: Queue[Any] = Queue()

    def ask() -> None:
        try:
            answers.put(socket.getaddrinfo(host, port, type=socket.SOCK_STREAM))
        except (OSError, ValueError) as error:
            answers.put(error)

    Thread(target=ask, daemon=True).start()
    try:
        answer = answers.get(timeout=seconds)
    except Empty:
        raise TimeoutError("The name server is too slow.") from None
    if isinstance(answer, Exception):
        raise answer
    return answer


def resolve(host: str, port: int, seconds: float) -> list[str]:
    """The IP addresses of `host`. Raises RefusedError if one of them is not public."""

    found = look_up(host, port, seconds)
    # An IPv6 address may name an interface behind a percent sign.
    addresses = [ip_address(str(entry[4][0]).partition("%")[0]) for entry in found]

    # Two blogs of a development server may mention each other.
    if settings.DEBUG and all(address.is_loopback for address in addresses):
        return [str(address) for address in addresses]
    if port not in PORTS or not all(is_public(address) for address in addresses):
        raise RefusedError(f"{host}:{port} is not public.")
    return [str(address) for address in addresses]


def connect(host: str, port: int, deadline: float) -> socket.socket:
    error: OSError = OSError(f"{host} has no address.")
    addresses = resolve(host, port, remaining(deadline))
    for number, address in enumerate(addresses):
        # A dead address, often of IPv6, leaves time for the others.
        seconds = remaining(deadline) / (len(addresses) - number)
        try:
            sock = socket.create_connection((address, port), timeout=seconds)
        except OSError as failure:
            error = failure
        else:
            sock.settimeout(remaining(deadline))
            return sock
    raise error


def remaining(deadline: float) -> float:
    seconds = deadline - time.monotonic()
    if seconds <= 0:
        raise TimeoutError("The server is too slow.")
    return seconds


class MissingError(OSError):
    """The server answered, but without what was asked for."""


def download(url: str, deadline: float, *, limit: int = MAX_BYTES) -> bytes:
    """The body behind `url`. Raises one of FAILURES, also for a redirect or an error."""

    answer = request(url, seconds=remaining(deadline), limit=limit, redirects=0)
    if answer.status != HTTPStatus.OK:
        raise MissingError(f"The server answered with {answer.status}.")
    return answer.body


def release_connection() -> None:
    """For a view that waits for another site.

    A slow page would keep the connection from other requests. The next query opens one.
    """

    if not db.connection.in_atomic_block:
        db.connection.close()


def request(
    url: str,
    *,
    data: Mapping[str, Any] | bytes | None = None,
    method: str = "",
    headers: Mapping[str, str] | None = None,
    token: str = "",
    accept: str = "*/*",
    seconds: float = SECONDS,
    limit: int = MAX_BYTES,
    redirects: int = REDIRECTS,
    is_cut: bool = False,
) -> Answer:
    """GET `url`, or POST `data` to it, or use another `method`. Raises one of FAILURES.

    `data` holds the fields of a form, or bytes whose type stands in the `headers`.

    An answer longer than `limit` raises OSError, or is cut off there with `is_cut`.
    A `token` proves who asks. It never follows a redirect, which may lead to another server.
    """

    headers = {"Accept": accept, **(headers or {})}
    if token:
        redirects = 0
        headers["Authorization"] = f"Bearer {token}"
    deadline = time.monotonic() + seconds
    for _attempt in range(redirects + 1):
        answer = visit(url, data, method, headers, deadline, limit, is_cut=is_cut)
        target = answer.headers.get("Location")
        # 303 asks for a GET, which would deliver no data.
        moved = {301, 302, 307, 308} if data is not None else {301, 302, 303, 307, 308}
        if answer.status not in moved or not target:
            return answer
        url = urljoin(url, as_utf8(target))

    if redirects:
        raise OSError("Too many redirects.")
    return answer


def as_utf8(header: str) -> str:
    """http.client reads headers as Latin-1, but browsers read an address there as UTF-8."""

    try:
        return header.encode("latin-1").decode()
    except UnicodeError:
        return header


def visit(
    url: str,
    data: Mapping[str, Any] | bytes | None,
    method: str,
    headers: Mapping[str, str],
    deadline: float,
    limit: int,
    *,
    is_cut: bool,
) -> Answer:
    parts = urlsplit(url.strip())
    if parts.scheme not in {"http", "https"} or not parts.hostname or "@" in parts.netloc:
        raise RefusedError("This is no address of a web page.")

    is_secure = parts.scheme == "https"
    host = parts.hostname if ":" in parts.hostname else normalize_host(parts.hostname)
    port = parts.port or (443 if is_secure else 80)
    # Without the fragment, which is no part of a request.
    path = iri_to_uri(f"{parts.path or '/'}{f'?{parts.query}' if parts.query else ''}")

    sock = connect(host, port, deadline)
    # Each read has a timeout of its own, so a server that sends one byte at a time needs a limit.
    timer = Timer(remaining(deadline), stop, [sock])
    timer.daemon = True
    timer.start()
    try:
        if is_secure:
            context = ssl.create_default_context()
            # The timer has to know the new socket before a slow handshake begins.
            sock = context.wrap_socket(sock, server_hostname=host, do_handshake_on_connect=False)
            timer.args = [sock]
            sock.settimeout(remaining(deadline))
            sock.do_handshake()
        # Both classes would open a connection of their own. This one is checked.
        kind = HTTPSConnection if is_secure else HTTPConnection
        connection = kind(host, port)
        connection.sock = sock

        headers = {"User-Agent": USER_AGENT, "Connection": "close", **headers}
        if data is None:
            connection.request(method or "GET", path, headers=headers)
        else:
            if not isinstance(data, bytes):
                headers["Content-Type"] = "application/x-www-form-urlencoded"
                # A list stands for a field that occurs several times.
                data = urlencode(data, doseq=True).encode()
            connection.request(method or "POST", path, data, headers)

        with connection.getresponse() as response:
            body = read(response, limit, is_cut=is_cut)
        # The timer ends a connection as if the answer were complete.
        remaining(deadline)
        return Answer(url, response.status, response.headers, body)
    except FAILURES:
        remaining(deadline)
        raise
    finally:
        timer.cancel()
        sock.close()


def stop(sock: socket.socket) -> None:
    with suppress(OSError):
        sock.shutdown(socket.SHUT_RDWR)


def read(response: HTTPResponse, limit: int, *, is_cut: bool) -> bytes:
    body = response.read(limit + 1)
    if len(body) > limit and is_cut:
        return body[:limit]
    if len(body) > limit:
        raise OSError("The answer is too long.")
    # What is missing of the announced length. read() with a limit does not complain.
    if response.length:
        raise OSError("The answer broke off.")
    return body
