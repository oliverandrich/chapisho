# SPDX-License-Identifier: AGPL-3.0-or-later
"""The posts of other people in the editor and on the blog, in Chromium."""

from dataclasses import replace
from unittest import mock
from urllib.parse import urlsplit

from django.conf import settings
from model_bakery import baker
from playwright.sync_api import Route, expect

from chapisho import bookmarks, embeds, social_posts
from chapisho.models import Domain, Image, Post, Site
from chapisho.social_posts import LinkPreview, PostImage, SocialPost
from tests.entries import make_entry
from tests.test_browser_editor import EditorCase
from tests.test_media import showing
from tests.test_social_posts import BLUESKY, DID, MASTODON, PARTS, SOCIAL_POST, X
from tests.utils import SHIPPED_THEMES, image_file, stored_image

# Another red makes another image.
IMAGES = {"ada": 10, "sea": 60, "still": 110, "card": 160}
FOUND = SocialPost(
    url=MASTODON,
    provider="mastodon",
    name="Ada <1>",
    handle="@ada",
    published="2026-12-24T18:06:11.468Z",
    parts=PARTS,
)


class EditorTest(EditorCase):
    def setUp(self):
        self.real_fetch = embeds.fetch
        super().setUp()
        self.found: SocialPost | None = FOUND
        self.enterContext(
            mock.patch.object(social_posts, "fetch", side_effect=lambda _url: self.found)
        )
        self.block = self.page.locator("[data-block=social-post]")

    def embed(self, url: str):
        return self.real_fetch(url) if self.found else super().embed(url)

    def test_a_link_becomes_the_post(self):
        post = self.new_post()
        self.text.click()
        self.insert("mastodon")
        self.page.keyboard.type(MASTODON)
        self.page.keyboard.press("Enter")
        expect(self.block).to_contain_text("Ada <1>@ada")
        expect(self.block).to_contain_text("#sun")

        # Writing goes on below it.
        self.page.keyboard.type("Fog")
        html = self.saved(post)
        self.assertIn('<figure class="quote"><blockquote><p>Sea<br>and <a href=', html)
        self.assertTrue(html.endswith("<p>Fog</p>"))
        stored = post.draft.content["root"]["children"][0]
        self.assertEqual({name: stored[name] for name in SOCIAL_POST}, SOCIAL_POST)

    def test_loading_again_brings_the_new_words(self):
        post = make_entry(
            Post, site=self.site, author=self.user, draft__content=showing(SOCIAL_POST)
        )
        self.open(post)
        self.found = replace(FOUND, parts=[{"text": "Edited", "url": ""}])
        self.block.click()
        self.block.get_by_role("button", name="Load again").click()
        expect(self.block).to_contain_text("Edited")
        self.assertIn("<p>Edited</p>", self.saved(post))

        # A deleted post leaves its words.
        self.found = None
        self.block.get_by_role("button", name="Load again").click()
        expect(self.block.get_by_role("alert")).to_have_text(
            "The post could not be loaded. The old text stays."
        )
        expect(self.block).to_contain_text("Edited")

    def test_the_images_of_a_post(self):
        files = {f"{name}.jpg": image_file(red=red).read() for name, red in IMAGES.items()}
        reader = mock.patch.object(
            bookmarks, "read_image", side_effect=lambda address, deadline: files[address]
        )
        self.enterContext(reader)
        images = [PostImage("sea.jpg", "The sea"), PostImage("still.jpg", kind="video")]
        self.found = replace(FOUND, avatar="ada.jpg", images=images)
        post = make_entry(
            Post, site=self.site, author=self.user, draft__content=showing(SOCIAL_POST)
        )
        self.open(post)
        expect(self.block.locator("img:visible")).to_have_count(0)
        self.block.click()
        reload = self.block.get_by_role("button", name="Load again")
        reload.click()
        expect(self.block.locator("img:visible")).to_have_count(3)
        expect(self.block.locator("span:visible", has_text="Video")).to_have_count(1)
        link = self.block.get_by_role("link", name="View on social.example")
        expect(link).to_have_attribute("href", MASTODON)
        self.assertIn('alt="The sea"', self.saved(post))
        self.assertEqual(Image.objects.count(), 3)

        # A server that does not answer takes nothing away.
        kept, files["sea.jpg"] = files["sea.jpg"], b""
        reload.click()
        expect(self.block.get_by_role("alert")).to_have_text(
            "Some images could not be loaded. The old post stays."
        )
        expect(self.block.locator("img:visible")).to_have_count(3)
        files["sea.jpg"] = kept

        remove = self.block.get_by_role("button", name="Remove images")
        remove.click()
        expect(self.block.locator("img:visible")).to_have_count(0)
        expect(remove).to_be_hidden()
        expect(reload).to_be_focused()
        self.assertNotIn("<img", self.saved(post))

        self.found = replace(FOUND, preview=LinkPreview("https://sea.example/", "Sea", "card.jpg"))
        reload.click()
        expect(self.block).to_contain_text("Seasea.example")
        expect(self.block.locator("img:visible")).to_have_count(1)

    def test_the_images_of_a_post_do_not_stand_for_the_own_one(self):
        image = stored_image(self.site, self.user, image_file((900, 600)))
        node = SOCIAL_POST | {"images": [{"image": image.pk, "kind": "image"}]}
        post = make_entry(Post, site=self.site, author=self.user, draft__content=showing(node))
        self.open(post)
        expect(self.block.locator("img:visible")).to_have_count(1)
        self.page.get_by_role("button", name="Details").click()
        section = self.page.get_by_role("region", name="When shared")
        expect(section.get_by_role("button", name="Automatic")).to_be_visible()
        expect(section.get_by_role("button", name="Image 1")).to_have_count(0)
        expect(section.get_by_role("button", name="Title card")).to_have_count(0)


# What each site sends to the page around its frame.
MESSAGES = {
    "x": '{"twttr.embed": {method: "twttr.private.resize", params: [{height: 432}]}}',
    "bluesky": '{id: "1", height: 432}',
    "mastodon": '{type: "setHeight", id: 1, height: 432}',
}


class OriginalTest(EditorCase):
    def setUp(self):
        super().setUp()
        Domain.objects.create(site=self.site, host="ada.localhost", is_primary=True)
        self.requests: list[str] = []
        self.message = ""

        def answer(route: Route) -> None:
            self.requests.append(route.request.url)
            script = f"parent.postMessage({self.message}, '*')"
            if "/embed" in route.request.url and "social.example" in route.request.url:
                # Mastodon answers a question.
                script = f"addEventListener('message', () => {script})"
            body = f"<p>The original</p><script>{script}</script>"
            route.fulfill(content_type="text/html", body=body)

        self.context.route(lambda url: "localhost" not in urlsplit(url).netloc, answer)

    def show(self, **changes: object) -> None:
        post = make_entry(
            Post,
            site=self.site,
            draft__title="Posts",
            draft__content=showing(SOCIAL_POST | changes),
        )
        post.publish()
        port = urlsplit(self.live_server_url).port
        self.page.goto(f"http://ada.localhost:{port}/{post.address}/")

    def test_the_original_loads_after_a_click(self):
        for provider, url, name, frame in (
            ("x", X, "X", "https://platform.twitter.com/embed/Tweet.html?id=1902118174591521056"),
            (
                "bluesky",
                BLUESKY.replace("ada.example", DID),
                "Bluesky",
                f"https://embed.bsky.app/embed/{DID}/app.bsky.feed.post/3n5bsz26p2h22",
            ),
            ("mastodon", MASTODON, "social.example", f"{MASTODON}/embed"),
        ):
            with (
                self.subTest(provider),
                self.settings(SECURE_CSP=settings.CONTENT_SECURITY_POLICY),
            ):
                self.requests.clear()
                self.message = MESSAGES[provider]
                self.show(provider=provider, url=url)
                figure = self.page.locator(".social-post")
                expect(figure).to_contain_text("Moon")
                self.page.wait_for_load_state("networkidle")
                self.assertEqual(self.requests, [])

                figure.get_by_role("button", name=f"Load the original from {name}").click()
                original = figure.locator("iframe")
                expect(original.content_frame.get_by_text("The original")).to_be_visible()
                expect(original).to_have_attribute("height", "432")
                expect(original).to_be_focused()
                self.assertTrue(self.requests[0].startswith(frame), self.requests)
                expect(figure).not_to_contain_text("Moon")
                expect(figure.get_by_role("button")).to_have_count(0)
                expect(figure).to_contain_text(f"The original is loaded from {name}.")
                expect(figure.get_by_role("link", name=name)).to_have_attribute("href", url)

    def test_a_click_on_a_video_loads_the_original(self):
        image = baker.make(Image, site=self.site, file="a.jpg", width=400, height=300)
        self.message = MESSAGES["mastodon"]
        self.show(images=[{"image": image.pk, "kind": "video"}])
        figure = self.page.locator(".social-post")
        figure.get_by_text("Video", exact=True).click()
        expect(figure.locator("iframe")).to_be_visible()

    def test_a_tall_image_fills_the_card(self):
        # The second one has variants, whose `sizes` decide about its width. The last one has none.
        tall, narrow, small = (
            stored_image(self.site, self.user, image_file(size))
            for size in ((1200, 1600), (300, 600), (90, 120))
        )
        for image, has_variants in ((tall, True), (narrow, True), (small, False)):
            image.refresh_from_db()
            self.assertEqual(image.has_variants, has_variants)

        width = "(each) => each.getBoundingClientRect().width"
        for image in (tall, narrow, small):
            images = [{"image": image.pk, "kind": "image"}]
            places = {}
            for theme in SHIPPED_THEMES:
                Site.objects.update(theme=theme)
                self.show(images=images)
                shown = self.page.locator(".social-post .images img")
                expect(shown).to_have_js_property("complete", True)
                places[theme] = (shown.evaluate(width), shown.locator("xpath=..").evaluate(width))

            content = showing(SOCIAL_POST | {"images": images})
            self.open(make_entry(Post, site=self.site, author=self.user, draft__content=content))
            shown = self.page.locator("[data-block=social-post] img:visible")
            expect(shown).to_have_count(1)
            words = self.page.locator("[data-block=social-post] p", has_text="Moon")
            places["editor"] = (shown.evaluate(width), words.evaluate(width))

            for place, (found, available) in places.items():
                with self.subTest(place=place, image=image.width):
                    self.assertAlmostEqual(found, min(image.width, available), delta=1)

    def test_a_warning_opens_on_demand(self):
        self.show(warning="Water")
        words = self.page.locator(".social-post").get_by_text("Moon")
        expect(words).to_be_hidden()
        self.page.get_by_text("Water", exact=True).click()
        expect(words).to_be_visible()
