# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a site shows around its posts: the tagline, its picture, the menu and the footer."""

from tempfile import TemporaryDirectory
from typing import Any
from unittest import mock

from django.test import override_settings
from django.urls import reverse

from chapisho import images
from chapisho.forms import SiteForm
from chapisho.models import Image, Link, Membership, Page, Site, User
from tests.test_blog import BlogCase
from tests.test_media import single
from tests.utils import image_file
from model_bakery import baker

SETTINGS = "/sites/ada/settings/"


class LookCase(BlogCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        media = override_settings(MEDIA_ROOT=directory.name)
        media.enable()
        self.addCleanup(media.disable)

        self.admin = baker.make(User)
        baker.make(Membership, user=self.admin, site=self.site, role="admin")
        self.client.force_login(self.admin)

    def post(self, name: str, *args, **fields):
        return self.client.post(reverse(name, args=["ada", *args]), fields)

    def titles(self, place: str = "menu") -> list[str]:
        return [link.title for link in Link.objects.filter(site=self.site, place=place)]


class LinksTest(LookCase):
    def add(self, place: str = "menu", **fields):
        return self.post("add_link", place, **{f"{place}-{key}": fields[key] for key in fields})

    def test_menu_and_footer_appear_on_every_page_of_the_blog(self):
        about = self.published(Page, revision=1, title="About me", slug="about")
        imprint = self.published(Page, revision=1, title="Imprint", slug="imprint")
        self.published()
        self.assertRedirects(self.add(page=about.pk), SETTINGS)
        self.add(title="Code", url="https://code.example/?a=1&b=2")
        self.add("footer", page=imprint.pk, title="Legal")

        for path in ("/", "/about/", "/nothing/"):
            with self.subTest(path=path):
                response = self.get(path)
                self.assertContains(
                    response,
                    '<a href="https://code.example/?a=1&amp;b=2">Code</a>',
                    html=True,
                    status_code=response.status_code,
                )
                self.assertContains(
                    response,
                    '<a href="/imprint/">Legal</a>',
                    html=True,
                    status_code=response.status_code,
                )

        self.assertContains(
            self.get("/about/"), '<a href="/about/" aria-current="page">About me</a>'
        )
        self.assertContains(self.get("/"), '<a href="/about/">About me</a>')
        self.assertNotContains(self.get("/", host="bob.example"), "Code")

    def test_a_page_appears_only_while_readers_can_open_it(self):
        page = Page.objects.create(site=self.site, title="Secret plan", revision=1)
        self.add(page=page.pk)
        self.assertNotContains(self.get(), "Secret plan")
        self.assertContains(self.client.get(SETTINGS), "Not published")

        page.slug = "plan"
        page.publish()
        self.assertContains(self.get(), '<a href="/plan/">Secret plan</a>')

        page.delete()
        self.assertFalse(Link.objects.exists())

    def test_a_link_follows_the_title_that_readers_see(self):
        page = self.published(Page, revision=1, title="Old", slug="about")
        self.add(page=page.pk)
        page.title = "New"
        page.save()
        self.assertContains(self.get(), ">Old</a>")

    def test_addresses_are_completed(self):
        for typed, stored in (
            ("example.org/a", "https://example.org/a"),
            ("ada@example.org", "mailto:ada@example.org"),
            ("/tag/travel/", "/tag/travel/"),
            ("http://example.org", "http://example.org"),
            ("mailto:ada@example.org", "mailto:ada@example.org"),
        ):
            with self.subTest(typed=typed):
                self.add(title="Link", url=typed)
                self.assertEqual(Link.objects.latest("pk").url, stored)

    def test_an_unusable_link_says_why(self):
        foreign = Page.objects.create(site=self.other, title="Foreign", revision=1)
        own = Page.objects.create(site=self.site, title="Own", revision=1)
        for fields, message in (
            ({}, "Choose a page or enter an address."),
            ({"title": "A", "page": own.pk, "url": "/x/"}, "Choose a page or enter an address."),
            ({"url": "https://example.org"}, "This field is required."),
            ({"title": "A", "url": "javascript:alert(1)"}, "This is no address of a page."),
            ({"title": "A", "url": "java script:x"}, "This is no address of a page."),
            ({"title": "A", "url": "word"}, "This is no address of a page."),
            ({"title": "A", "page": foreign.pk}, "Select a valid choice."),
        ):
            with self.subTest(fields=fields):
                response = self.add(**fields)
                self.assertContains(response, message)
                self.assertEqual(response["HX-Push-Url"], SETTINGS)
                self.assertNotContains(response, "Foreign")
        self.assertFalse(Link.objects.exists())

    def test_links_change_their_order(self):
        for title in "ABC":
            self.add(title=title, url="/")
        self.add("footer", title="F", url="/")
        a, b, c = Link.objects.filter(place="menu")

        for link, direction, order in (
            (c, "up", "ACB"),
            (a, "down", "CAB"),
            (c, "up", "CAB"),
            (b, "down", "CAB"),
        ):
            self.assertRedirects(self.post("move_link", link.pk, direction=direction), SETTINGS)
            self.assertEqual("".join(self.titles()), order)

        self.post("delete_link", a.pk)
        self.add(title="D", url="/")
        self.assertEqual("".join(self.titles()), "CBD")
        self.assertEqual(self.titles("footer"), ["F"])

    def test_the_links_of_another_site_are_out_of_reach(self):
        link = Link.objects.create(site=self.other, place="menu", title="Theirs", url="/")
        for name in ("move_link", "delete_link"):
            self.assertEqual(self.post(name, link.pk, direction="up").status_code, 404)
        self.assertTrue(Link.objects.filter(pk=link.pk).exists())
        self.assertEqual(self.client.post("/sites/ada/links/other/").status_code, 404)


class PictureTest(LookCase):
    def upload(self, **options):
        return self.post("change_picture", picture=image_file(**options))

    def test_the_start_page_shows_tagline_and_picture(self):
        self.assertNotContains(self.get(), "intro")
        data = {"name": "Ada", "tagline": "Coffee & cats", "language": "en", "time_zone": "UTC"}
        self.client.post(SETTINGS, data)
        self.assertRedirects(self.upload(), SETTINGS)
        picture = Image.objects.get()
        self.assertContains(self.get(), "Coffee &amp; cats")
        self.assertContains(self.get(), f'src="{picture.file.url}"')
        self.assertContains(self.client.get(SETTINGS), picture.file.url)

        for day in range(11):
            self.published(title=f"P{day}")
        self.assertNotContains(self.get("/page/2/"), "Coffee")

    def test_a_picture_alone_is_shown_too(self):
        self.upload()
        self.assertContains(self.get(), Image.objects.get().file.url)

    def test_the_picture_stays_until_the_site_drops_it(self):
        self.upload()
        image = Image.objects.get()
        self.assertContains(self.client.get("/sites/ada/media/"), "In use")
        self.post("delete_image", image.pk)
        self.assertTrue(Image.objects.exists())

        self.assertRedirects(self.post("remove_picture"), SETTINGS)
        self.assertNotContains(self.get(), image.file.url)
        self.post("delete_image", image.pk)
        self.assertFalse(Image.objects.exists())

    def test_a_refused_picture_keeps_the_old_one(self):
        self.upload()
        with mock.patch.object(images, "MAX_BYTES", 10):
            response = self.upload()
        self.assertContains(response, "larger than")
        self.assertEqual(Image.objects.count(), 1)
        self.assertContains(self.get(), Image.objects.get().file.url)

    def test_the_button_without_a_file_changes_nothing(self):
        self.upload()
        self.assertContains(self.post("change_picture"), "This field is required.")
        self.assertContains(self.get(), Image.objects.get().file.url)

    def test_the_settings_form_keeps_a_picture_chosen_meanwhile(self):
        image = Image.objects.create(site=self.site, file="images/x.jpg", width=4, height=3)
        is_valid = SiteForm.is_valid

        def chosen_before(form):
            Site.objects.filter(pk=self.site.pk).update(picture=image)
            return is_valid(form)

        with mock.patch.object(SiteForm, "is_valid", chosen_before):
            data = {"name": "New", "language": "en", "time_zone": "UTC"}
            self.assertRedirects(self.client.post(SETTINGS, data), SETTINGS)
        self.site.refresh_from_db()
        self.assertEqual((self.site.name, self.site.picture), ("New", image))

    def test_a_deleted_site_takes_its_picture_along(self):
        self.upload()
        Site.objects.get(slug="ada").delete()
        self.assertFalse(Image.objects.exists())


class ReadingTimeTest(LookCase):
    def test_articles_name_their_reading_time(self):
        for text, minutes in (
            ("word " * 20, "1 minute"),
            ("word " * 1000, "5 minute"),
            ("漢字" * 1000, "4 minute"),
        ):
            with self.subTest(minutes=minutes):
                entry = self.published(text=text)
                for path in ("/", f"/{entry.address}/"):
                    self.assertContains(self.get(path), minutes)
                entry.delete()

    def test_notes_and_photos_name_none(self):
        image = Image.objects.create(site=self.site, file="images/x.jpg", width=4, height=3)
        kinds: list[dict[str, Any]] = [{"kind": "note", "title": ""}, {"kind": "photo"}]
        for fields in kinds:
            entry = self.published(**fields)
            entry.content = single(image)
            entry.publish()
            self.assertNotContains(self.get(f"/{entry.address}/"), "minute")
        self.assertNotContains(self.get(), "minute")
