# SPDX-License-Identifier: AGPL-3.0-or-later
"""Addresses from strangers lead to public servers only, and none holds the worker for long."""

import socket
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import ip_address
from threading import Thread
from typing import cast
from unittest import mock

from django.test import SimpleTestCase, override_settings

from chapisho import outbound


class IsPublicTest(SimpleTestCase):
    def test_addresses_of_the_own_network(self):
        for address in (
            "127.0.0.1",
            "0.0.0.0",  # noqa: S104
            "10.1.2.3",
            "172.16.0.1",
            "192.168.1.1",
            "169.254.169.254",
            "100.64.0.1",
            "192.0.2.1",
            "192.88.99.1",
            "224.0.0.1",
            "255.255.255.255",
            "::",
            "::1",
            "fe80::1",
            "fd00::1",
            "ff02::1",
            "fec0::1",
            # IPv4 addresses inside IPv6 ones.
            "::ffff:127.0.0.1",
            "::ffff:10.0.0.1",
            "::10.0.0.1",
            "::ffff:0:127.0.0.1",
            "2002:7f00:1::",
            "64:ff9b::a00:1",
            "2001:0:4136:e378:8000:63bf:3fff:fdd2",
        ):
            with self.subTest(address):
                self.assertFalse(outbound.is_public(ip_address(address)))

    def test_addresses_of_the_internet(self):
        for address in ("93.184.215.14", "2606:2800:21f:cb07::1", "64:ff9b::5db8:d70e"):
            with self.subTest(address):
                self.assertTrue(outbound.is_public(ip_address(address)))


class RefusedTest(SimpleTestCase):
    def refused(self, url: str) -> None:
        with (
            mock.patch.object(socket, "create_connection") as connect,
            self.assertRaises(outbound.FAILURES),
        ):
            outbound.request(url)
        connect.assert_not_called()

    def test_other_schemes_accounts_and_nonsense(self):
        for url in (
            "",
            "file:///etc/passwd",
            "ftp://93.184.215.14/",
            "//93.184.215.14/",
            "http://",
            "http://user:password@93.184.215.14/",
            "http://93.184.215.14:99999/",
            "http://[::1/",
        ):
            with self.subTest(url):
                self.refused(url)

    def test_own_network_in_every_spelling(self):
        for host in ("127.0.0.1", "2130706433", "0x7f.1", "[::1]", "localhost", "[::ffff:7f00:1]"):
            with self.subTest(host):
                self.refused(f"http://{host}/")

    def test_a_port_of_another_service(self):
        self.refused("http://93.184.215.14:5432/")

    def test_one_private_address_among_several(self):
        found = [(0, 0, 0, "", (each, 80)) for each in ("93.184.215.14", "10.0.0.1")]
        with mock.patch.object(socket, "getaddrinfo", return_value=found):
            self.refused("http://a.example/")

    def test_a_name_server_that_does_not_answer(self):
        def wait(*args: object, **kwargs: object) -> None:
            time.sleep(1)

        start = time.monotonic()
        with (
            mock.patch.object(socket, "getaddrinfo", wait),
            self.assertRaises(TimeoutError),
        ):
            outbound.request("http://a.example/", seconds=0.1)
        self.assertLess(time.monotonic() - start, 0.8)

    def test_a_dead_address_leaves_time_for_the_next(self):
        tried = []

        def connect(address: tuple[str, int], timeout: float) -> mock.Mock:
            tried.append((address[0], timeout))
            if len(tried) == 1:
                raise TimeoutError
            return mock.Mock()

        with (
            # The address that works has the full time for its answer.
            mock.patch.object(outbound, "resolve", return_value=["2606:2800::1", "93.184.215.14"]),
            mock.patch.object(socket, "create_connection", connect),
        ):
            sock = outbound.connect("a.example", 80, time.monotonic() + 10)
        self.assertEqual(
            [address for address, _timeout in tried], ["2606:2800::1", "93.184.215.14"]
        )
        self.assertLess(tried[0][1], 6)
        self.assertGreater(cast(mock.Mock, sock).settimeout.call_args.args[0], 9)

    @override_settings(DEBUG=True)
    def test_development_admits_its_own_computer_alone(self):
        self.assertEqual(outbound.resolve("127.0.0.1", 8000, 5), ["127.0.0.1"])
        with self.assertRaises(outbound.RefusedError):
            outbound.resolve("10.0.0.1", 80, 5)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        pass

    def do_GET(self) -> None:
        if self.path.startswith("/to?"):
            self.send_response(302)
            self.send_header("Location", self.path.removeprefix("/to?"))
            self.end_headers()
        elif self.path == "/to-size":
            self.send_response(302)
            # http.server and http.client read headers as Latin-1. The bytes are UTF-8.
            self.send_header("Location", "/größe".encode().decode("latin-1"))
            self.end_headers()
        elif self.path == "/broken":
            self.send_response(200)
            self.send_header("Content-Length", "100")
            self.end_headers()
            self.wfile.write(b"abc")
        elif self.path == "/slow":
            self.send_response(200)
            self.end_headers()
            for _ in range(100):
                self.wfile.write(b"x")
                time.sleep(0.05)
        elif self.path == "/slow-header":
            for _ in range(100):
                self.wfile.write(b"x")
                time.sleep(0.05)
        else:
            body = b"x" * 2000 if self.path == "/long" else self.path.encode()
            self.send_response(404 if self.path == "/missing" else 200)
            self.send_header("X-Method", self.command)
            self.send_header("X-Agent", self.headers["User-Agent"])
            self.send_header("X-Host", self.headers["Host"])
            self.send_header("X-Authorization", self.headers["Authorization"] or "")
            self.end_headers()
            self.wfile.write(body)

    def do_PUT(self) -> None:
        self.do_POST()

    def do_DELETE(self) -> None:
        self.do_GET()

    def do_POST(self) -> None:
        body = self.rfile.read(int(self.headers["Content-Length"]))
        self.send_response({"/moved": 308, "/done": 303}.get(self.path, 202))
        self.send_header("Location", "/elsewhere")
        self.send_header("X-Method", self.command)
        self.send_header("X-Key", self.headers["Idempotency-Key"] or "")
        self.end_headers()
        self.wfile.write(self.headers["Content-Type"].encode() + b" " + body)


class Server(ThreadingHTTPServer):
    def handle_error(self, request: object, client_address: object) -> None:
        # The client leaves a slow answer.
        pass


class RequestTest(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        server = Server(("127.0.0.1", 0), Handler)
        cls.addClassCleanup(server.server_close)
        cls.addClassCleanup(server.shutdown)
        Thread(target=server.serve_forever, daemon=True).start()
        cls.port = server.server_address[1]

    def setUp(self):
        real = outbound.resolve

        def resolve(host: str, port: int, seconds: float) -> list[str]:
            return ["127.0.0.1"] if host.endswith(".example") else real(host, port, seconds)

        patch = mock.patch.object(outbound, "resolve", resolve)
        patch.start()
        self.addCleanup(patch.stop)

    def url(self, path: str) -> str:
        return f"http://a.example:{self.port}{path}"

    def test_a_page(self):
        answer = outbound.request(self.url("/größe?a=ü&b=1#part"))
        self.assertEqual((answer.status, answer.body), (200, b"/gr%C3%B6%C3%9Fe?a=%C3%BC&b=1"))
        self.assertIn("Webmention", answer.headers["X-Agent"])
        self.assertEqual(answer.headers["X-Host"], f"a.example:{self.port}")
        self.assertEqual(outbound.request(self.url("/missing")).status, 404)

    def test_a_redirect_leads_to_its_target(self):
        answer = outbound.request(self.url("/to?/to?/end"))
        self.assertEqual((answer.url, answer.body), (self.url("/end"), b"/end"))
        self.assertEqual(outbound.request(self.url("/to?/end"), redirects=0).status, 302)

    def test_names_and_paths_in_other_alphabets(self):
        answer = outbound.request(f"http://münchen.example:{self.port}/")
        self.assertEqual(answer.headers["X-Host"], f"xn--mnchen-3ya.example:{self.port}")
        self.assertEqual(outbound.request(self.url("/to-size")).body, b"/gr%C3%B6%C3%9Fe")

    def test_a_connection_that_breaks_off(self):
        # A link behind the end would seem to be missing.
        with self.assertRaises(outbound.FAILURES):
            outbound.request(self.url("/broken"))

    def test_other_methods_and_bodies(self):
        self.assertEqual(
            outbound.request(self.url("/a"), method="DELETE").headers["X-Method"], "DELETE"
        )
        answer = outbound.request(
            self.url("/a"),
            data={"ids[]": ["1", "2"]},
            method="PUT",
            headers={"Idempotency-Key": "abc"},
        )
        self.assertEqual((answer.headers["X-Method"], answer.headers["X-Key"]), ("PUT", "abc"))
        self.assertTrue(answer.body.endswith(b" ids%5B%5D=1&ids%5B%5D=2"))
        answer = outbound.request(
            self.url("/a"), data=b"\x00\xff", headers={"Content-Type": "image/png"}
        )
        self.assertEqual(answer.body, b"image/png \x00\xff")

    def test_a_token_goes_to_no_other_address(self):
        answer = outbound.request(self.url("/page"), token="abc")  # noqa: S106
        self.assertEqual(answer.headers["X-Authorization"], "Bearer abc")
        self.assertEqual(outbound.request(self.url("/page")).headers["X-Authorization"], "")

        answer = outbound.request(self.url("/to?/end"), token="abc")  # noqa: S106
        self.assertEqual((answer.status, answer.url), (302, self.url("/to?/end")))

    def test_no_redirect_reaches_the_own_network(self):
        for target in (f"http://127.0.0.1:{self.port}/", "file:///etc/passwd"):
            with self.subTest(target), self.assertRaises(outbound.RefusedError):
                outbound.request(self.url(f"/to?{target}"))

    def test_endless_redirects_end(self):
        with self.assertRaises(OSError):
            outbound.request(self.url("/to?" * 7 + "/end"))

    def test_a_long_answer_is_refused(self):
        self.assertEqual(len(outbound.request(self.url("/long"), limit=2000).body), 2000)
        with self.assertRaises(OSError):
            outbound.request(self.url("/long"), limit=1999)
        answer = outbound.request(self.url("/long"), limit=1999, is_cut=True)
        self.assertEqual(len(answer.body), 1999)
        with self.assertRaises(OSError):
            outbound.request(self.url("/broken"), is_cut=True)

    def test_a_slow_server_does_not_hold_the_worker(self):
        for path in ("/slow", "/slow-header"):
            with self.subTest(path):
                start = time.monotonic()
                with self.assertRaises(TimeoutError):
                    outbound.request(self.url(path), seconds=0.3)
                self.assertLess(time.monotonic() - start, 1.5)

    def test_a_form(self):
        answer = outbound.request(self.url("/form"), data={"source": "http://b.example/ü"})
        kind, body = answer.body.decode().split()
        self.assertEqual(kind, "application/x-www-form-urlencoded")
        self.assertEqual((answer.status, body), (202, "source=http%3A%2F%2Fb.example%2F%C3%BC"))

    def test_a_form_at_a_new_address(self):
        answer = outbound.request(self.url("/moved"), data={"a": "b"})
        self.assertEqual((answer.status, answer.url), (202, self.url("/elsewhere")))
        self.assertTrue(answer.body.endswith(b" a=b"))
        # This status tells to open the address without the form.
        answer = outbound.request(self.url("/done"), data={"a": "b"})
        self.assertEqual((answer.status, answer.url), (303, self.url("/done")))

    def test_a_slow_handshake_does_not_outlive_the_limit(self):
        listener = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(listener.close)
        url = f"https://a.example:{listener.getsockname()[1]}/"

        # It takes the connection and never answers.
        start = time.monotonic()
        with self.assertRaises(TimeoutError):
            outbound.request(url, seconds=0.3)
        self.assertLess(time.monotonic() - start, 1.5)
