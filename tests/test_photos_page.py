# SPDX-License-Identifier: AGPL-3.0-or-later
"""The page with all photos of a blog."""

import re
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest import mock

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from chapisho import blog, theme
from chapisho.models import Image, Link, Membership, Page, Post, Site
from tests.entries import make_entry
from tests.test_blog import DAY, BlogCase
from tests.test_content import paragraph
from tests.test_media import showing
from tests.test_page_files import PageFilesCase
from tests.test_writing import WritingCase


def image_block(image: Image) -> dict[str, Any]:
    return {"type": "image", "image": image.pk}


def gallery(*images: Image) -> dict[str, Any]:
    return {"type": "gallery", "images": [{"image": image.pk} for image in images]}


class PhotosCase(BlogCase):
    def image(self, name: str, **fields: Any) -> Image:
        values = {"site": self.site, "file": f"images/{name}.jpg", "width": 4, "height": 3}
        return Image.objects.create(**values | fields)

    def showing(self, *blocks: dict[str, Any], date: datetime = DAY, **fields: Any) -> Post:
        post = make_entry(Post, **{"site": self.site, "draft__content": showing(*blocks)} | fields)
        post.publish(date)
        return post

    def shown(self, path: str = "/photos/") -> list[tuple[str, str]]:
        """The address and the name of the image in each link."""

        html = self.get(path).text
        pattern = r'<a [^>]*href="([^"]*)"[^>]*>\s*<picture.*?src="/media/images/(\w+)\.jpg"'
        return re.findall(pattern, html, re.DOTALL)


class PhotosTest(PhotosCase):
    def test_every_image_leads_to_its_post(self):
        a, b, c, d = (self.image(name) for name in "abcd")
        old = self.showing(image_block(a), kind="article", draft__title="Old")
        new = self.showing(
            paragraph("Text"), gallery(b, c), image_block(d), date=DAY + timedelta(days=1)
        )

        there, here = f"/{old.address}/", f"/{new.address}/"
        expected = [(here, "b"), (here, "c"), (here, "d"), (there, "a")]
        for name in theme.names():
            with self.subTest(theme=name):
                Site.objects.filter(pk=self.site.pk).update(theme=name)
                self.assertEqual(self.shown(), expected)
                self.assertNotContains(self.get("/photos/"), "data-lightbox")
        self.site.refresh_from_db()
        self.assertEqual(self.site.theme_error, "")

    def test_an_image_leads_to_the_newest_post_with_it(self):
        image = self.image("a")
        self.showing(image_block(image))
        newest = self.showing(
            image_block(image), gallery(image, image), date=DAY + timedelta(days=1)
        )
        self.assertEqual(self.shown(), [(f"/{newest.address}/", "a")])

    def test_what_stays_out(self):
        image = self.image("a")
        block = image_block(image)
        video = {"type": "embed", "url": "https://youtu.be/dQw4w9WgXcQ", "image": image.pk}
        self.showing(paragraph("Text"), video)
        self.showing(paragraph("Text"), draft__cover={"image": image.pk})
        self.showing(block, date=datetime(2999, 1, 1, tzinfo=UTC))
        self.showing(block, site=self.other)
        make_entry(Post, site=self.site, draft__title="Draft", draft__content=showing(block))
        hidden = self.showing(block)
        hidden.set_unlisted(is_unlisted=True)
        hidden.save()
        page = make_entry(
            Page, site=self.site, draft__title="About", slug="about", draft__content=showing(block)
        )
        page.publish(DAY)

        self.assertEqual(self.shown(), [])
        self.assertContains(self.get("/photos/"), "Nothing here yet.")

    def test_the_images_stand_under_their_year(self):
        # In Berlin, the new year has begun.
        party = datetime(2024, 12, 31, 23, 30, tzinfo=UTC)
        self.showing(image_block(self.image("a")), date=party)
        self.showing(image_block(self.image("b")), date=datetime(2024, 5, 1, tzinfo=UTC))
        self.site.time_zone = "Europe/Berlin"
        self.site.save()

        html = self.get("/photos/").text
        order = ["2025</h2>", "/a.jpg", "2024</h2>", "/b.jpg"]
        places = [html.index(each) for each in order]
        self.assertEqual(places, sorted(places))

    def test_a_link_has_a_name(self):
        self.showing(image_block(self.image("a", alt="A <grey> sea")), draft__title="Fog")
        self.showing(image_block(self.image("b")), draft__title="Storm")
        self.showing(image_block(self.image("c")))
        for name in theme.names():
            Site.objects.filter(pk=self.site.pk).update(theme=name)
            html = self.get("/photos/").text
            for alt in ("A &lt;grey&gt; sea", "Storm", "Photo"):
                with self.subTest(theme=name, alt=alt):
                    self.assertIn(f'alt="{alt}"', html)

    def test_many_images_have_pages(self):
        images = [self.image(f"n{number}") for number in range(5)]
        post = self.showing(gallery(*images))
        address = f"/{post.address}/"
        with mock.patch.object(blog, "PER_PHOTOS_PAGE", 3):
            self.assertEqual(self.shown(), [(address, f"n{number}") for number in range(3)])
            self.assertContains(self.get("/photos/"), 'href="/photos/page/2/"')
            self.assertEqual(self.shown("/photos/page/2/"), [(address, "n3"), (address, "n4")])
            self.assertContains(self.get("/photos/page/2/"), 'href="/photos/"')
            self.assertEqual(self.get("/photos/page/3/").status_code, 404)
            self.assertEqual(self.get("/photos/page/1/")["Location"], "/photos/")

    def test_a_full_page_stays_within_the_budget_of_a_theme(self):
        images = [
            self.image(f"n{number}", alt="A long description of the sea. " * 12)
            for number in range(blog.PER_PHOTOS_PAGE)
        ]
        for image in images:
            self.showing(image_block(image), draft__title="A long title " * 10)
        for name in theme.names():
            with self.subTest(theme=name):
                Site.objects.filter(pk=self.site.pk).update(theme=name, theme_error="")
                self.assertEqual(len(self.shown()), blog.PER_PHOTOS_PAGE)
                self.site.refresh_from_db()
                self.assertEqual(self.site.theme_error, "")

    def test_more_posts_need_no_more_queries(self):
        def count() -> int:
            with CaptureQueriesContext(connection) as queries:
                self.get("/photos/")
            return len(queries)

        counts = []
        for name in "abc":
            self.showing(image_block(self.image(name)))
            counts.append(count())
        self.assertEqual(len(set(counts)), 1)

    def test_a_page_keeps_the_address_it_had_before(self):
        page = make_entry(
            Page,
            site=self.site,
            draft__title="My pictures",
            slug="photos",
            draft__content=showing(),
        )
        page.publish(DAY)
        self.assertContains(self.get("/photos/"), "My pictures")
        self.assertTrue(make_entry(Page, site=self.site).is_taken("photos"))


class PhotosLinkTest(WritingCase):
    def test_a_menu_links_to_the_photos(self):
        self.sign_in(Membership.Role.ADMIN)
        Site.objects.filter(pk=self.site.pk).update(language="de")
        self.client.post(reverse("add_link", args=["ada", "menu"]), {"menu-page": "photos"})
        link = Link.objects.get()
        self.assertEqual((link.url, link.page, link.title), ("/photos/", None, "Fotos"))


class PhotoFilesTest(PageFilesCase):
    def test_each_page_is_a_file(self):
        images = [
            Image.objects.create(site=self.site, file=f"images/{n}.jpg", width=4, height=3)
            for n in range(5)
        ]
        with mock.patch.object(blog, "PER_PHOTOS_PAGE", 3):
            self.update()
            self.assertIn("photos/index.html", self.names())
            self.assertNotIn("photos/page/2/index.html", self.names())

            make_entry(Post, site=self.site, draft__content=showing(gallery(*images))).publish(DAY)
            self.update()
            self.assertIn("photos/page/2/index.html", self.names())
            self.assertNotIn("photos/page/3/index.html", self.names())
