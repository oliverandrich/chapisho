# SPDX-License-Identifier: AGPL-3.0-or-later
"""The scripts of a theme, with the examples of docs/themes/javascript.md."""

from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from django.conf import settings
from django.test import override_settings
from playwright.sync_api import expect

from chapisho import theme_uploads
from chapisho.models import Domain, Post, Site
from tests.browser import BrowserTestCase
from tests.entries import make_entry
from tests.test_theme_docs import examples, first_theme
from tests.test_theme_uploads import zipped

HEAD = """
<script src="{{ 'scheme.js' | asset_url }}"></script>
<link rel="stylesheet" href="{{ 'scheme.css' | asset_url }}">
<script type="module" src="{{ 'more.mjs' | asset_url }}"></script>
"""


@override_settings(ROOT_URLCONF="chapisho.urls", SECURE_CSP=settings.CONTENT_SECURITY_POLICY)
class ThemeScriptsTest(BrowserTestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        themes = override_settings(THEMES_ROOT=Path(directory.name) / "themes")
        themes.enable()
        self.addCleanup(themes.disable)

        super().setUp()
        self.site = Site.objects.create(name="Ada's Notes", slug="ada")
        Domain.objects.create(site=self.site, host="ada.localhost", is_primary=True)
        self.blog = f"http://ada.localhost:{urlsplit(self.live_server_url).port}"

    def use(self, head: str = HEAD, **more: str) -> None:
        """The theme of the guide with the examples and `head`."""

        files = first_theme() | {
            each.path: each.source
            for each in examples()
            if each.page == "javascript.md" and each.path.startswith("assets/")
        }
        layout = files["templates/layout.liquid"]
        button = '<button class="scheme" type="button">Light or dark</button></header>'
        files["templates/layout.liquid"] = layout.replace("</head>", f"{head}</head>").replace(
            "</header>", button
        )
        found = theme_uploads.store(self.site, zipped(files | more), with_code=True)
        Site.objects.filter(pk=self.site.pk).update(theme=found.name)

    def test_the_switch_for_light_and_dark(self):
        self.use()
        page = self.page
        root = page.locator("html")
        page.goto(self.blog)
        expect(root).to_have_css("color-scheme", "light dark")

        for scheme in ("dark", "light"):
            page.get_by_role("button", name="Light or dark").click()
            expect(root).to_have_css("color-scheme", scheme)
            page.reload()
            expect(root).to_have_css("color-scheme", scheme)

    def test_older_posts_on_the_same_page(self):
        for number in range(25):
            make_entry(Post, site=self.site, draft__title=f"Post {number}").publish()
        self.use()
        page = self.page
        page.goto(self.blog)
        expect(page.locator("main .h-entry")).to_have_count(10)

        link = page.locator('a[rel="next"]')
        for count in (20, 25):
            link.click()
            expect(page.locator("main .h-entry")).to_have_count(count)
        expect(link).to_have_count(0)
        self.assertEqual(urlsplit(page.url).path, "/")
        self.assertEqual(len(set(page.locator("main .p-name").all_text_contents())), 25)

    def test_a_failed_request_leads_to_the_page_of_the_link(self):
        for number in range(12):
            make_entry(Post, site=self.site, draft__title=f"Post {number}").publish()
        self.use()
        page = self.page
        page.goto(self.blog)

        # The first request is that of the script, and the second one that of the browser.
        page.route("**/page/2/", lambda route: route.fulfill(status=500), times=1)
        page.locator('a[rel="next"]').click()
        page.wait_for_url("**/page/2/")
        expect(page.locator("main .h-entry")).to_have_count(2)

    def test_what_the_browser_refuses(self):
        head = """
            <script type="module" src="{{ 'sea.mjs' | asset_url }}"></script>
            <script src="/static/js/csrf.js"></script>
            <script src="https://scripts.example/a.js"></script>
            <script>document.documentElement.dataset.inline = "ran"</script>
        """
        script = """
            import { mark } from "./wave.mjs";
            mark(document.documentElement);
            try {
                await fetch("https://scripts.example/");
            } catch {
                document.documentElement.dataset.request = "refused";
            }
        """
        wave = "export const mark = (root) => { root.style.color = 'teal'; };"
        self.use(head, **{"assets/sea.mjs": script, "assets/wave.mjs": wave})
        page = self.page
        page.goto(self.blog)

        root = page.locator("html")
        expect(root).to_have_attribute("data-request", "refused")
        expect(root).to_have_css("color", "rgb(0, 128, 128)")
        self.assertIsNone(root.get_attribute("data-inline"))
        refused = {each.rpartition("/static/")[2].split(" ", 1)[-1] for each in self.csp_violations}
        self.assertEqual(
            refused,
            {"js/csrf.js", "https://scripts.example/a.js", "inline", "https://scripts.example/"},
        )
        self.csp_violations.clear()
