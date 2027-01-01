# SPDX-License-Identifier: AGPL-3.0-or-later
import re
from datetime import UTC, datetime, timedelta
from html import unescape
from typing import Any
from unittest import mock

from django.conf import settings
from django.test import TestCase, override_settings
from django.utils import timezone
from django.utils.html import strip_tags
from model_bakery import baker

from chapisho import blog
from chapisho.content import MAX_HTML
from chapisho.models import Domain, Image, Page, Post, Site, Tag
from tests.entries import make_entry
from tests.test_media import showing
from tests.test_social_posts import SOCIAL_POST
from tests.test_writing import written

DAY = datetime(2026, 5, 4, 12, tzinfo=UTC)


class BlogCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.site, cls.other = (Site.objects.create(name=n, slug=n) for n in ("ada", "bob"))
        for site in (cls.site, cls.other):
            Domain.objects.create(site=site, host=f"{site.slug}.example", is_primary=True)

    def published(self, model: type[Post | Page] = Post, text="Text", date=DAY, **fields: Any):
        entry = make_entry(
            model, **{"site": self.site, "draft__title": "Hello", "slug": "hello"} | fields
        )
        entry.draft.content = written(text)
        entry.draft.save()
        entry.publish(date)
        return entry

    def get(self, path: str = "/", host: str = "ada.example"):
        return self.client.get(path, headers={"host": host})


class TimelineTest(BlogCase):
    def test_every_kind_in_one_timeline_newest_first(self):
        self.published(draft__title="Old", date=DAY - timedelta(days=1))
        self.published(draft__title="", slug="", text="A short note", kind="note", date=DAY)
        self.published(draft__title="Newest", date=DAY + timedelta(days=1))
        html = self.get().content.decode()
        places = [html.index(text) for text in ("Newest", "A short note", "Old")]
        self.assertEqual(places, sorted(places))

    def test_only_what_readers_may_see(self):
        self.published(draft__title="Bobs", site=self.other)
        self.published(Page, draft__title="Imprint", slug="imprint")
        self.published(draft__title="Later", date=timezone.now() + timedelta(hours=1))
        make_entry(Post, site=self.site, draft__title="Draft", draft__content=written("Draft"))
        changed = self.published(draft__title="Public", text="public words")
        changed.draft.title = "Changed"
        changed.draft.content = written("changed words")
        changed.draft.save()

        response = self.get()
        for text in ("Bobs", "Imprint", "Later", "Draft", "hanged"):
            self.assertNotContains(response, text)
        self.assertContains(response, "Public")

    def test_the_linkleads_to_the_post(self):
        for title, slug in (("Hello", "hello"), ("", "")):
            with self.subTest(title):
                post = self.published(draft__title=title, slug=slug)
                self.assertContains(self.get(), f'href="/{post.address}/"')
                self.assertEqual(self.get(f"/{post.address}/").status_code, 200)

    def test_older_posts_have_pages(self):
        for number in range(3):
            self.published(draft__title=f"Post {number}", date=DAY + timedelta(days=number))

        with mock.patch.object(blog, "PER_PAGE", 2):
            first, second = self.get(), self.get("/page/2/")
            self.assertContains(first, 'href="/page/2/"')
            self.assertNotContains(first, "Post 0")
            self.assertContains(second, "Post 0")
            self.assertContains(second, 'href="/"')
            self.assertNotContains(second, "Post 2")
            self.assertEqual(self.get("/page/3/").status_code, 404)
            self.assertRedirects(self.get("/page/1/"), "/", 301, fetch_redirect_response=False)
        self.assertEqual(self.get("/page/0/").status_code, 404)

    def test_an_empty_blog_says_so(self):
        self.assertContains(self.get(), "Nothing here yet.")

    def test_the_number_of_queries_does_not_grow(self):
        image = baker.make(Image, site=self.site, file="images/x.jpg", width=4, height=3)
        for _ in range(4):
            post = self.published(draft__title="", slug="", kind="photo")
            block = {"type": "image", "image": image.pk}
            post.draft.content = {"root": {"type": "root", "children": [block]}}
            post.draft.save()
            post.publish()

        # The host, the count, the posts, their tags, their images, the links of the site
        # and its account on Mastodon.
        with self.assertNumQueries(7):
            self.assertContains(self.get(), '<img src="/media/images/x.jpg"', 4)

    def words(self, path: str) -> str:
        """The text of the only post in a list."""

        [post] = re.findall(r"<article.*?</article>", self.get(path).text, re.DOTALL)
        return " ".join(unescape(strip_tags(post)).split())

    def test_the_line_below_a_text(self):
        reference = {"reference": "https://eve.example/", "reference_title": "Walk <1>"}
        tag = "Sea & sun"
        answer = "In reply to Walk <1>"
        cases: list[tuple[dict[str, Any], list[str]]] = [
            ({"kind": "article"}, ["1 minute read", tag]),
            ({"kind": "article"} | reference, ["1 minute read", answer, tag]),
            ({"kind": "note", "title": ""}, [tag]),
            ({"kind": "link", "reference_kind": "repost"} | reference, [tag]),
        ]
        for fields, expected in cases:
            with self.subTest(fields):
                post = self.published(**fields)
                post.set_tags(["Sea & sun"])
                Tag.objects.update(slug="sea")
                for path in ("/", "/tag/sea/"):
                    text = self.words(path)
                    self.assertEqual(text.partition("Text ")[2], " ".join(expected))
                    link = 'href="/tag/sea/" rel="tag">Sea &amp; sun</a>'
                    self.assertContains(self.get(path), link)
                post.delete()

        self.published(kind="note", draft__title="")
        self.assertTrue(self.words("/").endswith("Text"))

    def test_long_notes_fit_on_one_page(self):
        for _ in range(3):
            self.published(draft__title="", slug="", kind="note", text="&" * (MAX_HTML // 5 - 100))
        self.assertEqual(self.get().status_code, 200)


class EntryPageTest(BlogCase):
    def test_a_post_shows_its_public_state(self):
        post = self.published(draft__title="<Hello>", text="First & last")
        post.draft.title, post.draft.content = "Changed", written("changed")
        post.draft.save()

        response = self.get(f"/{post.address}/")
        self.assertContains(response, "&lt;Hello&gt;</h1>")
        self.assertContains(response, "<p>First &amp; last</p>")
        self.assertContains(response, 'datetime="2026-05-04T12:00:00+00:00"')
        self.assertNotContains(response, "hanged")

    def test_any_other_spelling_leads_to_the_address(self):
        post = self.published(code="k3f9")
        target = "/hello-k3f9/"
        for address in (post.code, f"old-title-{post.code}", f"hello-{post.code.upper()}"):
            with self.subTest(address):
                response = self.get(f"/{address}/")
                self.assertRedirects(response, target, 301, fetch_redirect_response=False)
                # A changed address may change back, which a redirect kept for good would hide.
                self.assertEqual(response["Cache-Control"], "max-age=3600")

    def test_what_is_not_public_does_not_exist(self):
        draft = make_entry(Post, site=self.site, slug="draft", draft__content=written("x"))
        later = self.published(date=timezone.now() + timedelta(hours=1))
        foreign = self.published(site=self.other)
        page = make_entry(Page, site=self.site, slug="about", draft__content=written("x"))
        for entry in (draft, later, foreign, page):
            with self.subTest(entry):
                self.assertEqual(self.get(f"/{entry.address}/").status_code, 404)
                self.assertEqual(self.get(f"/other-{entry.address}/").status_code, 404)

    def test_the_code_stands_alone_or_behind_a_hyphen(self):
        post = self.published()
        self.assertEqual(self.get(f"/hello{post.code}/").status_code, 404)

    def test_a_page_has_no_date(self):
        self.published(Page, draft__title="About", slug="about", text="Who I am")
        response = self.get("/about/")
        self.assertContains(response, "Who I am")
        self.assertNotContains(response, "<time")

    def test_only_pages_with_a_video_load_its_script(self):
        def loads(path: str) -> bool:
            return "js/embeds.mjs" in self.get(path).content.decode()

        self.site.language = "de"
        self.site.save()
        plain = self.published(text='data-provider="youtube"')
        self.assertFalse(loads(f"/{plain.address}/"))
        self.assertFalse(loads("/"))

        note = make_entry(Post, site=self.site, kind="note")
        note.draft.content = showing({"type": "embed", "url": "https://youtu.be/dQw4w9WgXcQ"})
        note.draft.save()
        note.publish()
        self.assertTrue(loads(f"/{note.address}/"))
        self.assertTrue(loads("/"))
        self.assertContains(self.get(), "Ein Klick lädt das Video von {name}.")
        self.assertFalse(loads("/archive/"))

    def test_only_pages_with_an_image_load_the_lightbox(self):
        def loads(path: str) -> bool:
            html = self.get(path).text
            self.assertEqual("css/lightbox.css" in html, "js/lightbox.mjs" in html)
            return "js/lightbox.mjs" in html

        self.site.language = "de"
        self.site.save()
        plain = self.published()
        self.assertFalse(loads(f"/{plain.address}/"))

        image = Image.objects.create(
            site=self.site, file="images/x.jpg", width=4, height=3, credit='Ada "<b>"'
        )
        note = make_entry(Post, site=self.site, kind="note")
        note.draft.content = showing({"type": "image", "image": image.pk})
        note.draft.save()
        note.publish()
        for path in (f"/{note.address}/", "/"):
            self.assertTrue(loads(path))
            self.assertContains(self.get(path), "Bild vergrößern")
        self.assertFalse(loads("/archive/"))

    def test_only_pages_with_code_load_the_button_that_copies_it(self):
        def loads(path: str) -> bool:
            html = self.get(path).text
            self.assertEqual("css/copy_code.css" in html, "js/copy_code.mjs" in html)
            return "js/copy_code.mjs" in html

        self.site.language = "de"
        self.site.save()
        plain = self.published()
        self.assertFalse(loads(f"/{plain.address}/"))

        note = make_entry(Post, site=self.site, kind="note")
        note.draft.content = showing({"type": "code", "children": []})
        note.draft.save()
        note.publish()
        for path in (f"/{note.address}/", "/"):
            self.assertTrue(loads(path))
            self.assertContains(self.get(path), 'data-copy="Code kopieren"')
        self.assertFalse(loads("/archive/"))

    def test_a_page_allows_only_the_servers_whose_videos_it_shows(self):
        def frames(path: str) -> list[str]:
            policy = self.get(path).headers["Content-Security-Policy"]
            directives = dict(part.strip().split(" ", 1) for part in policy.split(";"))
            self.assertNotIn("'self'", directives["script-src"])
            return directives["frame-src"].split()

        everywhere = settings.CONTENT_SECURITY_POLICY["frame-src"]
        self.assertIn("https://platform.twitter.com", everywhere)
        self.assertIn("https://embed.bsky.app", everywhere)
        videos = []
        for host in ("b.example", "a.example:8443"):
            post = make_entry(Post, site=self.site, kind="note")
            url = f"https://{host}/w/abc"
            post.draft.content = showing({"type": "embed", "url": url, "platform": "peertube"})
            post.draft.save()
            post.publish()
            videos.append(post)

        # A development .env turns DEBUG on, which sends the policy as report-only.
        with self.settings(SECURE_CSP=settings.CONTENT_SECURITY_POLICY):
            self.assertEqual(frames(f"/{videos[0].address}/"), [*everywhere, "https://b.example"])
            hosts = ["https://a.example:8443", "https://b.example"]
            self.assertEqual(frames("/"), [*everywhere, *hosts])
            self.assertEqual(frames("/archive/"), everywhere)

            # The original of a post is on the server of its author.
            post = make_entry(
                Post, site=self.site, kind="note", draft__content=showing(SOCIAL_POST)
            )
            post.publish()
            self.assertEqual(frames(f"/{post.address}/"), [*everywhere, "https://social.example"])

    def test_a_missing_slash_is_added(self):
        post = self.published()
        self.assertEqual(self.get(f"/{post.address}").status_code, 301)


class PageFrameTest(BlogCase):
    def test_a_missing_page_looks_like_the_blog(self):
        for path in ("/nothing/", "/a/b/c/", "/feed.txt"):
            with self.subTest(path):
                response = self.get(path)
                self.assertContains(response, "Page not found", status_code=404)
                self.assertContains(response, 'href="/"', status_code=404)
                self.assertContains(response, "ada", status_code=404)

    def test_the_blog_speaks_the_language_of_its_site(self):
        self.site.language, self.site.time_zone = "de", "Asia/Tokyo"
        self.site.save()
        post = self.published(date=datetime(2026, 5, 4, 20, tzinfo=UTC))
        response = self.client.get(
            f"/{post.address}/", headers={"host": "ada.example", "accept-language": "fr"}
        )
        self.assertContains(response, 'lang="de"')
        self.assertContains(response, "5. Mai 2026")
        self.assertEqual(response["Content-Language"], "de")

    def test_the_date_of_an_embedded_post_speaks_the_language_of_the_site(self):
        self.site.language, self.site.time_zone = "de", "Asia/Tokyo"
        self.site.ai_bots = Site.AIBots.SUPPORT
        self.site.save()
        post = make_entry(Post, site=self.site, kind="note", draft__content=showing(SOCIAL_POST))
        post.publish()

        for path in ("/", f"/{post.address}/", f"/{post.address}.md", "/feed.xml"):
            with self.subTest(path):
                response = self.client.get(
                    path, headers={"host": "ada.example", "accept-language": "fr"}
                )
                self.assertContains(response, "25. Dezember 2026")

    @override_settings(DEBUG=False)
    def test_readers_get_no_cookies(self):
        post = self.published()
        for path in ("/", f"/{post.address}/", "/nothing/"):
            with self.subTest(path):
                self.assertFalse(self.get(path).cookies)


class ThemeDataTest(BlogCase):
    def test_a_theme_receives_plain_values_only(self):
        # A request or a model would open the database to an uploaded theme.
        def check(value):
            if isinstance(value, dict):
                for each in value.values():
                    check(each)
            elif isinstance(value, list):
                for each in value:
                    check(each)
            else:
                self.assertIsInstance(value, str | int | datetime | None)

        post = self.published()
        post.set_tags(["Sea"])
        with mock.patch("chapisho.theme.Theme.render", return_value="") as render:
            for path in ("/", f"/{post.address}/", "/tag/sea/", "/archive/", "/nothing/"):
                self.get(path)
        self.assertEqual(render.call_count, 5)
        for call in render.call_args_list:
            check(call.args[1])
