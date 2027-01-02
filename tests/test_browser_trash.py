# SPDX-License-Identifier: AGPL-3.0-or-later
"""The rows of the list of posts: their image, the trash and the way back."""

from urllib.parse import urlsplit

from django.test import override_settings
from model_bakery import baker
from playwright.sync_api import Locator, expect

from chapisho.models import Domain, Image, Membership, Mention, Page, Post, PostDraft, Site, User
from tests.entries import make_entry
from tests.browser import BrowserTestCase
from tests.test_media import single
from tests.test_writing import written
from tests.utils import image_file, stored_image


@override_settings(ROOT_URLCONF="chapisho.urls")
class TrashTest(BrowserTestCase):
    def setUp(self):
        super().setUp()
        self.site = Site.objects.create(name="Ada", slug="ada")
        Domain.objects.create(site=self.site, host="ada.localhost", is_primary=True)
        self.editor = baker.make(User)
        baker.make(Membership, user=self.editor, site=self.site, role="editor")
        for title in ("Sea", "Sun", "Tea"):
            post = make_entry(
                Post,
                site=self.site,
                draft__title=title,
                draft__revision=1,
                draft__content=written("Text"),
            )
            post.publish()
            post.take_address("")
        port = urlsplit(self.live_server_url).port
        self.address = f"http://ada.localhost:{port}/{post.address}/"
        self.sign_in(self.editor)
        self.page.goto(self.url("/studio/sites/ada/posts/"))
        self.bar = self.page.get_by_role("form", name="Selection")

    def button(self, name: str) -> Locator:
        return self.page.get_by_role("button", name=name, exact=True)

    def choose(self, *names: str) -> None:
        for name in names:
            self.page.get_by_role("checkbox", name=f"Select {name}").check()

    def test_a_post_comes_back_from_the_trash(self):
        page = self.page
        self.button("Move Tea to the trash").click()
        expect(page.get_by_text("1 entry is in the trash.")).to_be_visible()
        expect(page.get_by_role("link", name="Tea", exact=False)).to_have_count(0)
        page.goto(self.address)
        expect(page.get_by_role("heading", name="Tea")).to_have_count(0)

        page.goto(self.url("/studio/sites/ada/posts/"))
        page.get_by_role("link", name="Trash", exact=True).click()
        expect(page.get_by_text("In the trash since")).to_be_visible()
        # Nobody shall believe that readers still see it.
        expect(page.get_by_text("Before: Published")).to_be_visible()
        self.button("Restore Tea").click()
        expect(page.get_by_text("1 entry is back.")).to_be_visible()
        expect(page.get_by_text("The trash is empty.")).to_be_visible()

        page.get_by_role("link", name="Posts", exact=True).click()
        page.get_by_role("link", name="View Tea on the blog").click()
        page.wait_for_url(self.address)
        expect(page.get_by_role("heading", name="Tea")).to_be_visible()

    def test_a_search_selects_no_other_row(self):
        post = Post.objects.get(draft__title="Sea")
        post.set_tags(["Sea", "Sun", "Tea"])
        for title in ("Sea", "Sun", "Tea"):
            baker.make(
                Mention,
                site=self.site,
                post=post,
                author_name=title,
                # The search reads it too, and random letters can contain a title.
                host="blog.example",
                status="waiting",
            )

        page = self.page
        for name in ("posts", "tags", "mentions"):
            with self.subTest(name):
                page.goto(self.url(f"/studio/sites/ada/{name}/"))
                boxes = page.get_by_role("checkbox")
                expect(boxes).to_have_count(3)
                ids = page.locator("[id]").evaluate_all("(nodes) => nodes.map(({ id }) => id)")
                self.assertCountEqual(ids, set(ids))
                boxes.first.check()
                other = boxes.last.get_attribute("aria-label") or ""

                page.get_by_role("searchbox").fill(other.removeprefix("Select "))
                expect(boxes).to_have_count(1)
                expect(boxes).to_have_accessible_name(other)
                expect(boxes).not_to_be_checked()

    def test_a_row_with_unpublished_changes_fits_a_phone(self):
        page = self.page
        PostDraft.objects.filter(title="Tea").update(title="Green tea")
        self.context.add_cookies([{"name": "django_language", "value": "de", "url": self.url("/")}])
        page.set_viewport_size({"width": 360, "height": 800})
        page.goto(self.url("/studio/sites/ada/posts/"))

        # The German words are the longer ones.
        expect(page.get_by_text("Unveröffentlichte Änderungen")).to_be_visible()
        self.assertEqual(page.evaluate("document.documentElement.scrollWidth"), 360)

    def test_the_states_of_all_rows_end_at_the_same_place(self):
        PostDraft.objects.filter(title="Tea").update(title="Green tea")
        self.page.reload()

        badges = self.page.locator("li .badge")
        expect(badges).to_have_count(4)
        ends = badges.evaluate_all("all => all.map(b => b.getBoundingClientRect().right)")
        self.assertEqual(len({round(end) for end in ends}), 1, ends)

    def test_several_posts_are_deleted_for_good(self):
        page = self.page
        page.set_viewport_size({"width": 360, "height": 800})
        self.choose("Sea", "Sun")
        self.bar.get_by_role("button", name="Move to the trash").click()
        # The message leads there.
        message = page.get_by_text("2 entries are in the trash.")
        message.get_by_role("link", name="trash").click()
        expect(page).to_have_url(self.url("/studio/sites/ada/trash/"))
        expect(self.button("Restore Sea")).to_be_visible()
        self.choose("Sea", "Sun")
        self.bar.get_by_role("button", name="Delete", exact=True).click()
        self.button("Delete for good (2)").click()
        expect(page.get_by_text("2 entries are deleted.")).to_be_visible()
        self.assertEqual([post.draft.title for post in Post.everything.all()], ["Tea"])

    def test_the_trash_holds_posts_pages_and_images(self):
        make_entry(Page, site=self.site, draft__title="About", draft__revision=1)
        image = stored_image(self.site, self.editor, image_file())
        for model in (Post, Page, Image):
            model.objects.all().trash()

        page = self.page
        page.goto(self.url("/studio/sites/ada/trash/"))
        rows = page.locator("#found li")
        expect(rows).to_have_count(5)
        page.get_by_role("combobox", name="Kind").select_option("Pages")
        expect(rows).to_have_count(1)
        expect(rows.get_by_text("Page", exact=True)).to_be_visible()

        page.get_by_role("link", name="Reset the filters").click()
        expect(rows).to_have_count(5)
        self.choose("About", "Sea", str(image))
        self.bar.get_by_role("button", name="Restore").click()
        expect(page.get_by_text("3 entries are back.")).to_be_visible()
        self.assertEqual((Page.objects.count(), Post.objects.count()), (1, 1))
        self.assertTrue(Image.objects.all().kept().exists())

    def test_the_rest_of_the_row_opens_the_editor(self):
        # The link of the title lies above this text.
        self.page.get_by_text("Published on").first.click(force=True)
        expect(self.page.get_by_role("button", name="Details")).to_be_visible()

    def test_an_image_or_a_placeholder_stands_before_the_title(self):
        image = stored_image(self.site, self.editor, image_file())
        PostDraft.objects.filter(title="Sea").update(content=single(image))
        for width in (1280, 360):
            with self.subTest(width):
                self.page.set_viewport_size({"width": width, "height": 800})
                self.page.reload()
                rows = self.page.get_by_role("listitem")
                for title, part in (("Sea", "picture img"), ("Sun", "[data-placeholder]")):
                    row = rows.filter(has=self.page.get_by_role("link", name=title)).filter(
                        has=self.page.get_by_role("checkbox", name=f"Select {title}")
                    )
                    picture = row.locator(part).bounding_box()
                    name = row.get_by_text(title, exact=True).bounding_box()
                    assert picture and name
                    self.assertLessEqual(picture["x"] + picture["width"], name["x"])
                    self.assertEqual(picture["height"], 48)
