# SPDX-License-Identifier: AGPL-3.0-or-later
"""A published page keeps every address it ever had, so old links lead to it."""

from datetime import timedelta
from importlib import import_module

from django.apps import apps
from django.db import connection
from django.utils import timezone

from chapisho.models import Domain, Membership, Page, PageAddress
from tests.test_blog import BlogCase
from tests.test_publishing import PublishingCase


class ChangedInStudioTest(PublishingCase):
    def test_an_old_address_leads_to_the_new_one(self):
        Domain.objects.create(site=self.site, host="ada.example", is_primary=True)
        self.sign_in(Membership.Role.EDITOR)
        page = self.draft(model=Page, title="About")
        self.act(page, "publish")
        # A draft may lose its address before it is published again.
        for action, slug in (("save", "me"), ("draft", ""), ("publish", "us")):
            self.act(page, action, slug=slug)

        for address in ("about", "me"):
            with self.subTest(address=address):
                response = self.client.get(f"/{address}/", headers={"host": "ada.example"})
                self.assertRedirects(response, "/us/", 301, fetch_redirect_response=False)
                self.assertIn("max-age", response["Cache-Control"])


class FormerAddressTest(BlogCase):
    def moved(self, *slugs: str) -> Page:
        page = self.published(Page, slug=slugs[0])
        for slug in slugs[1:]:
            page.take_address(slug)
        return page

    def test_an_address_may_come_back(self):
        self.moved("a", "b", "a")
        self.assertEqual(self.get("/a/").status_code, 200)
        self.assertRedirects(self.get("/b/"), "/a/", 301, fetch_redirect_response=False)

    def test_a_page_that_readers_cannot_see_stays_hidden(self):
        page = self.moved("a", "b")
        page.status = Page.Status.DRAFT
        page.save()
        self.assertEqual(self.get("/a/").status_code, 404)
        self.assertEqual(self.get("/a/", host="bob.example").status_code, 404)

    def test_an_address_of_a_draft_is_not_kept(self):
        page = Page.objects.create(site=self.site, title="Plan", slug="secret")
        page.take_address("plan")
        page.publish()
        self.assertEqual(self.get("/secret/").status_code, 404)

    def test_another_page_may_take_a_former_address(self):
        old = self.moved("a", "b")
        new = self.published(Page, title="New", slug="a")
        self.assertContains(self.get("/a/"), "New")

        # The address belongs to the page that had it last and that readers can open.
        new.take_address("c")
        self.assertRedirects(self.get("/a/"), "/c/", 301, fetch_redirect_response=False)
        new.delete()
        self.assertRedirects(self.get("/a/"), "/b/", 301, fetch_redirect_response=False)

        # The page that returned there and left again had it last.
        new = self.published(Page, title="New", slug="a")
        new.take_address("c")
        old.take_address("a")
        old.take_address("b")
        self.assertRedirects(self.get("/a/"), "/b/", 301, fetch_redirect_response=False)

    def test_a_planned_page_takes_no_address_before_its_date(self):
        self.moved("a", "b")
        self.published(Page, slug="a", date=timezone.now() + timedelta(days=1))
        self.assertRedirects(self.get("/a/"), "/b/", 301, fetch_redirect_response=False)

    def test_a_former_address_comes_before_the_code_of_a_post(self):
        post = self.published(code="k3f9", slug="hello")
        self.moved("trip-k3f9", "trip")
        self.assertRedirects(self.get("/trip-k3f9/"), "/trip/", 301, fetch_redirect_response=False)
        self.assertEqual(self.get(f"/{post.address}/").status_code, 200)
        self.assertRedirects(
            self.get("/x-k3f9/"), "/hello-k3f9/", 301, fetch_redirect_response=False
        )

    def test_the_migration_keeps_the_addresses_of_existing_pages(self):
        page = self.moved("a")
        Page.objects.create(site=self.site, title="Draft", slug="draft")
        PageAddress.objects.all().delete()
        migration = import_module("chapisho.migrations.0009_page_address")
        with connection.schema_editor() as editor:
            migration.add_addresses(apps, editor)
        self.assertEqual(list(PageAddress.objects.values_list("slug", "page")), [("a", page.pk)])
