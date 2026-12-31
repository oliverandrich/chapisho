# SPDX-License-Identifier: AGPL-3.0-or-later
"""What other sites and search engines learn about a blog."""

from datetime import timedelta
from html.parser import HTMLParser
from xml.etree import ElementTree

from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from chapisho.models import Image, Page, Post
from tests.entries import make_entry
from tests.test_blog import DAY, BlogCase
from tests.test_content import document, paragraph
from tests.test_media import showing
from tests.test_writing import written


class MetaParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.found: dict[str, str | None] = {}

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "meta" and (name := values.get("name") or values.get("property")):
            self.found[name] = values.get("content")
        if tag == "link" and values.get("rel") == "canonical":
            self.found["canonical"] = values.get("href")


class MetaCase(BlogCase):
    def meta(self, path: str) -> dict[str, str | None]:
        parser = MetaParser()
        parser.feed(self.get(path).content.decode())
        parser.found.pop("viewport")
        return parser.found


class MetaTest(MetaCase):
    def image(self, name="x.jpg") -> Image:
        return Image.objects.create(site=self.site, file=f"images/{name}", width=1600, height=900)

    def test_a_post_describes_itself(self):
        image = self.image()
        Image.objects.filter(pk=image.pk).update(alt="Waves")
        post = make_entry(Post, site=self.site, draft__title='The "Sea" & I', slug="sea")
        post.draft.content = showing(
            {"type": "paragraph", "children": [{"type": "text", "text": "word " * 100}]},
            {"type": "gallery", "images": [{"image": 0}, {"image": image.pk}]},
            {"type": "image", "image": self.image("later.jpg").pk},
        )
        post.draft.save()
        post.publish(DAY)

        meta = self.meta(f"/{post.address}/?utm_source=x")
        url = f"http://ada.example/{post.address}/"
        self.assertEqual((meta["canonical"], meta["og:url"]), (url, url))
        self.assertEqual(meta["og:type"], "article")
        self.assertEqual(meta["og:title"], 'The "Sea" & I')
        self.assertEqual(meta["og:site_name"], "ada")
        self.assertEqual(meta["og:description"], meta["description"])
        self.assertTrue(100 < len(str(meta["description"])) <= 200)
        self.assertEqual(meta["article:published_time"], "2026-05-04T12:00:00+00:00")
        self.assertEqual((meta["og:image:width"], meta["og:image:alt"]), ("1200", "Waves"))
        self.assertEqual(meta["twitter:card"], "summary_large_image")

    def test_the_author_may_write_the_texts_for_others(self):
        for model, title in ((Post, "Hello"), (Post, ""), (Page, "Hello")):
            with self.subTest(model=model, title=title):
                texts = {"share_title": "Look here", "share_description": "A <short> one"}
                entry = self.published(
                    model, draft__title=title, slug="own", draft__excerpt="Long", **texts
                )
                meta = self.meta(f"/{entry.address}/")
                self.assertEqual((meta["og:title"], meta["og:image:alt"]), ("Look here",) * 2)
                self.assertEqual(meta["description"], "A <short> one")
                self.assertEqual(meta["og:description"], "A <short> one")

                # The page itself keeps its own words.
                page = self.get(f"/{entry.address}/").content.decode().partition("</head>")[2]
                self.assertNotIn("Look here", page)
                self.assertNotIn("&lt;short&gt;", page)
                self.assertIn("Long", page)

    def test_a_note_without_a_title_has_one_for_others(self):
        note = self.published(draft__title="", slug="", kind="note", text="Just a thought")
        meta = self.meta(f"/{note.address}/")
        self.assertEqual(meta["og:title"], "Just a thought")

    def test_lists_and_pages(self):
        self.site.description = document(paragraph("Coffee & cats"))
        self.site.save()
        for number in range(11):
            self.published(draft__title=f"P{number}")
        self.published(Page, draft__title="About", slug="about")
        self.published().set_tags(["Sea"])
        self.assertEqual(self.meta("/tag/sea/")["og:title"], "Sea")

        meta = self.meta("/")
        self.assertEqual((meta["og:type"], meta["og:title"]), ("website", "ada"))
        self.assertEqual(meta["description"], "Coffee & cats")
        self.assertEqual(self.meta("/page/2/")["canonical"], "http://ada.example/page/2/")
        meta = self.meta("/about/")
        self.assertEqual((meta["og:type"], meta["og:title"]), ("website", "About"))
        self.assertNotIn("article:published_time", meta)

    def test_a_missing_page_describes_nothing(self):
        self.assertEqual(self.meta("/nothing/"), {})


class CrawlerTest(BlogCase):
    def test_the_sitemap_lists_what_readers_may_see(self):
        post = self.published()
        self.published(Page, draft__title="About", slug="about")
        self.published(draft__title="Later", date=timezone.now() + timedelta(days=1))
        make_entry(Post, site=self.site, draft__title="Draft")
        foreign = make_entry(
            Post, site=self.other, draft__title="Foreign", draft__content=written("Text")
        )
        foreign.publish()

        response = self.get("/sitemap.xml")
        self.assertEqual(response["Content-Type"], "application/xml")
        space = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
        found = {
            each.findtext(f"{space}loc"): each.findtext(f"{space}lastmod")
            for each in ElementTree.fromstring(response.content)
        }
        post.refresh_from_db()
        assert post.updated_at
        self.assertEqual(
            set(found),
            {
                "http://ada.example/",
                f"http://ada.example/{post.address}/",
                "http://ada.example/about/",
            },
        )
        day = timezone.localtime(post.updated_at).date()
        self.assertEqual(found[f"http://ada.example/{post.address}/"], day.isoformat())

    def test_the_sitemap_reads_each_entry_once_and_no_text(self):
        self.published()
        self.published(Page, draft__title="Hello", slug="hello")
        with CaptureQueriesContext(connection) as few:
            self.get("/sitemap.xml")
        for table in ("chapisho_post", "chapisho_page"):
            queries = [each["sql"] for each in few if f'FROM "{table}"' in each["sql"]]
            self.assertEqual(len(queries), 1, queries)
            self.assertNotIn("title", queries[0])

        for number in range(5):
            self.published(draft__title=f"P{number}")
            self.published(Page, draft__title=f"S{number}", slug=f"s{number}")
        with self.assertNumQueries(len(few)):
            self.assertEqual(self.get("/sitemap.xml").text.count("<loc>"), 13)

    def test_robots_find_the_sitemap(self):
        response = self.get("/robots.txt")
        self.assertEqual(response["Content-Type"], "text/plain")
        text = response.content.decode()
        self.assertIn("Sitemap: http://ada.example/sitemap.xml\n", text)
        self.assertNotIn("Disallow: /", text)


class StudioTest(TestCase):
    @override_settings(ROOT_URLCONF="chapisho.urls")
    def test_robots_stay_out_of_the_studio(self):
        response = self.client.get("/robots.txt")
        self.assertEqual(response.content, b"User-agent: *\nDisallow: /\n")
