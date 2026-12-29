# SPDX-License-Identifier: AGPL-3.0-or-later
"""The whole way of a post: written in the studio, read on the blog and in a feed reader."""

from urllib.parse import urlsplit
from xml.etree import ElementTree

from playwright.sync_api import expect

from chapisho.models import Domain
from tests.test_browser_editor import EditorCase

ATOM = "{http://www.w3.org/2005/Atom}"


class ReadingTest(EditorCase):
    def press_publish(self, name: str) -> None:
        self.page.get_by_role("banner").get_by_role("button", name=name).click()

    def type(self, text: str) -> None:
        # A page after a form loads its scripts anew.
        expect(self.text).to_have_attribute("contenteditable", "true")
        self.text.click()
        self.page.keyboard.press("ControlOrMeta+End")
        self.page.keyboard.type(text)

    def test_from_the_studio_to_the_blog_and_its_feed(self):
        Domain.objects.create(site=self.site, host="ada.localhost", is_primary=True)
        blog = f"http://ada.localhost:{urlsplit(self.live_server_url).port}"

        self.new_post()
        self.page.get_by_label("Title").fill("A day at the sea")
        self.text.click()
        self.insert("image")
        self.upload("a.jpg")
        expect(self.page.locator("[data-block][aria-busy=true]")).to_have_count(0)
        self.type("Salt & wind")
        # Without an alt text, the site refuses the publication.
        self.text.get_by_role("button", name="Alt text missing").click()
        self.save_description("Waves")
        self.press_publish("Publish")
        panel = self.page.get_by_role("complementary", name="Details")
        panel.get_by_label("Tags").fill("Travel")
        panel.get_by_role("button", name="Publish", exact=True).click()
        expect(self.page.locator("p[role=status]")).to_have_text("Published.")

        # The reader has a browser of their own.
        reader = self.new_page()
        context = reader.context
        requested = []
        reader.on("request", lambda request: requested.append(request.url))
        reader.goto(f"{blog}/")
        reader.get_by_role("link", name="A day at the sea").click()
        expect(reader.get_by_role("article")).to_contain_text("Salt & wind")
        self.assertRegex(reader.url, rf"^{blog}/a-day-at-the-sea-[a-z0-9]{{4}}/$")
        address = reader.url
        # decode() would fail while the browser still chooses one of the sizes.
        expect(reader.locator("article img")).not_to_have_js_property("naturalWidth", 0)
        reader.get_by_role("link", name="Travel").click()
        expect(reader.get_by_role("heading", name="Travel")).to_be_visible()

        # The pages set no cookie and load nothing from elsewhere.
        self.assertEqual(context.cookies(), [])
        self.assertEqual([url for url in requested if not url.startswith(f"{blog}/")], [])

        # A feed reader finds the feed through the start page.
        reader.goto(f"{blog}/")
        found = reader.locator('link[type="application/atom+xml"]').first
        feed_url = found.evaluate("(link) => link.href")

        def newest() -> ElementTree.Element:
            entry = ElementTree.fromstring(context.request.get(feed_url).body()).find(
                f"{ATOM}entry"
            )
            assert entry is not None
            return entry

        entry = newest()
        text = entry.findtext(f"{ATOM}content") or ""
        self.assertEqual(entry.findtext(f"{ATOM}title"), "A day at the sea")
        self.assertIn("Salt &amp; wind", text)
        source = text.partition('src="')[2].partition('"')[0]
        self.assertTrue(source.startswith(f"{blog}/media/"))
        self.assertTrue(context.request.get(source).ok)

        # A change reaches the readers with the next update, and not before.
        self.type(" and gulls")
        expect(self.page.locator("#save-state")).to_have_text("Saved")
        reader.goto(address)
        expect(reader.get_by_role("article")).not_to_contain_text("gulls")
        self.assertNotIn("gulls", newest().findtext(f"{ATOM}content") or "")

        self.press_publish("Update")
        expect(self.page.locator("p[role=status]")).to_contain_text("Updated")
        reader.reload()
        expect(reader.get_by_role("article")).to_contain_text("and gulls")
        updated = newest()
        self.assertIn("and gulls", updated.findtext(f"{ATOM}content") or "")
        self.assertEqual(updated.findtext(f"{ATOM}id"), entry.findtext(f"{ATOM}id"))

    def test_the_default_theme_brings_its_font(self):
        Domain.objects.create(site=self.site, host="ada.localhost", is_primary=True)
        page = self.page
        requested = []
        page.on("request", lambda request: requested.append(request.url))
        page.goto(f"http://ada.localhost:{urlsplit(self.live_server_url).port}/")

        family = page.locator("body").evaluate("""async (body) => {
            await document.fonts.ready;
            return [...document.fonts].filter((font) => font.status === "loaded")
                .map((font) => `${font.family} ${font.style}`);
        }""")
        self.assertEqual(family, ["Mulish normal"])
        # The page has Latin letters alone, and no other server learns about its readers.
        fonts = [url for url in requested if ".woff2" in url]
        self.assertEqual(len(fonts), 1)
        self.assertEqual({urlsplit(url).hostname for url in requested}, {"ada.localhost"})
