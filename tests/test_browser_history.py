# SPDX-License-Identifier: AGPL-3.0-or-later
"""The page with the versions of an entry, wide and on a phone."""

from datetime import timedelta

from django.test import override_settings
from django.utils import timezone
from model_bakery import baker
from playwright.sync_api import expect

from chapisho.models import Domain, EntryVersion, Membership, Post, Site, User
from chapisho.versions import record
from tests.browser import BrowserTestCase
from tests.test_writing import written


@override_settings(ROOT_URLCONF="chapisho.urls")
class HistoryTest(BrowserTestCase):
    def setUp(self):
        super().setUp()
        site = Site.objects.create(name="Ada", slug="ada")
        Domain.objects.create(site=site, host="ada.localhost", is_primary=True)
        editor = baker.make(User)
        baker.make(Membership, user=editor, site=site, role="editor")
        self.post = Post.objects.create(site=site, author=editor, revision=1)

        reasons = EntryVersion.Reason
        states = [("First", reasons.PUBLISHED, 30), ("Second", reasons.WRITING, 2)]
        for title, reason, hours in states:
            self.post.title, self.post.content = title, written(f"{title} text")
            self.post.save()
            record(self.post, reason, timezone.now() - timedelta(hours=hours), editor)
        self.sign_in(editor)

    def test_from_the_editor_through_the_versions_and_back(self):
        page = self.page
        page.goto(self.url(f"/sites/ada/posts/{self.post.pk}/"))
        page.get_by_role("link", name="Versions").click()
        expect(page.get_by_text("Second text")).to_be_visible()

        timeline = page.get_by_role("navigation", name="All versions")
        timeline.get_by_role("link", name="Published").click()
        expect(page.get_by_text("First text")).to_be_visible()
        expect(page.get_by_role("button", name="Delete this version")).to_have_count(0)

        timeline.get_by_role("link").first.click()
        page.get_by_role("button", name="Delete this version").click()
        page.get_by_role("button", name="Delete for good").click()
        expect(page.get_by_text("The version is deleted.")).to_be_visible()
        expect(timeline.get_by_role("link")).to_have_count(1)

        page.get_by_role("link", name="Second").click()
        expect(page.get_by_label("Title", exact=True)).to_have_value("Second")

    def test_the_way_back_to_a_version(self):
        page, post = self.page, self.post
        now = timezone.now()
        post.slug = "first"
        post.publish()
        post.set_tags(["Sea"])
        record(post, EntryVersion.Reason.WRITING, now - timedelta(hours=1), post.author)
        post.set_tags([])
        post.title, post.content = "Third", written("Third text")
        post.save()

        page.goto(self.url(f"/sites/ada/posts/{post.pk}/versions/"))
        page.get_by_role("button", name="Restore").click()
        expect(page.get_by_text("This is an older version.")).to_be_visible()
        text = page.locator("#text")
        expect(text).to_have_text("Second text")

        # The details wait for a person, also after the page loads again.
        page.reload()
        page.get_by_role("button", name="Details").click()
        expect(page.get_by_role("button", name="Remove tag: Sea")).to_be_visible()
        self.assertFalse(post.tags.exists())

        # The text saves itself, without a conflict.
        page.get_by_label("Title", exact=True).fill("Second again")
        panel = page.get_by_role("complementary", name="Details")
        panel.get_by_role("button", name="Update").click()
        expect(page.get_by_text("Updated. Readers see the new text.")).to_be_visible()
        expect(page.get_by_text("This is an older version.")).to_have_count(0)
        post.refresh_from_db()
        self.assertEqual(post.public_title, "Second again")
        self.assertIn("Second text", str(post.public_content))
        self.assertEqual([tag.name for tag in post.tags.all()], ["Sea"])

    def test_all_facts_stand_above_the_text(self):
        page = self.page
        Post.objects.filter(pk=self.post.pk).update(slug="first")
        self.post.refresh_from_db()
        self.post.set_tags(["Sea"])
        record(self.post, EntryVersion.Reason.WRITING, timezone.now(), self.post.author)
        page.set_viewport_size({"width": 1280, "height": 800})
        page.goto(self.url(f"/sites/ada/posts/{self.post.pk}/versions/"))

        title = page.get_by_role("article").get_by_role("heading", name="Second").bounding_box()
        assert title
        for fact in (f"/{self.post.address}/", "Sea"):
            box = page.get_by_role("article").get_by_text(fact, exact=True).bounding_box()
            assert box
            self.assertLess(box["y"], title["y"])
        back = page.get_by_role("main").get_by_role("link", name="Second").bounding_box()
        assert back
        self.assertLess(back["y"], 50)

    def test_the_box_keeps_its_height_without_the_button(self):
        page, post = self.page, self.post
        page.set_viewport_size({"width": 1280, "height": 800})
        page.goto(self.url(f"/sites/ada/posts/{post.pk}/versions/"))
        box = page.get_by_role("article").locator("header")
        details = box.locator("dl")
        expect(page.get_by_text("Present state")).to_be_visible()
        present = details.evaluate("(list) => list.offsetTop - list.parentElement.offsetTop")

        post.title = "Third"
        post.save()
        page.reload()
        expect(page.get_by_role("button", name="Restore")).to_be_visible()
        older = details.evaluate("(list) => list.offsetTop - list.parentElement.offsetTop")
        self.assertEqual(older, present)

    def test_a_phone_shows_the_timeline_first(self):
        page = self.page
        page.set_viewport_size({"width": 360, "height": 800})
        page.goto(self.url(f"/sites/ada/posts/{self.post.pk}/versions/"))
        timeline = page.get_by_role("navigation", name="All versions")
        expect(page.get_by_text("Second text")).to_be_hidden()

        timeline.get_by_role("link", name="Published").click()
        expect(page.get_by_text("First text")).to_be_visible()
        expect(timeline).to_be_hidden()
        self.assertEqual(page.evaluate("document.documentElement.scrollWidth"), 360)

        page.get_by_role("link", name="All versions").click()
        expect(timeline).to_be_visible()
