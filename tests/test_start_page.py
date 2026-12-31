# SPDX-License-Identifier: AGPL-3.0-or-later
"""A page in place of the latest posts at the start of a blog."""

import re
from typing import Any
from unittest import mock

from django.conf import settings
from django.urls import reverse
from django.utils import timezone

from chapisho import mentions, theme
from chapisho.models import Domain, Link, Page, Site
from tests.test_media import showing
from tests.test_writing import Role, WritingCase, written
from tests.utils import without_classes

HOST = "ada.example"


class StartPageCase(WritingCase):
    def setUp(self):
        Domain.objects.create(site=self.site, host=HOST, is_primary=True)
        self.page = self.published(
            Page, draft__title="Welcome", slug="welcome", draft__content=written("Tea")
        )
        self.post = self.published(draft__title="Fog", slug="fog")

    def published(self, model: Any = None, **fields: Any) -> Any:
        entry = self.entry(model, **fields) if model else self.entry(**fields)
        entry.publish(timezone.now())
        return entry

    def choose(self, page: Page | None = None) -> None:
        Site.objects.filter(pk=self.site.pk).update(start_page=page or self.page)

    def get(self, path: str, **headers: str):
        return self.client.get(path, headers={"host": HOST, **headers})


class BlogTest(StartPageCase):
    def test_the_page_stands_at_the_start_and_the_posts_below_blog(self):
        self.assertEqual(self.get("/blog/")["Location"], "/")
        self.choose()
        for name in theme.names():
            Site.objects.filter(pk=self.site.pk).update(theme=name)
            with self.subTest(name):
                start = self.get("/")
                self.assertContains(start, "<p>Tea</p>", html=True)
                self.assertContains(start, "<title>ada</title>", html=True)
                self.assertNotContains(start, "Welcome</h1>")
                self.assertContains(start, f'<link rel="canonical" href="http://{HOST}/">')
                self.assertContains(start, '<meta property="og:title" content="ada">')

                posts = self.get("/blog/")
                self.assertContains(posts, "Fog")
                self.assertContains(posts, "<title>Blog – ada</title>", html=True)
                self.assertContains(self.get("/archive/"), "Fog")

    def test_former_addresses_lead_to_the_new_ones(self):
        self.choose()
        for number in range(11):
            self.published(draft__title=f"Post {number}")
        cases = {
            "/welcome/": "/",
            "/page/2/": "/blog/page/2/",
            "/blog/page/1/": "/blog/",
        }
        for path, target in cases.items():
            with self.subTest(path):
                response = self.get(path)
                self.assertRedirects(response, target, 301, fetch_redirect_response=False)

        self.assertContains(self.get("/blog/"), 'href="/blog/page/2/"')
        self.assertContains(self.get("/blog/page/2/"), 'href="/blog/"')
        self.assertEqual(self.get("/blog/page/3/").status_code, 404)
        Site.objects.filter(pk=self.site.pk).update(start_page=None)
        self.assertEqual(self.get("/blog/page/2/")["Location"], "/page/2/")

    def test_a_page_that_nobody_can_open_gives_way_to_the_posts(self):
        self.choose()
        for change in ({"status": "draft"}, {"trashed_at": timezone.now()}):
            with self.subTest(change):
                Page.objects.filter(pk=self.page.pk).update(**change)
                self.assertContains(self.get("/"), "Fog")
                self.assertEqual(self.get("/blog/")["Location"], "/")
                Page.everything.filter(pk=self.page.pk).update(status="published", trashed_at=None)

        Page.everything.get(pk=self.page.pk).delete()
        self.assertContains(self.get("/"), "Fog")

    def test_what_names_the_addresses_of_a_site(self):
        self.choose()
        Link.objects.create(site=self.site, place="menu", page=self.page)
        Link.objects.create(site=self.site, place="menu", url="/blog/", title="Blog")
        self.assertIn('<a href="/">Welcome</a>', without_classes(self.get("/blog/").text))

        sitemap = self.get("/sitemap.xml").text
        self.assertEqual(sitemap.count(f"<loc>http://{HOST}/</loc>"), 1)
        self.assertIn(f"<loc>http://{HOST}/blog/</loc>", sitemap)
        self.assertNotIn("welcome", sitemap)

        found = mentions.find_target(Site.objects.get(pk=self.site.pk), f"http://{HOST}/")
        self.assertEqual(found, self.page)

    def test_the_card_and_the_markdown_keep_their_addresses(self):
        self.choose()
        Site.objects.filter(pk=self.site.pk).update(ai_bots=Site.AIBots.SUPPORT)
        start = self.get("/")
        self.assertContains(start, 'type="text/markdown" href="/welcome.md"')
        self.assertContains(start, "/card/entry/welcome/")
        self.assertEqual(self.get("/welcome.md").status_code, 200)
        self.assertIn("Accept", start["Vary"])
        shown = self.get("/", accept="text/markdown")
        self.assertIn("text/markdown", shown["Content-Type"])
        self.assertIn("Tea", shown.text)

    def test_a_page_named_blog_from_before_stays(self):
        with mock.patch.object(Page, "RESERVED", ()):
            page = self.published(
                Page, draft__title="Old", slug="blog", draft__content=written("Coffee")
            )
        self.assertContains(self.get("/blog/"), "Coffee")
        self.assertTrue(self.page.is_taken("blog"))
        # Its details can still be saved, but nobody gets the address back from the trash.
        self.assertFalse(page.is_taken("blog"))
        Page.objects.filter(pk=page.pk).update(trashed_at=timezone.now())
        self.assertTrue(page.is_taken("blog"))
        Page.everything.filter(pk=page.pk).update(trashed_at=None)
        self.choose(page)
        self.assertContains(self.get("/"), "Coffee")

    def test_a_start_page_with_code_gets_its_policy(self):
        code = showing({"type": "html", "html": "<script>a()</script>"})
        page = self.published(Page, draft__title="B", slug="b", draft__content=code)
        self.choose(page)
        with self.settings(SECURE_CSP=settings.CONTENT_SECURITY_POLICY):
            start = self.get("/")
        self.assertContains(start, "a()")
        self.assertIn("sha256", start["Content-Security-Policy"])


class StudioTest(StartPageCase):
    def choose_in_studio(self, page: Any):
        return self.client.post(reverse("change_start_page", args=["ada"]), {"start_page": page})

    def start_page(self) -> Page | None:
        return Site.objects.get(pk=self.site.pk).start_page

    def test_an_admin_chooses_a_published_page_of_the_site(self):
        self.sign_in(Role.ADMIN)
        draft = self.entry(Page, draft__title="Draft")
        foreign = self.published(Page, site=self.other_site, slug="c")
        for page in (draft, foreign):
            with self.subTest(page):
                self.assertEqual(self.choose_in_studio(page.pk).status_code, 200)
                self.assertIsNone(self.start_page())

        self.assertEqual(self.choose_in_studio(self.page.pk).status_code, 302)
        self.assertEqual(self.start_page(), self.page)
        pages = self.client.get(reverse("pages", args=["ada"]))
        self.assertContains(pages, "Start page")
        self.choose_in_studio("")
        self.assertIsNone(self.start_page())

    def test_the_settings_tell_that_nobody_can_open_the_page(self):
        self.sign_in(Role.ADMIN)
        self.choose()
        hint = "shows the latest posts"
        url = reverse("look_settings", args=["ada"])
        self.assertNotContains(self.client.get(url), hint)
        for change in ({"status": "draft"}, {"trashed_at": timezone.now()}):
            with self.subTest(change):
                Page.objects.filter(pk=self.page.pk).update(**change)
                self.assertContains(self.client.get(url), hint)
                # It stays the choice.
                self.choose_in_studio(self.page.pk)
                self.assertEqual(Site.objects.get(pk=self.site.pk).start_page_id, self.page.pk)

    def test_a_page_named_blog_has_to_change_first(self):
        self.sign_in(Role.ADMIN)
        with mock.patch.object(Page, "RESERVED", ()):
            self.published(Page, draft__title="Old", slug="blog")
        response = self.choose_in_studio(self.page.pk)
        self.assertContains(response, "/blog/")
        self.assertIsNone(self.start_page())

    def test_a_menu_links_to_the_archive(self):
        self.sign_in(Role.ADMIN)
        url = reverse("add_link", args=["ada", "menu"])
        for language, title, expected in (
            ("en", "", "Archive"),
            ("de", "", "Archiv"),
            ("de", "Alles", "Alles"),
        ):
            with self.subTest(language=language, title=title):
                Site.objects.filter(pk=self.site.pk).update(language=language)
                self.client.post(url, {"menu-page": "archive", "menu-title": title})
                link = Link.objects.latest("pk")
                self.assertEqual((link.url, link.page, link.title), ("/archive/", None, expected))

    def test_the_targets_of_a_link_stand_in_groups(self):
        self.sign_in(Role.ADMIN)
        html = self.client.get(reverse("menu_settings", args=["ada"])).text
        [select] = re.findall(r'<select name="menu-page".*?</select>', html, re.DOTALL)
        shown = re.findall(r"<hr>|(?<=>)[^<>]+(?=</option>)", select)
        self.assertEqual(
            shown,
            [
                "Latest posts",
                "Archive",
                "Photos",
                "Search",
                "<hr>",
                "Welcome",
                "<hr>",
                "Another address",
            ],
        )

        # Without a page, one line is enough.
        Page.objects.all().delete()
        html = self.client.get(reverse("menu_settings", args=["ada"])).text
        [select] = re.findall(r'<select name="menu-page".*?</select>', html, re.DOTALL)
        self.assertEqual(select.count("<hr>"), 1)

    def test_the_menu_marks_the_present_page(self):
        for address, title in (("/blog/", "Blog"), ("/archive/", "Archive")):
            Link.objects.create(site=self.site, place="menu", url=address, title=title)
        Link.objects.create(site=self.site, place="menu", page=self.page)

        def marked(path: str) -> list[str]:
            html = self.get(path).text
            return re.findall(r'<a [^>]*aria-current="page"[^>]*>([^<]*)</a>', html)

        for name in theme.names():
            Site.objects.filter(pk=self.site.pk).update(theme=name, start_page=None)
            with self.subTest(theme=name):
                self.assertEqual(marked("/archive/"), ["Archive"])
                self.assertEqual(marked(f"/{self.page.slug}/"), ["Welcome"])
                # The posts are there while no page takes their place.
                self.assertEqual(marked("/"), ["Blog"])
                self.assertEqual(marked("/nothing/"), [])

                self.choose()
                self.assertEqual(marked("/"), ["Welcome"])
                self.assertEqual(marked("/blog/"), ["Blog"])

    def test_a_menu_links_to_the_posts(self):
        self.sign_in(Role.ADMIN)
        url = reverse("add_link", args=["ada", "menu"])
        for title, expected in (("", "Blog"), ("News", "News")):
            with self.subTest(title):
                self.client.post(url, {"menu-page": "blog", "menu-title": title})
                link = Link.objects.latest("pk")
                self.assertEqual((link.url, link.page, link.title), ("/blog/", None, expected))
        # The form hides the address then, so nobody would see what is wrong with it.
        for typed in ("https://a.example", "no address"):
            self.client.post(url, {"menu-page": "blog", "menu-url": typed})
            self.assertEqual(Link.objects.latest("pk").url, "/blog/")
        self.assertEqual(Link.objects.count(), 4)

        self.client.post(url, {"menu-page": self.page.pk})
        self.assertEqual(Link.objects.latest("pk").page, self.page)
