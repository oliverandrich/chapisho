# SPDX-License-Identifier: AGPL-3.0-or-later

from tests.browser import BrowserTestCase


class HomePageTest(BrowserTestCase):
    def test_the_page_loads_htmx(self):
        self.page.goto(self.url("/"))
        self.assertTrue(self.page.evaluate("typeof htmx === 'object'"))

    def test_the_stylesheet_applies(self):
        # tailwind.css is generated and ignored by git, so a fresh checkout lacks it.
        self.page.goto(self.url("/"))
        display = self.page.locator("div.min-h-screen").evaluate("e => getComputedStyle(e).display")
        self.assertEqual(display, "flex")

    def test_htmx_requests_pass_the_csrf_check(self):
        self.page.goto(self.url("/"))
        with self.page.expect_response(self.url("/")) as response:
            self.page.evaluate("htmx.ajax('POST', '/', {swap: 'none'})")
        # 405 comes from the view, so CsrfViewMiddleware let the request through.
        self.assertEqual(response.value.status, 405)

    def test_htmx_requests_follow_a_token_that_another_tab_changed(self):
        self.page.goto(self.url("/"))

        # A sign-in in another tab replaces the token in the cookie of both.
        self.context.clear_cookies(name="csrftoken")
        other = self.context.new_page()
        other.goto(self.url("/"))
        other.close()
        with self.page.expect_response(self.url("/")) as response:
            self.page.evaluate("htmx.ajax('POST', '/', {swap: 'none'})")

        self.assertEqual(response.value.status, 405)

    def test_a_test_may_close_a_page_it_opened(self):
        # tearDown still closes the other pages and runs the checks.
        other = self.new_page()
        other.context.close()
