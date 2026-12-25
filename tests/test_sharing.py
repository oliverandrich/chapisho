# SPDX-License-Identifier: AGPL-3.0-or-later
"""What other sites and search engines learn about a blog."""

from datetime import timedelta
from html.parser import HTMLParser
from xml.etree import ElementTree

from django.test import TestCase, override_settings
from django.utils import timezone

from chapisho.models import Image, Page, Post
from tests.test_blog import DAY, BlogCase
from tests.test_media import showing, single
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


class MetaTest(BlogCase):
    def meta(self, path: str) -> dict[str, str | None]:
        parser = MetaParser()
        parser.feed(self.get(path).content.decode())
        parser.found.pop("viewport")
        return parser.found

    def image(self, name="x.jpg") -> Image:
        return Image.objects.create(site=self.site, file=f"images/{name}", width=1600, height=900)

    def test_a_post_describes_itself(self):
        image = self.image()
        post = Post(site=self.site, title='The "Sea" & I', slug="sea")
        post.content = showing(
            {"type": "paragraph", "children": [{"type": "text", "text": "word " * 100}]},
            {"type": "gallery", "images": [{"image": 0}, {"image": image.pk, "alt": "Waves"}]},
            {"type": "image", "image": self.image("later.jpg").pk},
        )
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
        self.assertEqual(meta["og:image"], "http://ada.example/media/images/x.jpg")
        self.assertEqual((meta["og:image:width"], meta["og:image:alt"]), ("1600", "Waves"))
        self.assertEqual(meta["twitter:card"], "summary_large_image")

    def test_a_post_without_an_image_shows_the_picture_of_the_site(self):
        self.site.picture = self.image("me.png")
        self.site.save()
        post = self.published()
        meta = self.meta(f"/{post.address}/")
        self.assertEqual(meta["og:image"], "http://ada.example/media/images/me.png")
        # A portrait would be cut to a wide strip.
        self.assertEqual(meta["twitter:card"], "summary")

    def test_an_image_that_other_sites_cannot_show_is_passed_over(self):
        post = Post(site=self.site, title="AVIF", content=single(self.image("x.avif")))
        post.publish()
        self.assertNotIn("og:image", self.meta(f"/{post.address}/"))

        self.site.picture = self.image("me.png")
        self.site.save()
        meta = self.meta(f"/{post.address}/")
        self.assertEqual(meta["og:image"], "http://ada.example/media/images/me.png")

        later = {"type": "image", "image": self.image("later.jpg").pk}
        post.content["root"]["children"].append(later)
        post.publish()
        meta = self.meta(f"/{post.address}/")
        self.assertEqual(meta["og:image"], "http://ada.example/media/images/later.jpg")

    def test_a_note_without_a_title_has_one_for_others(self):
        note = self.published(title="", slug="", kind="note", text="Just a thought")
        meta = self.meta(f"/{note.address}/")
        self.assertEqual(meta["og:title"], "Just a thought")

    def test_lists_and_pages(self):
        self.site.tagline = "Coffee & cats"
        self.site.save()
        for number in range(11):
            self.published(title=f"P{number}")
        self.published(Page, title="About", slug="about")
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
        self.published(Page, title="About", slug="about")
        self.published(title="Later", date=timezone.now() + timedelta(days=1))
        Post.objects.create(site=self.site, title="Draft")
        foreign = Post(site=self.other, title="Foreign", content=written("Text"))
        foreign.publish()

        response = self.get("/sitemap.xml")
        self.assertEqual(response["Content-Type"], "application/xml")
        space = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
        found = {
            each.findtext(f"{space}loc"): each.findtext(f"{space}lastmod")
            for each in ElementTree.fromstring(response.content)
        }
        post.refresh_from_db()
        assert post.public_updated_at
        self.assertEqual(
            set(found),
            {
                "http://ada.example/",
                f"http://ada.example/{post.address}/",
                "http://ada.example/about/",
            },
        )
        self.assertEqual(
            found[f"http://ada.example/{post.address}/"], post.public_updated_at.isoformat()
        )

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
