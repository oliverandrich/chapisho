# SPDX-License-Identifier: AGPL-3.0-or-later
"""The base of the browser tests, which run in Chromium with `mise run test-browser`.

BROWSER=firefox or webkit selects another one. Passkeys need Chromium.
"""

import base64
import os
import time
from importlib import import_module
from pathlib import Path
from typing import Any
from unittest import mock
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import serialization
from django.conf import settings
from django.contrib.auth import SESSION_KEY
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.db import connection
from django.test import override_settings, tag
from django.urls import reverse
from ithibati.testing import enrol, sign_in_confirmed
from playwright.sync_api import Locator, Page, expect, sync_playwright
from chapisho.models import User

AUTHENTICATOR = {
    "protocol": "ctap2",
    "transport": "internal",
    "hasResidentKey": True,
    "hasUserVerification": True,
    "isUserVerified": True,
    # Confirms every ceremony at once, as a person touching the sensor would.
    "automaticPresenceSimulation": True,
}


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


@tag("browser")
# The login redirects to /, which tests.urls keeps a page whatever the project serves there.
@override_settings(ROOT_URLCONF="tests.urls")
class BrowserTestCase(StaticLiveServerTestCase):
    """One page per test.

    An uncaught error on the page or a Content Security Policy violation fails the test.
    """

    # The live server speaks WSGI. There django-pg-sse raises ImproperlyConfigured for a stream,
    # so a page with a stream would receive a 500 response.
    block_streams = True

    @classmethod
    def setUpClass(cls):
        # Playwright's sync API runs an event loop in this thread, and Django refuses ORM calls
        # next to one. The variable is process-wide, so the live server skips that check too.
        environ = mock.patch.dict(os.environ, {"DJANGO_ALLOW_ASYNC_UNSAFE": "true"})
        environ.start()
        cls.addClassCleanup(environ.stop)
        super().setUpClass()

        # The live server is the studio; HostMiddleware refuses any host it does not know.
        # DEBUG in .env would only report violations, and a page could rely on what it forbids.
        studio = override_settings(
            SITE_URL=cls.live_server_url,
            SECURE_CSP=settings.CONTENT_SECURITY_POLICY,
            SECURE_CSP_REPORT_ONLY={},
        )
        studio.enable()
        cls.addClassCleanup(studio.disable)

        cls.playwright = sync_playwright().start()
        cls.addClassCleanup(cls.playwright.stop)
        cls.browser = getattr(cls.playwright, os.environ.get("BROWSER", "chromium")).launch()
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        self.page_errors: list[str] = []
        self.csp_violations: list[str] = []
        self.pages: list[Page] = []
        self.page = self.new_page()
        self.context = self.page.context

    def new_page(self, **options: Any) -> Page:
        """A page in a context of its own, such as for a second user, with the same checks.

        `options` describe the browser, such as `has_touch=True`.
        """

        # LocaleMiddleware follows the browser's language; the tests look for English labels.
        context = self.browser.new_context(locale="en-US", **options)
        if self.block_streams:
            stream = reverse("pg_sse:stream")
            context.route(lambda url: urlsplit(url).path == stream, lambda route: route.abort())

        context.expose_function(
            "reportCspViolation", lambda violation: self.csp_violations.append(violation)
        )
        context.add_init_script(
            "document.addEventListener('securitypolicyviolation', (event) =>"
            " reportCspViolation(`${event.violatedDirective} ${event.blockedURI}`))"
        )

        page = context.new_page()
        page.set_default_timeout(10_000)
        page.on("pageerror", lambda error: self.page_errors.append(str(error)))
        self.pages.append(page)
        return page

    def drag(self, target: Locator, path: Path, *kinds: str) -> None:
        """What Chromium does with a file from the computer, which no event of a page can."""

        if self.browser.browser_type.name != "chromium":
            self.skipTest("Only the protocol of Chromium drops a file as a person does.")
        box = target.bounding_box()
        assert box is not None
        place = {"x": box["x"] + box["width"] / 2, "y": box["y"] + box["height"] / 2}
        data = {"items": [], "files": [str(path)], "dragOperationsMask": 1}
        devtools = self.page.context.new_cdp_session(self.page)
        for kind in kinds:
            devtools.send("Input.dispatchDragEvent", {"type": kind, "data": data, **place})
        devtools.detach()

    def tearDown(self):
        try:
            for page in self.pages:
                if not page.is_closed():
                    # A round trip delivers the violation reports the page sent after its last call.
                    page.evaluate("new Promise((resolve) => setTimeout(resolve))")
        finally:
            for page in self.pages:
                page.context.close()
            self.wait_for_requests()

        self.assertEqual(self.page_errors, [])
        self.assertEqual(self.csp_violations, [])

    def wait_for_requests(self) -> None:
        """Wait until the live server has answered what the pages sent last.

        The editor saves when its page closes. PostgreSQL would report a deadlock between that
        save and the flush of the database after the test.
        """

        others = (
            "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()"
            " AND pid <> pg_backend_pid() AND backend_type = 'client backend' AND state <> 'idle'"
        )
        quiet, end = 0, time.monotonic() + 10
        # A request is briefly without a query too, so one look is not enough.
        while quiet < 3 and time.monotonic() < end:
            time.sleep(0.02)
            with connection.cursor() as cursor:
                cursor.execute(others)
                quiet = 0 if cursor.fetchone()[0] else quiet + 1

    def url(self, path: str) -> str:
        return f"{self.live_server_url}{path}"

    def wait_until(self, condition: str, page: Page | None = None) -> None:
        """Wait until the JavaScript `condition` holds in the page.

        page.wait_for_function() polls with eval(), which the policy of the pages blocks. It fails
        only if its first look comes too early, so mostly on a slow computer.
        """

        page = page or self.page
        end = time.monotonic() + 10
        while not page.evaluate(condition):
            self.assertLess(time.monotonic(), end, f"This never held: {condition}")
            page.wait_for_timeout(50)

    def wait_for_script(self, name: str) -> None:
        """Wait for a script of a page that htmx has swapped in, which has no load event.

        A press before it arrives does nothing.
        """

        self.wait_until(
            f"performance.getEntriesByType('resource').some((e) => e.name.endsWith('/{name}'))"
        )

    def open_details(self) -> None:
        """Open the panel of the editor, unless it is still open after a form or a reload."""

        # The page has opened it again by then.
        self.page.wait_for_load_state()
        if not self.page.get_by_role("complementary", name="Details").is_visible():
            self.page.get_by_role("button", name="Details").click()

    def describe_image(self, part: Locator, text: str) -> None:
        """Describe an image of the editor in the dialog that a button in `part` opens."""

        part.get_by_role("button", name="Image details").click()
        self.save_description(text)

    def save_description(self, text: str) -> None:
        """Fill the open dialog of an image, save it and wait for its end."""

        dialog = self.page.get_by_role("dialog", name="Image")
        dialog.get_by_label("Description").fill(text)
        dialog.get_by_role("button", name="Save changes").click()
        expect(dialog).to_be_hidden()

    def sign_in(self, user) -> None:
        """Gives the page's browser a session of `user`, without the login page."""

        sign_in_confirmed(self.client, user)
        name = settings.SESSION_COOKIE_NAME
        value = self.client.cookies[name].value
        self.context.add_cookies([{"name": name, "value": value, "url": self.live_server_url}])

    def logged_in_user(self):
        """The account of the browser's session cookie, or None."""

        for cookie in self.context.cookies(self.live_server_url):
            if cookie.get("name") == settings.SESSION_COOKIE_NAME:
                store = import_module(settings.SESSION_ENGINE).SessionStore(cookie.get("value"))
                user_id = store.get(SESSION_KEY)
                return User.objects.filter(pk=user_id).first()
        return None


class PasskeyBrowserTestCase(BrowserTestCase):
    """A page whose browser holds passkeys in a virtual authenticator."""

    host = "localhost"  # WebAuthn needs a secure context; localhost is one without TLS.

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Passkeys are bound to the origin, and the live server picks a free port.
        origin = override_settings(ITHIBATI={**settings.ITHIBATI, "ORIGIN": cls.live_server_url})
        origin.enable()
        cls.addClassCleanup(origin.disable)

    def setUp(self):
        super().setUp()
        self.cdp = self.context.new_cdp_session(self.page)
        self.cdp.send("WebAuthn.enable")
        self.authenticator_id = self.cdp.send(
            "WebAuthn.addVirtualAuthenticator", {"options": AUTHENTICATOR}
        )["authenticatorId"]

    def holds_passkey_of(self, user) -> None:
        """Puts a passkey of `user` into the browser's authenticator."""

        authenticator = enrol(user)
        key = authenticator.key.private_bytes(
            serialization.Encoding.DER,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )

        credential = {
            "credentialId": b64(authenticator.credential_id),
            "isResidentCredential": True,
            "rpId": "localhost",
            "privateKey": b64(key),
            "userHandle": b64(authenticator.user_handle),
            "signCount": 0,
        }
        self.cdp.send(
            "WebAuthn.addCredential",
            {"authenticatorId": self.authenticator_id, "credential": credential},
        )
