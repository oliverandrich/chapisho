# SPDX-License-Identifier: AGPL-3.0-or-later
"""The details of the panel save themselves while somebody works on them."""

from django.contrib.auth.hashers import check_password, make_password
from playwright.sync_api import expect

from chapisho.models import Page, Post, Series
from tests.entries import make_entry, update_draft
from tests.test_browser_editor import EditorCase


class SavedDetailsTest(EditorCase):
    def setUp(self):
        super().setUp()
        self.post = self.new_post()
        self.panel = self.page.get_by_role("complementary", name="Details")
        self.page.get_by_role("banner").get_by_role("button", name="Details").click()
        # panel.js remembers it a moment later, and opens it again after a reload.
        self.wait_until("() => sessionStorage.length > 0")
        self.state = self.page.locator("#save-state")
        self.problem = self.page.locator("#save-problem")

    def stored(self) -> Post:
        self.post.refresh_from_db()
        return self.post

    def test_every_field_saves_itself(self):
        Series.objects.create(site=self.site, name="Walks", slug="walks")
        self.page.reload()
        self.panel.get_by_label("Address", exact=True).fill("mine")
        self.panel.get_by_label("Tags", exact=True).fill("Sea,")
        self.panel.locator("summary").filter(has_text="Series").click()
        self.panel.get_by_label("Series", exact=True).select_option("Walks")
        self.panel.get_by_text("Change the texts").click()
        # By itself, after a pause.
        with self.page.expect_response("**/save/", timeout=5000) as answer:
            self.panel.get_by_label("Headline").fill("Look")
        self.assertEqual(answer.value.status, 200)
        # The pause may have ended between two fields.
        self.save_now()

        draft = self.stored().draft
        self.assertEqual((draft.slug, draft.new_tags), ("mine", ["Sea"]))
        self.assertEqual(draft.share_title, "Look")
        assert draft.series
        self.assertEqual(draft.series.name, "Walks")
        self.page.reload()
        expect(self.panel.get_by_role("button", name="Remove tag: Sea")).to_be_visible()

    def test_a_visit_changes_nothing(self):
        sent: list[str] = []
        self.page.on("request", lambda request: sent.append(request.url))
        self.page.reload()
        expect(self.text).to_have_attribute("contenteditable", "true")
        self.save_now()
        self.assertEqual([url for url in sent if url.endswith("/save/")], [])

    def test_a_refused_field_keeps_its_input_and_tells_why(self):
        make_entry(Page, site=self.site, slug=f"taken-{self.post.code}")
        address = self.panel.get_by_label("Address", exact=True)
        reason = self.panel.get_by_text("Another post or page has this address.")
        address.fill("taken")
        self.save_now()
        # Nobody is interrupted while typing.
        expect(reason).to_have_count(0)
        self.panel.get_by_label("Tags", exact=True).click()
        expect(reason).to_be_visible()
        expect(address).to_have_value("taken")
        expect(address).to_have_attribute("aria-invalid", "true")

        address.fill("free")
        self.panel.get_by_label("Tags", exact=True).click()
        self.save_now()
        expect(reason).to_be_hidden()
        expect(self.problem).to_be_empty()

    def test_a_password_is_saved_once_somebody_leaves_the_field(self):
        self.panel.get_by_text("Visibility & password", exact=True).click()
        self.panel.get_by_label("Who can read the post").select_option("Only with the link")
        password = self.panel.get_by_label("Password", exact=True)
        hint = self.panel.get_by_text("A password is set.")
        password.fill("fog")
        self.save_now()
        self.assertEqual(self.stored().draft.password, "")
        expect(hint).to_be_hidden()

        self.panel.get_by_label("Tags", exact=True).click()
        expect(hint).to_be_visible()
        expect(password).to_have_value("")
        self.save_now()
        self.assertTrue(check_password("fog", self.stored().draft.password))
        # The address got its longer end.
        expect(self.panel).to_contain_text(self.post.secret)

        self.panel.get_by_label("Remove the password").check()
        expect(hint).to_be_hidden()
        self.save_now()
        self.assertEqual(self.stored().draft.password, "")

    def test_a_new_password_wins_over_the_box_that_removes_it(self):
        update_draft(self.post, is_unlisted=True, password=make_password("old"))
        self.page.reload()
        # In one request.
        remover = self.panel.get_by_label("Remove the password")
        self.panel.get_by_label("Password", exact=True).fill("new")
        remover.check()
        expect(remover).not_to_be_checked()
        self.save_now()
        self.assertTrue(check_password("new", self.stored().draft.password))

    def test_the_browser_restores_no_older_details(self):
        self.panel.locator("summary").filter(has_text="Visibility").click()
        choice = self.panel.get_by_label("Who can read the post")
        choice.select_option("Only with the link")
        self.save_now()
        # Another window changed it back.
        update_draft(self.post, is_unlisted=False, revision=self.stored().draft.revision + 1)
        self.page.reload()
        expect(self.text).to_have_attribute("contenteditable", "true")
        expect(choice).to_have_value("public")
        self.save_now()
        self.assertFalse(self.stored().draft.is_unlisted)

    def test_the_header_names_unpublished_changes(self):
        self.text.click()
        self.page.keyboard.type("Some words")
        self.panel.get_by_role("button", name="Publish", exact=True).click()
        expect(self.page.locator("p[role=status]")).to_have_text("Published.")
        badge = self.page.get_by_role("banner").get_by_text("Unpublished changes")
        expect(badge).to_have_count(0)

        self.panel.get_by_label("Tags", exact=True).fill("Sea,")
        expect(badge).to_be_visible()
        self.panel.get_by_role("button", name="Remove tag: Sea").click()
        expect(badge).to_have_count(0)

        self.panel.get_by_label("Tags", exact=True).fill("Fog,")
        self.panel.get_by_role("button", name="Update").click()
        expect(self.page.locator("p[role=status]")).to_contain_text("Updated.")
        self.assertEqual([tag.name for tag in self.stored().tags.all()], ["Fog"])

    def test_the_box_of_the_series_follows_the_choice(self):
        Series.objects.create(site=self.site, name="Walks", slug="walks")
        self.page.reload()
        expect(self.text).to_have_attribute("contenteditable", "true")
        self.text.click()
        self.insert("series")
        box = self.page.locator("[data-block]")
        expect(box).to_contain_text("belongs to no series yet")
        self.panel.locator("summary").filter(has_text="Series").click()
        self.panel.get_by_label("Series", exact=True).select_option("Walks")
        expect(box).to_contain_text("Walks")
