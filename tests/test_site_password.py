# SPDX-License-Identifier: AGPL-3.0-or-later
"""A blog that only people with its password can read."""

from django.contrib.auth.hashers import check_password, make_password
from django.core import signing
from django.test import Client
from django.urls import URLPattern, get_resolver, reverse
from model_bakery import baker

from chapisho import passwords, preview, site_password
from chapisho.middleware import BLOG_URLCONF
from chapisho.models import (
    Domain,
    HourlyCount,
    Link,
    Membership,
    Mention,
    Page,
    Post,
    Site,
    Tag,
    User,
)
from tests.entries import save_both
from tests.test_announcing import EVE, AnnouncingCase
from tests.test_blog import BlogCase
from tests.test_content import document, paragraph
from tests.test_writing import Role, WritingCase
from tests.utils import SHIPPED_THEMES

PASSWORD = "fog & sea"


class LockedCase(BlogCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.site.password = make_password(PASSWORD)
        cls.site.description = document(paragraph("Notes from the coast"))
        cls.site.ai_bots = Site.AIBots.SUPPORT
        cls.site.save()
        Link.objects.create(
            site=cls.site, place="menu", title="My garden", url="https://x.example/"
        )

    def setUp(self):
        self.post = self.published(draft__title="Fog", text="words for friends")
        self.path = f"/{self.post.address}/"

    def unlisted(self, password: str = "") -> Post:
        post = self.published(draft__title="Rain", text="rainy words", slug="rain")
        post.set_unlisted(is_unlisted=True)
        post.password = make_password(password) if password else ""
        post.save()
        return post

    def enter(self, path: str = "/", password: str = PASSWORD, client: Client | None = None):
        client = client or self.client
        return client.post(path, {"password": password}, headers={"host": "ada.example"})


class ReadingTest(LockedCase):
    def test_every_page_shows_the_form_alone(self):
        self.published(Page, draft__title="Imprint", slug="imprint")
        self.post.tags.add(Tag.objects.create(site=self.site, name="Sea", slug="sea"))
        paths = ("/", "/archive/", "/tag/sea/", "/imprint/", "/page/2/", self.path, "/nothing/")
        for theme in SHIPPED_THEMES:
            Site.objects.filter(pk=self.site.pk).update(theme=theme)
            for path in paths:
                with self.subTest(theme=theme, path=path):
                    response = self.get(path)
                    self.assertContains(response, 'type="password"')
                    self.assertContains(response, "This blog needs a password")
                    for text in (
                        "Fog",
                        "friends",
                        "coast",
                        "My garden",
                        "og:",
                        "canonical",
                        "feed",
                    ):
                        self.assertNotContains(response, text)
                    self.assertEqual(response["X-Robots-Tag"], "noindex, nofollow")
                    self.assertIn("no-store", response["Cache-Control"])
            self.assertEqual(Site.objects.get(pk=self.site.pk).theme_error, "")

    def test_an_address_without_a_page_tells_nothing_either(self):
        response = self.get("/no/such/page/")
        self.assertContains(response, 'type="password"', status_code=404)
        self.assertNotContains(response, "My garden", status_code=404)
        # From there, the password leads to the start page.
        self.assertContains(response, 'action="/"', status_code=404)

    def test_the_password_leads_to_the_page_and_opens_all_others(self):
        client = Client(enforce_csrf_checks=True)
        response = self.enter(self.path, client=client)
        self.assertRedirects(response, self.path, fetch_redirect_response=False)
        for path in (self.path, "/", "/archive/"):
            with self.subTest(path):
                response = client.get(path, headers={"host": "ada.example"})
                self.assertContains(response, "Fog")
                self.assertContains(response, "My garden")
                self.assertIn("no-store", response["Cache-Control"])
                self.assertEqual(response["X-Robots-Tag"], "noindex, nofollow")
                # They lead nowhere as long as the blog has a password.
                for text in ("feed.xml", "og:image", 'rel="webmention"', "text/markdown"):
                    self.assertNotContains(response, text)

    def test_a_wrong_password_is_counted(self):
        for _ in range(passwords.PER_HOUR):
            self.assertEqual(self.enter(password="sea").status_code, 403)
        self.assertEqual(self.enter(self.path).status_code, 429)
        self.assertNotContains(self.get(self.path), "words for friends")

    def test_a_new_password_closes_the_blog_again(self):
        self.enter()
        Site.objects.filter(pk=self.site.pk).update(password=make_password("new"))
        self.assertNotContains(self.get(self.path), "words for friends")

    def test_an_open_form_leads_to_the_page_once_the_blog_is_public(self):
        Site.objects.filter(pk=self.site.pk).update(password="")
        for path in ("/", "/archive/", self.path):
            with self.subTest(path):
                self.assertRedirects(self.enter(path), path, fetch_redirect_response=False)

    def test_another_blog_stays_public(self):
        self.published(site=self.other, draft__title="Bobs")
        self.assertContains(self.get(host="bob.example"), "Bobs")


class MachineTest(LockedCase):
    def test_nothing_for_programs_even_with_the_password(self):
        self.enter()
        key = "x"
        paths = ("/feed.xml", "/feed.json", "/feed/articles.xml", "/sitemap.xml", "/llms.txt")
        for path in (*paths, f"/{self.post.address}.md", f"/card/{key}.jpg"):
            with self.subTest(path):
                response = self.get(path)
                self.assertEqual(response.status_code, 404)
                self.assertNotIn("Fog", response.text)

        card = f"/card/entry/{self.post.address}/{key}.jpg"
        self.assertEqual(self.get(card).status_code, 404)

    def test_robots_may_read_that_they_must_not_list_it(self):
        response = self.get("/robots.txt")
        self.assertContains(response, "User-agent: *")
        self.assertNotContains(response, "Sitemap")

    def test_no_webmention_is_accepted(self):
        data = {"source": EVE, "target": f"http://ada.example{self.path}"}
        response = self.client.post("/webmention/", data, headers={"host": "ada.example"})
        self.assertEqual(response.status_code, 404)
        self.assertFalse(Mention.objects.exists())
        # Nor does it count as an attempt to enter the password.
        self.assertFalse(HourlyCount.objects.exists())

    def test_every_other_route_of_the_blog_asks_for_the_password(self):
        # A new route is closed until somebody names it an exception.
        known = site_password.OPEN | site_password.CLOSED | site_password.FOR_UNLISTED
        patterns = get_resolver(BLOG_URLCONF).url_patterns
        # The files have no names.
        names = {each.name for each in patterns if isinstance(each, URLPattern) and each.name}
        lists = {"home", "blog", "tag", "author", "archive", "photos"}
        pages = {f"{name}_page" for name in lists}
        self.assertEqual(names - known, {"series", "search"} | lists | pages)


class UnlistedTest(LockedCase):
    def test_a_link_opens_its_post_without_the_password_of_the_blog(self):
        post = self.unlisted()
        response = self.get(f"/{post.address}/")
        self.assertContains(response, "rainy words")
        # The reader does not know the password of the blog.
        for text in ("My garden", "coast", "feed.xml"):
            self.assertNotContains(response, text)
        path = response.text.split('property="og:image" content="')[1].split('"')[0]
        self.assertEqual(self.get(path.removeprefix("http://ada.example")).status_code, 200)

    def test_the_box_of_a_series_would_name_protected_posts(self):
        post, public = self.unlisted(), Post.objects.get(is_unlisted=False)
        for each in (post, public):
            each.set_series("Garden")
            save_both(each)
        self.assertNotContains(self.get(f"/{post.address}/"), "Garden")

        editor = baker.make(User)
        baker.make(Membership, user=editor, site=self.site, role=Role.EDITOR)
        token = signing.dumps(["post", post.pk, editor.pk], salt=preview.SALT)
        shown = self.get(f"/preview/{token}/")
        self.assertContains(shown, "rainy words")
        self.assertNotContains(shown, "Garden")

        self.enter("/")
        for path in (f"/{post.address}/", f"/preview/{token}/"):
            self.assertContains(self.get(path), 'class="series"')

    def test_its_own_password_is_the_only_one(self):
        post = self.unlisted("rain")
        path = f"/{post.address}/"
        self.assertContains(self.get(path), "This post needs a password")
        self.assertEqual(self.enter(path).status_code, 403)
        self.assertEqual(self.enter(path, "rain").status_code, 302)
        self.assertContains(self.get(path), "rainy words")
        self.assertNotContains(self.get(self.path), "words for friends")

    def test_a_public_post_needs_the_password_at_its_former_link_too(self):
        post = self.unlisted()
        path = f"/{post.address}/"
        post.set_unlisted(is_unlisted=False)
        post.save()
        self.assertContains(self.get(path), "This blog needs a password")


class WebmentionTest(AnnouncingCase):
    def lock(self, password: str) -> None:
        Site.objects.filter(pk=self.site.pk).update(
            password=make_password(password) if password else ""
        )

    def test_other_sites_learn_that_the_posts_are_gone_and_back(self):
        post = self.post(EVE)
        path = f"/{post.address}/"
        self.assertEqual(self.run_schedule(), [EVE])

        self.lock(PASSWORD)
        self.assertEqual(self.run_schedule(), [EVE])
        self.assertContains(self.get(path), 'type="password"', status_code=410)
        self.assertEqual(self.run_schedule(), [])

        self.lock("")
        self.assertEqual(self.run_schedule(), [EVE])
        self.assertEqual(self.get(path).status_code, 200)
        self.assertEqual(self.run_schedule(), [])

    def test_a_locked_blog_announces_nothing(self):
        self.lock(PASSWORD)
        self.post(EVE)
        self.assertEqual(self.run_schedule(), [])


class StudioTest(WritingCase):
    def test_an_admin_sets_keeps_and_removes_the_password(self):
        self.sign_in(Role.ADMIN)
        url = reverse("access_settings", args=["ada"])
        note = "Only people with the password can read this blog."
        steps: list[tuple[dict[str, str], bool]] = [
            ({"password": f" {PASSWORD} "}, True),
            ({"password": ""}, True),
            ({"password": "", "removes_password": "on"}, False),
        ]
        for data, is_locked in steps:
            with self.subTest(data):
                self.assertRedirects(self.client.post(url, data), url)
                stored = Site.objects.get(pk=self.site.pk).password
                self.assertEqual(check_password(PASSWORD, stored), is_locked)
                self.assertNotIn(PASSWORD, stored)

                page = self.client.get(url)
                self.assertEqual("A password is set." in page.text, is_locked)
                if stored:
                    self.assertNotContains(page, stored)
                overview = self.client.get(reverse("site", args=["ada"]))
                self.assertEqual(note in overview.text, is_locked)

    def test_others_see_that_there_is_one_and_not_which(self):
        Site.objects.filter(pk=self.site.pk).update(password=make_password("sea of fog"))
        self.sign_in(Role.EDITOR)
        self.assertEqual(self.client.get(reverse("access_settings", args=["ada"])).status_code, 403)
        response = self.client.get(reverse("site", args=["ada"]))
        self.assertContains(response, "Only people with the password")
        self.assertNotContains(response, "sea of fog")


class PreviewTest(WritingCase):
    def test_the_link_of_a_preview_needs_no_password(self):
        Domain.objects.get_or_create(site=self.site, host="ada.example", is_primary=True)
        Site.objects.filter(pk=self.site.pk).update(password=make_password(PASSWORD))
        user = self.sign_in(Role.AUTHOR)
        post = self.entry(author=user)
        link = self.client.get(self.url("preview", post))["Location"]
        host = link.split("/")[2]
        response = Client().get(link.split(host)[1], headers={"host": host})
        self.assertContains(response, "Preview.")
