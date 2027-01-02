# SPDX-License-Identifier: AGPL-3.0-or-later
"""Links to a blog that somebody moved to Chapisho lead to the same posts."""

from django.test import override_settings

from chapisho.models import OldAddress, Page, Post, Site
from chapisho.passwords import make_password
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


class WordPressAddressTest(BlogCase):
    """WordPress put dates, categories or parents before the name, and knows a number too."""

    def setUp(self):
        super().setUp()
        self.post = self.published(code="k3f9", slug="a")
        for path in ("2024/05/a", "blog/a.html", "?p=7", "https://old.example/?p=7", "море"):
            OldAddress.objects.create(site=self.site, path=path, post=self.post)

    def leads(self, path: str, target: str):
        self.assertRedirects(self.get(path), target, 301, fetch_redirect_response=False)

    def test_an_address_with_several_parts(self):
        for path in ("/2024/05/a/", "/2024/05/a", "/blog/a.html", "/%D0%BC%D0%BE%D1%80%D0%B5/"):
            with self.subTest(path=path):
                self.leads(path, "/a-k3f9/")
        self.assertEqual(self.get("/2024/05/b/").status_code, 404)
        self.assertEqual(self.get("/2024/05/a/", host="bob.example").status_code, 404)

    def test_a_number(self):
        self.leads("/?p=7", "/a-k3f9/")
        self.leads("/?page_id=7", "/a-k3f9/")
        for path in ("/?p=8", "/?p=x", "/?p="):
            with self.subTest(path=path):
                self.assertEqual(self.get(path).status_code, 200)

    def test_the_page_cache_knows_the_number(self):
        with override_settings(PAGE_CACHE_SECONDS=60):
            self.assertEqual(self.get("/").status_code, 200)
            self.leads("/?p=7", "/a-k3f9/")
            self.assertEqual(self.get("/").status_code, 200)

    def test_tags_and_categories(self):
        self.post.set_tags(["Sea"])
        for path, target in (
            ("/category/sea/", "/tag/sea/"),
            ("/category/water/sea/", "/tag/sea/"),
            ("/category/sea/feed/", "/tag/sea/feed.xml"),
            ("/tag/sea/feed/", "/tag/sea/feed.xml"),
        ):
            with self.subTest(path=path):
                self.leads(path, target)
        self.assertEqual(self.get("/category/land/").status_code, 404)

    def test_the_feed(self):
        self.leads("/feed/", "/feed.xml")
        self.leads("/feed/atom/", "/feed.xml")

    def test_a_locked_blog_tells_nothing(self):
        Site.objects.filter(pk=self.site.pk).update(password=make_password("secret"))
        for path in ("/2024/05/a/", "/?p=7"):
            with self.subTest(path=path):
                self.assertNotIn("Location", self.get(path).headers)
