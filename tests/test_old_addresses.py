# SPDX-License-Identifier: AGPL-3.0-or-later
"""Links to a blog that somebody moved to Chapisho lead to the same posts."""

from chapisho.models import OldAddress, Page, Post
from tests.test_blog import BlogCase


class OldAddressTest(BlogCase):
    def moved(self, path: str, **fields) -> Post:
        post = self.published(**fields)
        OldAddress.objects.create(site=self.site, path=path, post=post)
        return post

    def test_it_leads_to_the_post(self):
        self.moved("going-sovereign", code="k3f9", slug="going-sovereign")

        response = self.get("/going-sovereign/")

        self.assertRedirects(response, "/going-sovereign-k3f9/", 301, fetch_redirect_response=False)
        self.assertEqual(self.get("/going-sovereign/", host="bob.example").status_code, 404)

    def test_it_leads_to_a_page(self):
        page = self.published(Page, slug="blog-2")
        OldAddress.objects.create(site=self.site, path="about-me", page=page)
        self.assertRedirects(self.get("/about-me/"), "/blog-2/", 301, fetch_redirect_response=False)

    def test_it_comes_before_the_code_of_another_post(self):
        self.published(code="year", slug="other")
        self.moved("my-year", code="k3f9", slug="my-year")
        self.assertRedirects(
            self.get("/my-year/"), "/my-year-k3f9/", 301, fetch_redirect_response=False
        )

    def test_a_page_may_take_it(self):
        self.moved("about", code="k3f9", slug="about")
        self.published(Page, draft__title="About us", slug="about")
        self.assertContains(self.get("/about/"), "About us")

    def test_it_tells_nothing_about_a_hidden_post(self):
        draft = self.moved("plan", code="k3f9", slug="plan")
        draft.status = Post.Status.DRAFT
        draft.save()
        unlisted = self.moved("secret", code="k3f8", slug="secret")
        unlisted.set_unlisted(is_unlisted=True)
        unlisted.save()

        for path in ("plan", "secret"):
            with self.subTest(path=path):
                self.assertEqual(self.get(f"/{path}/").status_code, 404)


class OldFeedTest(BlogCase):
    def test_it_leads_to_the_feed(self):
        self.assertRedirects(self.get("/rss/"), "/feed.xml", 301, fetch_redirect_response=False)

    def test_a_page_may_have_the_address(self):
        self.published(Page, draft__title="About RSS", slug="rss")
        self.assertContains(self.get("/rss/"), "About RSS")
