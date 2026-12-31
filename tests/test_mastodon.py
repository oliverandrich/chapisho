# SPDX-License-Identifier: AGPL-3.0-or-later
"""The connection of a blog to an account on Mastodon, against a server that a test plays."""

import json
import time
from base64 import urlsafe_b64encode
from email.message import Message
from hashlib import sha256
from typing import Any
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from django.conf import settings
from django.test import SimpleTestCase, override_settings
from django.urls import reverse
from django.utils.html import escape
from ithibati.testing import sign_in_confirmed
from model_bakery import baker

from chapisho import encryption, outbound
from chapisho.forms import MastodonForm
from chapisho.models import MastodonAccount, Membership, Site, User
from chapisho.outbound import Answer
from tests.test_studio import StudioCase

HOST = "social.example"
# Python refuses the first one with a RecursionError. The second holds half a character.
DEEP = (200, b"[" * 200_000)
LONE = (200, b'{"client_id": "a", "client_secret": "\\ud800"}')
TOKEN = "token-of-ada"  # noqa: S105


class Mastodon:
    """Answers as the server does, and keeps what it was asked."""

    def __init__(self, host: str = HOST):
        self.host = host
        self.requests: list[tuple[str, dict[str, str], str]] = []
        self.answers: dict[str, tuple[int, Any]] = {
            "/api/v1/apps": (200, {"client_id": "app-1", "client_secret": "secret-1"}),
            "/oauth/token": (200, {"access_token": TOKEN, "token_type": "Bearer"}),
            "/api/v1/accounts/verify_credentials": (
                200,
                {"id": "7", "username": "ada", "url": f"https://{host}/@ada"},
            ),
            "/oauth/revoke": (200, {}),
        }

    def request(self, url: str, *, data: Any = None, token: str = "", **_options: Any) -> Answer:
        parts = urlsplit(url)
        assert (parts.scheme, parts.netloc) == ("https", self.host), url
        self.requests.append((parts.path, dict(data or {}), token))
        status, body = self.answers[parts.path]
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        return Answer(url, status, Message(), raw)

    def asked(self, path: str) -> tuple[dict[str, str], str]:
        return next((data, token) for each, data, token in self.requests if each == path)


class ConnectionCase(StudioCase):
    def setUp(self):
        super().setUp()
        self.server = Mastodon()
        self.enterContext(mock.patch.object(outbound, "request", self.server.request))
        self.page = reverse("mastodon_settings", args=["ada"])
        self.back = reverse("mastodon_callback", args=["ada"])

    def start(self, server: str = HOST) -> dict[str, str]:
        """What the address of the server's page asks for."""

        response = self.client.post(self.page, {"server": server}, headers={"HX-Request": "true"})
        address = urlsplit(response["HX-Redirect"])
        self.assertEqual(address.netloc + address.path, f"{HOST}/oauth/authorize")
        return {name: values[0] for name, values in parse_qs(address.query).items()}

    def connect(self) -> MastodonAccount:
        state = self.start()["state"]
        self.client.get(self.back, {"code": "code-1", "state": state})
        return MastodonAccount.objects.get(site=self.ada)


class CreditTest(ConnectionCase):
    """Whether Mastodon may name the account below links to the blog."""

    def setUp(self):
        super().setUp()
        self.connect()
        self.address = reverse("mastodon_credit", args=["ada"])
        self.host = "blog.ada.example"
        self.ada.domains.all().delete()
        self.ada.domains.create(host=self.host, is_primary=True)

    def allow(self, domains: Any) -> None:
        found = {"username": "ada", "source": {"attribution_domains": domains}}
        self.server.answers["/api/v1/accounts/verify_credentials"] = (200, found)

    def test_the_page_tells_what_to_do(self):
        self.server.requests.clear()
        response = self.client.get(self.page)
        self.assertContains(response, f"https://{HOST}/settings/verification")
        self.assertContains(response, self.host)
        self.assertContains(response, f'hx-get="{self.address}"')
        # The page does not wait for the server.
        self.assertEqual(self.server.requests, [])

        self.ada.domains.all().delete()
        self.assertNotContains(self.client.get(self.page), "settings/verification")
        self.assertEqual(self.client.get(self.address).status_code, 404)

    def test_an_account_that_allows_the_domain(self):
        for domains, is_allowed in (
            ([self.host], True),
            # Mastodon counts everything below a domain.
            (["other.example", "ada.example"], True),
            ([], False),
            (["b.ada.example", "da.example", f"www.{self.host}"], False),
            ([None, 7], False),
            ("ada.example", False),
        ):
            with self.subTest(domains=domains):
                self.allow(domains)
                response = self.client.get(self.address)
                self.assertEqual("settings/verification" not in response.text, is_allowed)
                self.assertContains(response, self.host)
        self.assertEqual(self.server.requests[-1][2], TOKEN)

    def test_a_server_that_tells_nothing(self):
        for answer in ((500, b""), (401, {}), (200, {}), (200, {"source": []})):
            with self.subTest(answer=answer):
                self.server.answers["/api/v1/accounts/verify_credentials"] = answer
                self.assertContains(self.client.get(self.address), "settings/verification")

    def test_only_with_an_account_and_the_right(self):
        MastodonAccount.objects.all().delete()
        self.assertEqual(self.client.get(self.address).status_code, 404)
        Membership.objects.update(role="editor")
        self.assertEqual(self.client.get(self.address).status_code, 403)


class ConnectTest(ConnectionCase):
    def test_the_way_to_the_server_and_back(self):
        asked = self.start()
        app, _token = self.server.asked("/api/v1/apps")
        back = settings.SITE_URL + self.back
        self.assertEqual(app["redirect_uris"], back)
        read = {"read:accounts", "read:notifications", "read:search", "read:statuses"}
        scopes = read | {"push", "write:media", "write:statuses"}
        self.assertEqual(set(app["scopes"].split()), scopes)
        self.assertEqual(asked["redirect_uri"], back)
        self.assertEqual(asked["client_id"], "app-1")
        self.assertEqual(asked["scope"], app["scopes"])

        response = self.client.get(
            self.back, {"code": "code-1", "state": asked["state"]}, follow=True
        )
        self.assertRedirects(response, self.page)
        self.assertContains(response, "@ada@social.example")
        sent, _token = self.server.asked("/oauth/token")
        self.assertEqual((sent["code"], sent["client_secret"]), ("code-1", "secret-1"))
        # The server compares the verifier with the challenge of the first step.
        digest = urlsafe_b64encode(sha256(sent["code_verifier"].encode()).digest())
        self.assertEqual(digest.rstrip(b"=").decode(), asked["code_challenge"])
        self.assertEqual(asked["code_challenge_method"], "S256")

        account = MastodonAccount.objects.get(site=self.ada)
        self.assertEqual((account.server, account.username), (HOST, "ada"))
        self.assertEqual(encryption.decrypt(account.token), TOKEN)

    def test_neither_the_database_nor_the_page_shows_the_secrets(self):
        account = self.connect()
        for value in (account.token, account.client_secret):
            self.assertNotIn(TOKEN, value)
            self.assertNotIn("secret-1", value)
        self.assertNotContains(self.client.get(self.page), TOKEN)

    def test_the_session_holds_no_secret_in_plain_text(self):
        self.start()
        self.assertNotIn("secret-1", json.dumps(dict(self.client.session)))

    def test_an_answer_that_nobody_asked_for(self):
        for given in ("", "wrong", "ä"):
            with self.subTest(given):
                self.start()
                response = self.client.get(self.back, {"code": "x", "state": given}, follow=True)
                self.assertContains(response, "Please connect the account again.")
        response = self.client.get(self.back, {"code": "x", "state": "y"}, follow=True)
        self.assertContains(response, "Please connect the account again.")
        self.assertFalse(MastodonAccount.objects.exists())

    def test_an_answer_counts_once_and_for_its_site_alone(self):
        Membership.objects.filter(user=self.member).update(role="admin")
        state = self.start()["state"]
        self.client.get(reverse("mastodon_callback", args=["bob"]), {"code": "x", "state": state})
        self.assertFalse(MastodonAccount.objects.exists())
        self.client.get(self.back, {"code": "x", "state": state})
        self.assertFalse(MastodonAccount.objects.exists())

    def test_somebody_refuses_the_access(self):
        state = self.start()["state"]
        response = self.client.get(
            self.back, {"error": "access_denied", "state": state}, follow=True
        )
        self.assertContains(response, "You did not allow the access.")

    def test_a_server_that_does_not_answer_as_mastodon_does(self):
        page = self.client.get(self.page)
        self.assertContains(page, 'name="server"')
        for answer in (
            (404, b"<html>"),
            (200, b"<html>"),
            (200, []),
            (200, {"client_id": 1}),
            DEEP,
            LONE,
        ):
            with self.subTest(answer):
                self.server.answers["/api/v1/apps"] = answer
                response = self.client.post(self.page, {"server": HOST})
                self.assertContains(response, "No Mastodon server answers at this address.")
                self.assertContains(response, f'value="{HOST}"')

    def test_a_server_that_fails_on_the_way_back(self):
        answers = dict(self.server.answers)
        for path in ("/oauth/token", "/api/v1/accounts/verify_credentials"):
            for answer in ((500, b""), (200, {}), (200, {"username": "a b", "access_token": ""})):
                with self.subTest(path=path, answer=answer):
                    self.server.answers = answers | {path: answer}
                    state = self.start()["state"]
                    response = self.client.get(
                        self.back, {"code": "x", "state": state}, follow=True
                    )
                    self.assertContains(response, "The server did not complete the connection.")
                    self.assertFalse(MastodonAccount.objects.exists())

    def test_a_long_name_takes_no_time(self):
        path = "/api/v1/accounts/verify_credentials"
        self.server.answers[path] = (200, {"username": "a" * 50_000 + "!"})
        start = time.monotonic()
        self.client.get(self.back, {"code": "x", "state": self.start()["state"]})
        self.assertLess(time.monotonic() - start, 1)

    def test_an_access_that_nobody_uses_ends(self):
        def revoked() -> list[str]:
            asked = [data for path, data, _ in self.server.requests if path == "/oauth/revoke"]
            return [data["token"] for data in asked]

        def answer_with(token: str) -> None:
            self.server.answers["/oauth/token"] = (200, {"access_token": token})

        # The account does not answer after the server gave the token.
        path = "/api/v1/accounts/verify_credentials"
        good = self.server.answers[path]
        self.server.answers[path] = (500, b"")
        answer_with("one")
        self.client.get(self.back, {"code": "x", "state": self.start()["state"]})
        self.assertEqual(revoked(), ["one"])

        # Somebody else connects an account in the meantime.
        self.server.answers[path] = good
        state = self.start()["state"]
        fields = {"server": HOST, "client_id": "app-0"}
        secret = {name: encryption.encrypt("two") for name in ("client_secret", "token")}
        MastodonAccount.objects.create(site=self.ada, **fields, **secret)
        answer_with("three")
        self.client.get(self.back, {"code": "x", "state": state})
        self.assertEqual(revoked(), ["one", "two"])
        account = MastodonAccount.objects.get(site=self.ada)
        self.assertEqual(encryption.decrypt(account.token), "three")

        # The site is deleted.
        sign_in_confirmed(self.client, baker.make(User, is_superuser=True))
        self.server.answers["/oauth/revoke"] = (500, b"")
        self.client.post(reverse("delete_site", args=["ada"]), {"name": "Ada"})
        self.assertFalse(Site.objects.filter(slug="ada").exists())
        self.assertEqual(revoked(), ["one", "two", "three"])

    def test_a_strange_address_of_the_account(self):
        path = "/api/v1/accounts/verify_credentials"
        self.server.answers[path] = (200, {"username": "ada", "url": "javascript:alert(1)"})
        self.assertEqual(self.connect().url, f"https://{HOST}/@ada")


class DisconnectTest(ConnectionCase):
    def disconnect(self):
        url = reverse("disconnect_mastodon", args=["ada"])
        return self.client.post(url, follow=True)

    def test_the_server_learns_that_the_access_ends(self):
        self.connect()
        self.assertContains(self.disconnect(), 'name="server"')
        self.assertFalse(MastodonAccount.objects.exists())
        sent, _token = self.server.asked("/oauth/revoke")
        self.assertEqual(sent, {"client_id": "app-1", "client_secret": "secret-1", "token": TOKEN})
        # A second click in another tab.
        self.assertEqual(self.disconnect().status_code, 200)

    def test_a_server_that_does_not_answer(self):
        self.connect()
        self.server.answers["/oauth/revoke"] = (503, b"")
        response = self.disconnect()
        self.assertContains(response, escape("Please remove Chapisho there"))
        self.assertFalse(MastodonAccount.objects.exists())

    def test_after_a_change_of_the_secret_key(self):
        self.connect()
        with override_settings(SECRET_KEY="another"):  # noqa: S106
            self.client.force_login(self.member)
            self.assertContains(self.disconnect(), escape("Please remove Chapisho there"))
        self.assertFalse(MastodonAccount.objects.exists())


class FormTest(SimpleTestCase):
    def test_people_write_their_server_in_many_ways(self):
        for text in (
            "social.example",
            " Social.Example ",
            "https://social.example/@ada",
            "@ada@social.example",
            "ada@social.example",
            "social.example/",
            "social.example/@ada",
            "@ada@social.example/",
        ):
            with self.subTest(text):
                form = MastodonForm({"server": text})
                self.assertTrue(form.is_valid(), form.errors)
                self.assertEqual(form.cleaned_data["server"], "social.example")

    def test_what_is_no_server(self):
        for text in ("", "@ada", "127.0.0.1", "http://", "https://[x"):
            with self.subTest(text):
                self.assertFalse(MastodonForm({"server": text}).is_valid())


class EncryptionTest(SimpleTestCase):
    def test_only_the_key_reads_it(self):
        text = encryption.encrypt("fog")
        self.assertNotIn("fog", text)
        self.assertEqual(encryption.decrypt(text), "fog")
        with override_settings(SECRET_KEY="another"):  # noqa: S106
            self.assertIsNone(encryption.decrypt(text))

    def test_a_former_key_still_reads_it(self):
        with override_settings(SECRET_KEY="former"):  # noqa: S106
            text = encryption.encrypt("fog")
        with override_settings(SECRET_KEY_FALLBACKS=["former"]):
            self.assertEqual(encryption.decrypt(text), "fog")
