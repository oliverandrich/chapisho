# SPDX-License-Identifier: AGPL-3.0-or-later
"""A contributor writes a post with an image and submits it, and an editor publishes it."""

from urllib.parse import urlsplit

from django.test import override_settings
from model_bakery import baker
from playwright.sync_api import expect

from chapisho.models import Domain, Image, Membership, Post, Site, User
from tests.entries import make_entry
from tests.browser import BrowserTestCase
from tests.test_media import single
from tests.utils import image_file, stored_image


@override_settings(ROOT_URLCONF="chapisho.urls")
class ContributorToReaderTest(BrowserTestCase):
    def setUp(self):
        super().setUp()
        self.site = Site.objects.create(name="Ada", slug="ada")
        Domain.objects.create(site=self.site, host="ada.localhost", is_primary=True)
        self.contributor, self.editor = (
            baker.make(Membership, user=baker.make(User), site=self.site, role=role).user
            for role in ("contributor", "editor")
        )

    def open_posts(self, user: User) -> None:
        self.context.clear_cookies()
        self.sign_in(user)
        self.page.goto(self.url("/studio/sites/ada/"))
        self.page.get_by_role("navigation").get_by_role("link", name="Posts").click()
        # The overview before it shows the same posts.
        expect(self.page.get_by_role("heading", name="Posts", exact=True)).to_be_visible()

    def test_the_texts_of_a_published_image_are_locked(self):
        image = stored_image(self.site, self.contributor, image_file((900, 600)))
        Image.objects.filter(pk=image.pk).update(name="sea", alt="Fog")
        for author in (self.editor, self.contributor):
            post = make_entry(
                Post,
                site=self.site,
                author=author,
                draft__title="Sea",
                draft__content=single(image),
            )
            if author == self.editor:
                post.publish()
            else:
                post.draft.revision = 1
                post.draft.save()
        self.context.clear_cookies()
        self.sign_in(self.contributor)

        page = self.page
        dialog = page.get_by_role("dialog", name="Image")
        notice = dialog.get_by_text("The blog shows this image in a place that you may not edit.")
        page.goto(self.url("/studio/sites/ada/media/"))
        page.get_by_role("link", name="sea").click()
        for place in ("media", "editor"):
            with self.subTest(place):
                if place == "editor":
                    page.goto(self.url(f"/studio/sites/ada/posts/{post.pk}/"))
                    block = page.locator("[data-block=image]")
                    block.locator("img").click()
                    block.get_by_role("button", name="Image details").click()
                expect(notice).to_be_visible()
                expect(dialog.get_by_label("Description")).to_have_value("Fog")
                for label in ("Description", "Credit", "Link of the credit"):
                    expect(dialog.get_by_label(label, exact=True)).to_be_disabled()

                dialog.get_by_label("Name", exact=True).fill(f"sea {place}")
                dialog.get_by_role("button", name="Save changes").click()
                expect(dialog).to_be_hidden()
                image.refresh_from_db()
                self.assertEqual((image.name, image.alt), (f"sea {place}", "Fog"))

    def test_the_texts_of_an_image_reach_its_readers(self):
        stored_image(self.site, self.editor, image_file((900, 600)))
        self.context.clear_cookies()
        self.sign_in(self.editor)
        page = self.page
        page.goto(self.url("/studio/sites/ada/media/"))

        # Somebody describes and credits the image among the media.
        def credit(name: str) -> None:
            page.locator("#found li a").first.click()
            dialog = page.get_by_role("dialog", name="Image")
            dialog.get_by_label("Description").fill("The sea at noon")
            dialog.get_by_label("Credit", exact=True).fill(name)
            dialog.get_by_label("Link of the credit").fill("https://unsplash.example/@jane")
            dialog.get_by_role("button", name="Save changes").click()
            expect(dialog).to_be_hidden()

        credit("Jane Do")

        # The caption belongs to the post.
        page.get_by_role("navigation").get_by_role("link", name="Posts").click()
        page.get_by_role("button", name="New article").click()
        text = page.locator("#text")
        expect(text).to_have_attribute("contenteditable", "true")
        page.get_by_label("Title").fill("Our holiday")
        page.keyboard.press("Enter")
        page.keyboard.type("/image")
        expect(page.get_by_role("option").first).to_be_visible()
        page.keyboard.press("Enter")
        text.get_by_role("button", name="From the media").click()
        page.locator("#picker [data-image]").click()
        expect(text.get_by_role("img", name="The sea at noon")).to_be_visible()
        expect(text.get_by_label("Caption")).to_have_value("")
        text.get_by_label("Caption").fill("At six")
        self.banner_button("Publish").click()
        panel = page.get_by_role("complementary", name="Details")
        panel.get_by_role("button", name="Publish", exact=True).click()
        expect(page.locator("p[role=status]")).to_have_text("Published.")

        # A correction needs no new publication.
        page.goto(self.url("/studio/sites/ada/media/"))
        credit("Jane Doe")
        port = urlsplit(self.live_server_url).port
        page.goto(f"http://ada.localhost:{port}/{Post.objects.get().address}/")
        expect(page.get_by_role("button", name="The sea at noon")).to_be_visible()
        expect(page.get_by_role("figure")).to_contain_text("At six · Photo: Jane Doe")
        link = page.get_by_role("link", name="Jane Doe")
        expect(link).to_have_attribute("href", "https://unsplash.example/@jane")

    def test_the_images_of_others_keep_their_description(self):
        image = baker.make(
            Image, site=self.site, file="images/x.jpg", width=4, height=3, alt="The sea"
        )
        content = {"root": {"type": "root", "children": [{"type": "image", "image": image.pk}]}}
        post = make_entry(Post, site=self.site, author=self.contributor, draft__content=content)
        self.context.clear_cookies()
        self.sign_in(self.contributor)
        self.page.goto(self.url(f"/studio/sites/ada/posts/{post.pk}/"))
        self.page.locator("[data-block=image] img").click()
        text = self.page.locator("#text")
        expect(text.get_by_role("button", name="Remove image")).to_be_visible()
        expect(text.get_by_role("button", name="Image details")).to_be_hidden()

    def banner_button(self, name: str):
        return self.page.get_by_role("banner").get_by_role("button", name=name)

    def test_the_way_of_a_post_to_its_readers(self):
        # The contributor writes and submits.
        self.open_posts(self.contributor)
        self.page.get_by_role("button", name="New article").click()
        text = self.page.locator("#text")
        expect(text).to_have_attribute("contenteditable", "true")
        self.page.get_by_label("Title").fill("Our holiday")
        self.page.keyboard.press("Enter")
        self.page.keyboard.type("We went to the sea.")
        self.page.keyboard.press("Enter")
        self.page.keyboard.type("/image")
        expect(self.page.get_by_role("option").first).to_be_visible()
        self.page.keyboard.press("Enter")

        with self.page.expect_file_chooser() as chooser:
            self.page.locator("[data-upload]").click()
        photo = image_file((600, 400)).read()
        chooser.value.set_files({"name": "sea.jpg", "mimeType": "image/jpeg", "buffer": photo})
        self.describe_image(text, "The sea at noon")

        expect(self.banner_button("Publish")).to_have_count(0)
        self.banner_button("Submit for review").click()
        expect(self.page.locator("p[role=status]")).to_contain_text("Submitted for review")

        # The editor finds it, corrects the title and looks at the preview.
        self.open_posts(self.editor)
        self.page.get_by_role("combobox", name="Status").select_option("In review")
        self.page.get_by_role("link", name="Our holiday").click()
        expect(text).to_contain_text("We went to the sea.")
        self.page.get_by_label("Title").fill("Our summer")

        with self.context.expect_page() as opened:
            self.page.get_by_role("link", name="Preview").click()
        preview = opened.value
        expect(preview.get_by_role("heading", name="Our summer")).to_be_visible()
        image = preview.get_by_role("button", name="The sea at noon")
        expect(image).to_have_js_property("complete", True)
        self.assertGreater(image.evaluate("(image) => image.naturalWidth"), 0)
        preview.close()

        # Then the editor publishes.
        self.banner_button("Publish").click()
        panel = self.page.get_by_role("complementary", name="Details")
        panel.get_by_label("Tags").fill("Sea")
        panel.get_by_role("button", name="Publish", exact=True).click()
        expect(self.page.locator("p[role=status]")).to_have_text("Published.")

        post = Post.objects.all().public().get()
        self.assertEqual((post.title, post.slug), ("Our summer", "our-summer"))

        # A reader finds it on the blog.
        self.open_details()
        with self.context.expect_page() as opened:
            self.page.get_by_role("link", name="Open on the blog").click()
        blog = opened.value
        self.assertTrue(blog.url.endswith(f"/our-summer-{post.code}/"))
        expect(blog.get_by_text("We went to the sea.")).to_be_visible()
        expect(blog.get_by_role("button", name="The sea at noon")).to_be_visible()
        blog.get_by_role("link", name="Ada", exact=True).click()
        expect(blog.get_by_role("heading", name="Our summer")).to_be_visible()
        blog.close()
        self.assertEqual((post.author, post.tags.get().name), (self.contributor, "Sea"))

        # The contributor still sees the post and the image, but no longer changes them.
        self.open_posts(self.contributor)
        expect(self.page.get_by_text("Our summer")).to_be_visible()
        expect(self.page.get_by_role("link", name="View Our summer on the blog")).to_be_visible()
        expect(self.page.locator(f"main a[href*='/posts/{post.pk}/']")).to_have_count(0)
        self.page.get_by_role("navigation").get_by_role("link", name="Media").click()
        expect(self.page.get_by_text("In use: 1")).to_be_visible()
        self.page.get_by_role("checkbox").check()
        self.page.get_by_role("button", name="Delete", exact=True).click()
        expect(self.page.get_by_role("button", name="Delete for good")).to_be_disabled()
        self.assertEqual(Image.objects.get().uploaded_by, self.contributor)
