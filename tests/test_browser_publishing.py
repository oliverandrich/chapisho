# SPDX-License-Identifier: AGPL-3.0-or-later
import json
import re
from urllib.parse import urlsplit

from playwright.sync_api import expect

from chapisho.models import Domain, Page, Post
from tests.test_browser_editor import EditorCase


class PublishingTest(EditorCase):
    def write(self, text: str) -> None:
        # A page after a form loads its scripts anew.
        expect(self.text).to_have_attribute("contenteditable", "true")
        self.text.click()
        self.page.keyboard.press("ControlOrMeta+End")
        self.page.keyboard.type(text)

    def test_the_last_words_are_published_too(self):
        post = self.new_post()
        self.page.get_by_label("Title").fill("Hello")
        self.page.get_by_role("banner").get_by_role("button", name="Publish").click()
        panel = self.page.get_by_role("complementary", name="Details")
        panel.get_by_label("Tags").fill("Sea, Travel")
        self.page.keyboard.press("Escape")

        # Nothing waits for the autosave between the last key and the button.
        self.write("last words")
        self.page.get_by_role("banner").get_by_role("button", name="Publish").click()
        panel.get_by_role("button", name="Publish", exact=True).click()
        expect(self.page.locator("p[role=status]")).to_have_text("Published.")

        post.refresh_from_db()
        self.assertEqual((post.status, post.slug, post.tags.count()), ("published", "hello", 2))
        self.assertIn("last words", json.dumps(post.public_content))

        # The text returns with the page, and one press publishes the next change.
        self.write(" and more")
        self.page.get_by_role("banner").get_by_role("button", name="Update").click()
        expect(self.page.locator("p[role=status]")).to_contain_text("Updated")
        post.refresh_from_db()
        self.assertIn("and more", json.dumps(post.public_content))

    def test_a_refused_detail_opens_the_panel_with_its_reason(self):
        post = self.new_post()
        Page.objects.create(site=self.site, slug=f"taken-{post.code}")
        self.write("Text")
        self.page.get_by_role("button", name="Details").click()
        self.page.get_by_label("Address", exact=True).fill("taken")
        self.page.get_by_role("button", name="Save the details").click()

        panel = self.page.get_by_role("complementary", name="Details")
        expect(panel).to_contain_text("Another post or page has this address.")
        expect(self.page.get_by_label("Address", exact=True)).to_have_value("taken")
        expect(self.text).to_have_text("Text")

    def test_an_unsaved_text_is_not_published(self):
        post = self.new_post()
        self.page.route("**/save/", lambda route: route.abort())
        self.write("Text")
        self.page.get_by_role("banner").get_by_role("button", name="Publish").click()
        panel = self.page.get_by_role("complementary", name="Details")
        panel.get_by_role("button", name="Publish", exact=True).click()

        expect(self.page.locator("#save-problem")).to_contain_text("Not saved yet")
        expect(panel).to_be_hidden()
        post.refresh_from_db()
        self.assertEqual(post.status, "draft")

    def test_deleting_asks_once_more(self):
        post = self.new_post()
        self.write("Text")
        self.page.get_by_role("button", name="Details").click()
        expect(self.page.get_by_role("button", name="Delete for good")).to_be_hidden()
        self.page.get_by_text("Delete", exact=True).click()
        self.page.get_by_role("button", name="Delete for good").click()
        self.page.wait_for_url(self.url("/sites/ada/posts/"))
        self.assertFalse(Post.objects.filter(pk=post.pk).exists())

    def test_the_browser_draws_its_own_controls_dark(self):
        self.page.emulate_media(color_scheme="dark")
        self.new_post()
        self.page.get_by_role("button", name="Details").click()

        # CanvasText is the browser's text colour in the scheme of the element.
        colour = self.page.get_by_label("Publication date").evaluate("""(field) => {
            field.style.color = "CanvasText";
            return getComputedStyle(field).color;
        }""")
        # Firefox uses a white with a little blue.
        self.assertGreater(min(int(part) for part in re.findall(r"\d+", colour)), 240)

    def open_details(self) -> None:
        self.page.get_by_role("button", name="Details").click()

    def test_the_address_follows_the_title_until_somebody_changes_it(self):
        post = self.new_post()
        title = self.page.get_by_label("Title")
        address = self.page.get_by_label("Address", exact=True)
        panel = self.page.get_by_role("complementary", name="Details")

        title.fill("Schöne Grüße")
        expect(address).to_have_value("schone-grusse")
        self.open_details()
        expect(panel).to_contain_text(f"-{post.code}")

        # Saved details do not fix the address.
        panel.get_by_role("button", name="Save the details").click()
        expect(self.page.locator("p[role=status]")).to_have_text("Saved.")
        title.fill("Hello")
        expect(address).to_have_value("hello")

        self.open_details()
        address.fill("mine")
        self.page.keyboard.press("Escape")
        title.fill("Hello again")
        expect(self.page.locator("#save-state")).to_have_text("Saved")
        expect(address).to_have_value("mine")

        self.open_details()
        address.fill("")
        panel.get_by_label("Tags").focus()
        expect(address).to_have_value("hello-again")

        # Readers know the address of a published post.
        panel.get_by_role("button", name="Publish", exact=True).click()
        expect(self.page.locator("p[role=status]")).to_have_text("Published.")
        title.fill("Other")
        expect(self.page.locator("#save-state")).to_have_text("Saved")
        expect(address).to_have_value("hello-again")
        post.refresh_from_db()
        self.assertEqual(post.slug, "hello-again")

    def test_the_excerpt_of_an_article(self):
        Domain.objects.create(site=self.site, host="ada.localhost", is_primary=True)
        self.new_post()
        title, excerpt = self.page.get_by_label("Title"), self.page.get_by_label("Excerpt")
        keys = self.page.keyboard

        # It is optional: Enter leads past it.
        title.click()
        keys.type("Morning")
        keys.press("Enter")
        expect(self.text).to_be_focused()

        title.click()
        keys.press("End")
        keys.press("ArrowDown")
        expect(excerpt).to_be_focused()
        keys.type("Why I walk")
        keys.press("Home")
        keys.press("ArrowUp")
        expect(title).to_be_focused()

        excerpt.press("End")
        keys.type(" early")
        keys.press("Enter")
        keys.type("Fog above the lake")
        expect(self.page.locator("#save-state")).to_have_text("Saved")

        self.page.get_by_role("banner").get_by_role("button", name="Publish").click()
        panel = self.page.get_by_role("complementary", name="Details")
        panel.get_by_role("button", name="Publish", exact=True).click()
        expect(self.page.locator("p[role=status]")).to_have_text("Published.")
        expect(excerpt).to_have_value("Why I walk early")
        self.page.goto(self.live_server_url.replace("localhost", "ada.localhost"))
        article = self.page.get_by_role("article")
        expect(article).to_contain_text("Why I walk early")
        article.get_by_role("link", name="Morning").click()
        expect(self.page.locator("h1 + .lead")).to_have_text("Why I walk early")

    def test_the_end_of_an_excerpt_comes_into_sight(self):
        self.new_post()
        excerpt = self.page.get_by_label("Excerpt")
        count = self.page.locator(".excerpt span")
        excerpt.fill("x" * 240)
        expect(count).to_be_empty()
        excerpt.fill("x" * 241)
        expect(count).to_have_text("241 / 300")

    def test_notes_have_no_excerpt(self):
        note = Post.objects.create(site=self.site, author=self.user, kind="note")
        self.page.goto(self.url(f"/sites/ada/posts/{note.pk}/"))
        expect(self.text).to_be_focused()
        expect(self.page.get_by_label("Excerpt")).to_be_hidden()

    def test_tags_are_suggested(self):
        for number, name in enumerate(["Travel", "Sea", "Undersea", "Café"]):
            for _count in range(4 - number):
                Post.objects.create(site=self.site, author=self.user).set_tags([name])
        post = self.new_post()
        self.write("Text")
        self.open_details()
        tags = self.page.get_by_label("Tags", exact=True)
        options = self.page.get_by_role("option")
        keys = self.page.keyboard

        # The most used one comes first, and a part of a word counts too.
        tags.press("ArrowDown")
        expect(options).to_have_text(["Travel", "Sea", "Undersea", "Café"])
        tags.fill("se")
        expect(options).to_have_text(["Sea", "Undersea"])
        keys.press("ArrowDown")
        expect(options.first).to_have_attribute("aria-selected", "true")
        keys.press("Enter")
        expect(options).to_have_count(0)

        tags.fill("cafe")
        options.click()
        # The spelling of the site wins, and a tag counts once.
        keys.type("TRAVEL,sea,")
        keys.type("New one")
        keys.press("Enter")
        chips = self.page.get_by_role("button", name="Remove tag")
        expect(chips).to_have_count(4)

        self.page.get_by_role("button", name="Remove tag: Café").click()
        expect(tags).to_be_focused()
        keys.press("Backspace")
        expect(chips).to_have_count(2)

        # Another window takes the focus, but the field keeps its place.
        keys.type("Un")
        tags.evaluate("(field) => field.dispatchEvent(new FocusEvent('focusout'))")
        expect(tags).to_have_value("Un")
        tags.fill("")

        # Escape closes the suggestions first. An unfinished name is not lost.
        keys.type("Und")
        expect(options).to_have_count(1)
        keys.press("Escape")
        expect(options).to_have_count(0)
        expect(tags).to_be_visible()
        self.page.get_by_role("button", name="Save the details").click()
        expect(self.page.locator("p[role=status]")).to_have_text("Saved.")
        self.assertEqual({tag.name for tag in post.tags.all()}, {"Sea", "Travel", "Und"})

    def test_the_details_are_grouped(self):
        self.page.set_viewport_size({"width": 1000, "height": 420})
        self.new_post()
        self.open_details()
        panel = self.page.get_by_role("complementary", name="Details")
        address, kind = panel.get_by_label("Address of the page"), panel.get_by_label("Kind")

        # The buttons stay in view, whatever the panel shows.
        publish = panel.get_by_role("button", name="Publish", exact=True)
        expect(publish).to_be_in_viewport(ratio=1)
        expect(address).to_be_hidden()
        panel.get_by_text("Reaction to another site").click()
        expect(kind).to_be_hidden()
        address.fill("https://eve.example/")
        expect(kind).to_be_visible()
        expect(publish).to_be_in_viewport(ratio=1)

        panel.get_by_role("button", name="Save the details").click()
        expect(self.page.locator("p[role=status]")).to_have_text("Saved.")
        self.open_details()
        expect(address).to_be_visible()

    def test_fields_of_the_panel_have_one_height(self):
        self.new_post()
        self.open_details()
        self.page.get_by_text("Reaction to another site").click()
        self.page.get_by_label("Address of the page").fill("https://eve.example/")
        address, kind = (
            self.page.get_by_label(label, exact=True).evaluate("(field) => field.offsetHeight")
            for label in ("Address", "Kind")
        )
        self.assertAlmostEqual(address, kind, delta=1)

    def test_enter_in_a_field_sends_nothing(self):
        post = self.new_post()
        self.write("Text")
        self.open_details()
        self.page.get_by_label("Tags").fill("Sea")
        self.page.keyboard.press("Enter")
        self.page.wait_for_timeout(300)

        expect(self.page.get_by_role("button", name="Remove tag: Sea")).to_be_visible()
        post.refresh_from_db()
        self.assertEqual(post.status, "draft")

    def test_enter_does_not_update_a_published_post(self):
        self.new_post()
        self.write("Text")
        self.open_details()
        panel = self.page.get_by_role("complementary", name="Details")
        panel.get_by_role("button", name="Publish", exact=True).click()
        expect(self.page.locator("p[role=status]")).to_have_text("Published.")

        # The header has a button for the form too, before those of the panel.
        self.open_details()
        sent = []
        self.page.on("request", lambda request: sent.append(request.url))
        self.page.get_by_label("Tags").fill("Sea")
        self.page.keyboard.press("Enter")
        self.page.wait_for_timeout(300)
        self.assertEqual([url for url in sent if url.endswith("/change/")], [])

    def test_a_double_click_sends_the_form_once(self):
        self.new_post()
        self.write("Text")
        self.open_details()
        sent = []
        self.page.on("request", lambda request: sent.append(request.url))
        self.page.get_by_role("button", name="Save the details").dblclick()
        expect(self.page.locator("p[role=status]")).to_have_text("Saved.")
        self.assertEqual(len([url for url in sent if url.endswith("/change/")]), 1)

    def test_the_details_survive_a_new_login_in_another_tab(self):
        post = self.new_post()
        self.write("Text")
        expect(self.page.locator("#save-state")).to_have_text("Saved")
        self.open_details()
        self.page.get_by_label("Tags").fill("Sea")

        self.context.clear_cookies()
        self.page.get_by_role("button", name="Save the details").click()
        expect(self.page.locator("#save-problem")).to_contain_text("You are signed out")

        # A login changes the CSRF token too.
        self.sign_in(self.user)
        other = self.context.new_page()
        other.goto(self.url("/sites/ada/posts/"))
        other.close()
        self.open_details()
        expect(self.page.get_by_role("button", name="Remove tag: Sea")).to_be_visible()
        self.page.get_by_role("button", name="Save the details").click()
        expect(self.page.locator("p[role=status]")).to_have_text("Saved.")
        self.assertEqual(post.tags.count(), 1)

    def test_the_preview_shows_the_last_words_on_the_domain_of_the_blog(self):
        Domain.objects.create(site=self.site, host="ada.localhost", is_primary=True)
        self.new_post()
        self.write("last words")
        with self.context.expect_page() as opened:
            self.page.get_by_role("link", name="Preview").click()

        preview = opened.value
        expect(preview.get_by_role("article")).to_contain_text("last words")
        self.assertEqual(urlsplit(preview.url).hostname, "ada.localhost")
        # The studio stays as it is.
        expect(self.text).to_have_text("last words")

    def test_the_preview_waits_for_an_upload(self):
        Domain.objects.create(site=self.site, host="ada.localhost", is_primary=True)
        self.new_post()
        self.text.click()
        self.insert("image")
        self.page.route("**/images/", lambda route: None)
        self.upload("a.jpg")
        expect(self.page.locator(".block.busy")).to_be_visible()

        self.page.get_by_role("link", name="Preview").click()
        expect(self.page.locator("#save-problem")).to_contain_text("still uploading")
        self.assertEqual(len(self.context.pages), 1)

    def test_the_hint_about_an_upload_stays_until_its_end(self):
        self.new_post()
        self.text.click()
        self.insert("image")
        held = []
        self.page.route("**/images/", held.append)
        self.upload("a.jpg")
        expect(self.page.locator(".block.busy")).to_be_visible()
        self.page.get_by_label("Title").fill("Hello")
        self.open_details()
        self.page.get_by_role("button", name="Save the details").click()

        # The title is saved meanwhile.
        expect(self.page.locator("#save-state")).to_have_text("Saved")
        expect(self.page.locator("#save-problem")).to_contain_text("still uploading")
        held[0].continue_()
        expect(self.page.locator(".block.busy")).to_have_count(0)
        expect(self.page.locator("#save-problem")).to_be_empty()
