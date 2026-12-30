# SPDX-License-Identifier: AGPL-3.0-or-later
import json
import re
from time import sleep
from urllib.parse import urlsplit

from playwright.sync_api import Dialog, FilePayload, Locator, Route, expect

from chapisho.models import Domain, Page, Post
from tests.test_browser_editor import EditorCase
from tests.test_media import single
from tests.utils import image_file, stored_image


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

    def test_from_writing_to_an_older_version_and_back(self):
        Domain.objects.create(site=self.site, host="ada.localhost", is_primary=True)
        page, post = self.page, self.new_post()
        page.get_by_label("Title").fill("Hello")
        self.write("We left in the morning")
        page.get_by_role("banner").get_by_role("button", name="Publish").click()
        panel = page.get_by_role("complementary", name="Details")
        panel.get_by_label("Tags").fill("Sea")
        panel.get_by_role("button", name="Publish", exact=True).click()
        expect(page.locator("p[role=status]")).to_have_text("Published.")

        self.write(" and got lost")
        page.get_by_role("banner").get_by_role("button", name="Update").click()
        expect(page.locator("p[role=status]")).to_contain_text("Updated")

        page.get_by_role("link", name="Versions").click()
        page.get_by_role("link", name="Changes", exact=True).click()
        expect(page.locator("article ins")).to_have_text("and got lost")

        timeline = page.get_by_role("navigation", name="All versions")
        timeline.get_by_role("link").last.click()
        page.get_by_role("button", name="Restore").click()
        expect(self.text).to_have_text("We left in the morning")

        post.refresh_from_db()
        port = urlsplit(self.url("/")).port
        blog = f"http://ada.localhost:{port}/{post.address}/"
        reader = self.new_page()
        reader.goto(blog)
        expect(reader.get_by_text("and got lost")).to_be_visible()

        page.get_by_role("banner").get_by_role("button", name="Update").click()
        expect(page.locator("p[role=status]")).to_contain_text("Updated")
        reader.reload()
        expect(reader.get_by_text("We left in the morning")).to_be_visible()
        expect(reader.get_by_text("and got lost")).to_have_count(0)

    def test_a_post_for_people_with_the_link(self):
        Domain.objects.create(site=self.site, host="ada.localhost", is_primary=True)
        page, post = self.page, self.new_post()
        page.get_by_label("Title").fill("Fog")
        self.write("For friends")
        page.get_by_role("banner").get_by_role("button", name="Publish").click()
        panel = page.get_by_role("complementary", name="Details")
        # Most posts are public, so the choice waits behind a line that opens it.
        choice = panel.get_by_label("Who can read the post")
        expect(choice).to_be_hidden()
        panel.get_by_text("Visibility & password", exact=True).click()
        password = panel.get_by_label("Password", exact=True)
        expect(password).to_be_hidden()
        choice.select_option("Only with the link")
        password.fill("fog and sea")
        expect(password).to_have_attribute("type", "password")
        show = panel.get_by_role("button", name="Show the password")
        show.click()
        expect(password).to_have_attribute("type", "text")
        expect(show).to_have_attribute("aria-pressed", "true")
        show.click()
        expect(password).to_have_attribute("type", "password")
        panel.get_by_role("button", name="Publish", exact=True).click()
        expect(page.locator("p[role=status]")).to_contain_text("link and the password")
        expect(page.get_by_role("banner")).to_contain_text("Only with a password")

        # Only Chromium lets a test read the clipboard.
        page.get_by_role("button", name="Details").click()
        # The studio stores no password that it could show again.
        expect(password).to_have_value("")
        expect(panel).to_contain_text("A password is set.")
        link = panel.get_by_role("link", name="Open on the blog").get_attribute("href") or ""
        if page.context.browser and page.context.browser.browser_type.name == "chromium":
            page.context.grant_permissions(["clipboard-read", "clipboard-write"])
            panel.get_by_role("button", name="Copy the link").click()
            expect(panel.get_by_role("button", name="Link copied")).to_be_visible()
            self.assertEqual(page.evaluate("navigator.clipboard.readText()"), link)

        post.refresh_from_db()
        self.assertIn(post.secret, link)
        port = urlsplit(self.url("/")).port
        reader = self.new_page()
        reader.goto(f"http://ada.localhost:{port}/{post.address}/")
        expect(reader.get_by_text("For friends")).to_have_count(0)
        field = reader.get_by_label("Password")
        field.fill("sea")
        field.press("Enter")
        expect(reader.get_by_role("alert")).to_be_visible()
        field.fill("fog and sea")
        reader.get_by_role("button", name="Open").click()
        expect(reader.get_by_text("For friends")).to_be_visible()
        reader.reload()
        expect(reader.get_by_text("For friends")).to_be_visible()
        reader.goto(f"http://ada.localhost:{port}/")
        expect(reader.get_by_text("Fog")).to_have_count(0)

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

    def test_the_details_lead_to_the_trash(self):
        post = self.new_post()
        self.write("Text")
        self.page.get_by_role("button", name="Details").click()
        self.page.get_by_role("button", name="Move to the trash").click()
        self.page.wait_for_url(self.url("/studio/sites/ada/posts/"))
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

        self.page.get_by_role("textbox", name="Content").click()
        self.page.keyboard.type("Some words")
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
        # Home and End do not move the caret in WebKit on macOS.
        to_start = "field => field.setSelectionRange(0, 0)"
        to_end = "field => field.setSelectionRange(field.value.length, field.value.length)"

        # It is optional: Enter leads past it.
        title.click()
        keys.type("Morning")
        keys.press("Enter")
        expect(self.text).to_be_focused()

        title.click()
        title.evaluate(to_end)
        keys.press("ArrowDown")
        expect(excerpt).to_be_focused()
        keys.type("Why I walk")
        excerpt.evaluate(to_start)
        keys.press("ArrowUp")
        expect(title).to_be_focused()

        excerpt.focus()
        excerpt.evaluate(to_end)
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
        expect(self.page.locator("h1 + .p-summary")).to_have_text("Why I walk early")

    def test_the_end_of_an_excerpt_comes_into_sight(self):
        self.new_post()
        excerpt = self.page.get_by_label("Excerpt")
        count = self.page.locator("[data-excerpt] + span")
        excerpt.fill("x" * 240)
        expect(count).to_be_empty()
        excerpt.fill("x" * 241)
        expect(count).to_have_text("241 / 300")

    def test_notes_have_no_excerpt(self):
        note = Post.objects.create(site=self.site, author=self.user, kind="note")
        self.page.goto(self.url(f"/studio/sites/ada/posts/{note.pk}/"))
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
        options = self.page.get_by_role("listbox", name="Suggestions").get_by_role("option")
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
        other.goto(self.url("/studio/sites/ada/posts/"))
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
        expect(self.page.locator("[data-block][aria-busy=true]")).to_be_visible()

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
        expect(self.page.locator("[data-block][aria-busy=true]")).to_be_visible()
        self.page.get_by_label("Title").fill("Hello")
        self.open_details()
        self.page.get_by_role("button", name="Save the details").click()

        # The title is saved meanwhile.
        expect(self.page.locator("#save-state")).to_have_text("Saved")
        expect(self.page.locator("#save-problem")).to_contain_text("still uploading")
        held[0].continue_()
        expect(self.page.locator("[data-block][aria-busy=true]")).to_have_count(0)
        expect(self.page.locator("#save-problem")).to_be_empty()

    def test_an_upload_does_not_hide_that_another_window_was_faster(self):
        post = self.new_post()
        # The other window has saved meanwhile.
        Post.objects.filter(pk=post.pk).update(revision=post.revision + 1)
        self.text.click()
        self.page.keyboard.type("older")
        self.page.keyboard.press("Enter")
        problem = self.page.locator("#save-problem")
        expect(problem).to_contain_text("changed this text")

        self.insert("image")
        held = []
        self.page.route("**/images/", held.append)
        self.upload("a.jpg")
        expect(self.page.locator("[data-block][aria-busy=true]")).to_be_visible()
        self.open_details()
        self.page.get_by_role("button", name="Save the details").click()
        expect(problem).to_contain_text("changed this text")

        held[0].continue_()
        expect(self.page.locator("[data-block][aria-busy=true]")).to_have_count(0)
        expect(problem).to_contain_text("changed this text")
        expect(self.page.get_by_role("link", name="Open the newer version")).to_be_visible()

    def test_deleting_waits_for_no_upload(self):
        post = self.new_post()
        # The other window has saved meanwhile.
        Post.objects.filter(pk=post.pk).update(revision=post.revision + 1)
        self.text.click()
        self.page.keyboard.type("older")
        self.page.keyboard.press("Enter")
        expect(self.page.locator("#save-problem")).to_contain_text("changed this text")
        self.insert("image")
        self.page.route("**/images/", lambda route: None)
        self.upload("a.jpg")
        expect(self.page.locator("[data-block][aria-busy=true]")).to_be_visible()

        # The trash keeps the text, so the browser asks nothing.
        questions: list[str] = []

        def answer(dialog: Dialog) -> None:
            questions.append(dialog.type)
            dialog.accept()

        self.page.on("dialog", answer)
        self.open_details()
        self.page.get_by_role("button", name="Move to the trash").click()
        self.page.wait_for_url(self.url("/studio/sites/ada/posts/"))
        self.assertFalse(Post.objects.filter(pk=post.pk).exists())
        self.assertEqual(questions, [])

    def test_an_editor_saves_on_after_a_failed_deletion(self):
        post = self.new_post()
        path = self.page.locator("#details-form").get_attribute("action")
        assert path
        action = self.url(path)
        # The browser keeps the page after a 204 response.
        self.page.route(action, lambda route: route.fulfill(status=204))
        self.open_details()
        with self.page.expect_request(action):
            self.page.get_by_role("button", name="Move to the trash").click()

        self.page.keyboard.press("Escape")
        self.text.click()
        self.page.keyboard.type("still here")
        self.assertIn("still here", self.saved(post))

    def test_the_panel_shows_and_chooses_the_preview_image(self):
        post = self.new_post()
        self.page.get_by_label("Title").fill("Fog")
        self.page.get_by_role("button", name="Details").click()
        section = self.page.get_by_role("region", name="When shared")
        example = section.get_by_role("img", name="Preview image")
        expect(example).to_have_js_property("naturalWidth", 1200)
        expect(section.get_by_role("button", name="Automatic")).to_have_attribute(
            "aria-pressed", "true"
        )
        drawn = example.get_attribute("src") or ""

        with self.page.expect_file_chooser() as chooser:
            section.get_by_role("button", name="Upload an image").click()
        small: FilePayload = {
            "name": "small.jpg",
            "mimeType": "image/jpeg",
            "buffer": image_file((300, 200)).read(),
        }
        chooser.value.set_files(small)
        expect(section).to_contain_text("This image is too small.")

        with self.page.expect_file_chooser() as chooser:
            section.get_by_role("button", name="Upload an image").click()
        chooser.value.set_files(small | {"name": "a.jpg", "buffer": image_file((900, 600)).read()})
        chosen = section.get_by_role("button", name="Image 1")
        expect(chosen).to_have_attribute("aria-pressed", "true")
        expect(example).not_to_have_attribute("src", drawn)
        expect(example).to_have_js_property("naturalWidth", 1200)

        self.page.get_by_role("button", name="Save the details").click()
        expect(self.page.locator("p[role=status]")).to_have_text("Saved.")
        post.refresh_from_db()
        self.assertIsNotNone(post.card_image)

        # The choice is still there, and can be taken back.
        self.page.get_by_role("button", name="Details").click()
        expect(chosen).to_have_attribute("aria-pressed", "true")
        section.get_by_role("button", name="Automatic").click()
        with self.page.expect_navigation():
            self.page.get_by_role("button", name="Save the details").click()
        post.refresh_from_db()
        self.assertIsNone(post.card_image)

    def upload_card(self, section: Locator) -> None:
        file: FilePayload = {
            "name": "a.jpg",
            "mimeType": "image/jpeg",
            "buffer": image_file((900, 600)).read(),
        }
        with self.page.expect_file_chooser() as chooser:
            section.get_by_role("button", name="Upload an image").click()
        chooser.value.set_files(file)

    def test_a_running_upload_holds_the_form_back(self):
        post = self.new_post()
        self.write("Text")
        held: list[Route] = []
        self.page.route("**/images/", held.append)
        self.page.get_by_role("button", name="Details").click()
        section = self.page.get_by_role("region", name="When shared")
        self.upload_card(section)
        expect(section).to_have_attribute("aria-busy", "true")

        self.page.get_by_role("button", name="Save the details").click()
        expect(self.page.locator("#save-problem")).to_contain_text("still uploading")
        held[0].continue_()
        self.page.get_by_role("button", name="Details").click()
        chosen = section.get_by_role("button", name="Image 1")
        expect(chosen).to_have_attribute("aria-pressed", "true")
        # The hint goes with its reason.
        expect(self.page.locator("#save-problem")).to_have_text("")
        self.page.get_by_role("button", name="Save the details").click()
        expect(self.page.locator("p[role=status]")).to_have_text("Saved.")
        post.refresh_from_db()
        self.assertIsNotNone(post.card_image)

    def test_the_choice_survives_a_refused_form(self):
        post = self.new_post()
        Page.objects.create(site=self.site, slug=f"taken-{post.code}")
        self.write("Text")
        self.page.get_by_role("button", name="Details").click()
        section = self.page.get_by_role("region", name="When shared")
        self.upload_card(section)
        chosen = section.get_by_role("button", name="Image 1")
        expect(chosen).to_have_attribute("aria-pressed", "true")

        self.page.get_by_label("Address", exact=True).fill("taken")
        with self.page.expect_navigation():
            self.page.get_by_role("button", name="Save the details").click()
        expect(self.page.get_by_text("Another post or page has this address.")).to_be_visible()
        expect(chosen).to_have_attribute("aria-pressed", "true")

    def test_a_chosen_image_stays_visible_without_the_text(self):
        post = self.new_post()
        image = stored_image(self.site, self.user, image_file((900, 600)))
        post.content = single(image)
        post.save()
        # The panel may open before the scripts of the page are there.
        self.page.route("**/card.mjs", lambda route: (sleep(0.5), route.continue_()))
        self.page.goto(self.url(f"/studio/sites/ada/posts/{post.pk}/"), wait_until="commit")
        self.page.get_by_role("button", name="Details").click()
        section = self.page.get_by_role("region", name="When shared")
        chosen = section.get_by_role("button", name="Image 1")
        chosen.click()
        self.page.keyboard.press("Escape")

        self.text.click()
        self.page.keyboard.press("ControlOrMeta+A")
        self.page.keyboard.press("Delete")
        expect(self.text.locator("img")).to_have_count(0)
        self.page.get_by_role("button", name="Details").click()
        expect(chosen).to_have_attribute("aria-pressed", "true")

    def test_the_title_card_although_the_text_has_an_image(self):
        post = self.new_post()
        self.page.get_by_role("button", name="Details").click()
        section = self.page.get_by_role("region", name="When shared")
        card = section.get_by_role("button", name="Title card")
        expect(section.get_by_role("button", name="Automatic")).to_be_visible()
        # Automatic draws the same without an image.
        expect(card).to_have_count(0)

        post.content = single(stored_image(self.site, self.user, image_file((900, 600))))
        post.save()
        self.page.goto(self.url(f"/studio/sites/ada/posts/{post.pk}/"))
        self.page.get_by_role("button", name="Details").click()
        example = section.get_by_role("img", name="Preview image")
        expect(example).to_have_js_property("naturalWidth", 1200)
        photo = example.get_attribute("src") or ""
        card.click()
        expect(card).to_have_attribute("aria-pressed", "true")
        expect(example).not_to_have_attribute("src", photo)

        for button, is_drawn in (("Title card", True), ("Image 1", False), ("Automatic", False)):
            with self.subTest(button=button):
                section.get_by_role("button", name=button).click()
                with self.page.expect_navigation():
                    self.page.get_by_role("button", name="Save the details").click()
                post.refresh_from_db()
                self.assertEqual(post.card_is_drawn, is_drawn)
                self.assertEqual(post.card_image is not None, button == "Image 1")
                self.page.get_by_role("button", name="Details").click()
                pressed = section.get_by_role("button", pressed=True)
                expect(pressed).to_have_accessible_name(button)

    def test_the_texts_of_a_shared_link(self):
        post = self.new_post()
        self.page.get_by_label("Title").fill("A long title")
        self.write("The text begins here")
        self.page.get_by_role("button", name="Details").click()
        section = self.page.get_by_role("region", name="When shared")
        link = section.get_by_role("figure")
        expect(link).to_contain_text("A long title")
        expect(link).to_contain_text("The text begins here")

        image = link.get_by_role("img")
        expect(image).to_have_js_property("naturalWidth", 1200)
        before = image.get_attribute("src") or ""
        section.get_by_text("Change the texts").click()
        headline = section.get_by_label("Headline")
        expect(headline).to_have_attribute("placeholder", "A long title")
        headline.fill("Short")
        expect(link).not_to_contain_text("A long title")
        expect(link).to_contain_text("Short")
        # The card shows it too.
        expect(image).not_to_have_attribute("src", before)

        description = section.get_by_label("Description")
        expect(description).to_have_attribute("placeholder", "The text begins here")
        hint = section.get_by_text("Many sites shorten it")
        description.fill("x" * 160)
        expect(hint).to_be_hidden()
        description.fill("x" * 161)
        expect(hint).to_contain_text("161")
        description.fill("Read this")
        expect(hint).to_be_hidden()
        expect(link).to_contain_text("Read this")

        with self.page.expect_navigation():
            self.page.get_by_role("button", name="Save the details").click()
        post.refresh_from_db()
        self.assertEqual((post.share_title, post.share_description), ("Short", "Read this"))
        self.assertEqual(post.status, "draft")

        # Texts that exist are not hidden.
        self.page.get_by_role("button", name="Details").click()
        expect(headline).to_have_value("Short")
        expect(headline).to_be_visible()
        headline.fill("")
        expect(link).to_contain_text("A long title")

    def test_enter_in_a_field_of_the_details_does_not_publish(self):
        post = self.new_post()
        self.write("Text")
        self.page.get_by_role("button", name="Details").click()
        self.page.get_by_text("Change the texts").click()
        self.page.get_by_text("Reaction to another site").click()
        sent: list[str] = []
        self.page.on("request", lambda request: sent.append(request.method + request.url))
        for name in ("Publication date", "Address", "Tags", "Headline", "Address of the page"):
            with self.subTest(name):
                field = self.page.locator("#details").get_by_label(name, exact=True)
                field.press("Enter")
                self.page.wait_for_timeout(300)
                self.assertEqual([each for each in sent if each.endswith("/change/")], [])
        post.refresh_from_db()
        self.assertEqual(post.status, "draft")

        # The buttons still work with the keyboard.
        self.page.get_by_role("button", name="Save the details").press("Enter")
        expect(self.page.locator("p[role=status]")).to_have_text("Saved.")

    def test_the_field_for_tags_shows_its_focus(self):
        self.new_post()
        self.page.get_by_role("button", name="Details").click()
        tags = self.page.get_by_role("combobox", name="Tags")
        expect(tags.locator("..")).to_have_css("outline-style", "none")
        tags.focus()
        expect(tags.locator("..")).to_have_css("outline-style", "auto")

    def test_the_buttons_of_the_details_share_the_width(self):
        self.new_post()
        self.page.get_by_role("button", name="Details").click()
        bar = self.page.locator("[data-actions]")
        publish, save = (
            bar.get_by_role("button", name=name).bounding_box()
            for name in ("Publish", "Save the details")
        )
        field = self.page.get_by_role("combobox", name="Tags").locator("..").bounding_box()
        assert publish and save and field
        self.assertAlmostEqual(publish["width"], save["width"], delta=0.5)
        self.assertEqual(publish["y"], save["y"])
        # They end where the fields above them end.
        self.assertAlmostEqual(publish["x"], field["x"], delta=0.5)
        self.assertAlmostEqual(save["x"] + save["width"], field["x"] + field["width"], delta=0.5)
