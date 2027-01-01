# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a site shows around its posts: the description, its icon, the menu and the footer."""

import io
import json
import re
from base64 import b64decode
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, cast
from unittest import mock

from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse

from chapisho import cards, sharing
from chapisho.forms import SiteForm
from chapisho.models import Image, Link, Membership, Page, Post, Site, Tag, User
from tests.entries import make_entry
from tests.test_blog import BlogCase
from tests.test_content import document, paragraph
from tests.test_media import single
from tests.utils import SHIPPED_THEMES, image_file, without_classes
from model_bakery import baker
from PIL import Image as Pillow

SETTINGS = "/studio/sites/ada/settings/"
LOOK = f"{SETTINGS}look/"
CARDS = f"{SETTINGS}preview-images/"
MENUS = f"{SETTINGS}menus/"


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
        about = self.published(Page, draft__revision=1, draft__title="About me", slug="about")
        imprint = self.published(Page, draft__revision=1, draft__title="Imprint", slug="imprint")
        self.published()
        self.assertRedirects(self.add(page=about.pk), MENUS)
        self.add(title="Code", url="https://code.example/?a=1&b=2")
        self.add("footer", page=imprint.pk, title="Legal")

        for path in ("/", "/about/", "/nothing/"):
            with self.subTest(path=path):
                response = self.get(path)
                html = without_classes(response.text)
                self.assertIn('<a href="https://code.example/?a=1&amp;b=2">Code</a>', html)
                self.assertIn('<a href="/imprint/">Legal</a>', html)

        about_page = without_classes(self.get("/about/").text)
        self.assertIn('<a href="/about/" aria-current="page">About me</a>', about_page)
        self.assertIn('<a href="/about/">About me</a>', without_classes(self.get("/").text))
        imprint_page = without_classes(self.get("/imprint/").text)
        self.assertIn('<a href="/imprint/" aria-current="page">Legal</a>', imprint_page)
        self.assertNotContains(self.get("/", host="bob.example"), "Code")

    def test_a_page_appears_only_while_readers_can_open_it(self):
        page = make_entry(Page, site=self.site, draft__title="Secret plan", draft__revision=1)
        self.add(page=page.pk)
        self.assertNotContains(self.get(), "Secret plan")
        self.assertContains(self.client.get(MENUS), "Not published")

        page.draft.slug = "plan"
        page.publish()
        self.assertIn('<a href="/plan/">Secret plan</a>', without_classes(self.get().text))

        page.delete()
        self.assertFalse(Link.objects.exists())

    def test_a_link_follows_the_title_that_readers_see(self):
        page = self.published(Page, draft__revision=1, draft__title="Old", slug="about")
        self.add(page=page.pk)
        page.draft.title = "New"
        page.draft.save()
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
        foreign: Any = make_entry(Page, site=self.other, draft__title="Foreign", draft__revision=1)
        for fields, message in (
            ({}, "Choose a page or enter an address."),
            ({"url": "https://example.org"}, "This field is required."),
            ({"title": "A", "url": "javascript:alert(1)"}, "This is no address of a page."),
            ({"title": "A", "url": "java script:x"}, "This is no address of a page."),
            ({"title": "A", "url": "word"}, "This is no address of a page."),
            ({"title": "A", "page": foreign.pk}, "Select a valid choice."),
        ):
            with self.subTest(fields=fields):
                response = self.add(**fields)
                self.assertContains(response, message)
                self.assertEqual(response["HX-Push-Url"], MENUS)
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
            self.assertRedirects(self.post("move_link", link.pk, direction=direction), MENUS)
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
        self.assertEqual(self.client.post(f"{MENUS}other/").status_code, 404)


class CopyrightTest(LookCase):
    def test_the_footer_names_the_site_unless_it_has_a_line_of_its_own(self):
        self.published()
        fields = {"name": "Ada & Co", "language": "en", "time_zone": "UTC"}
        lines = {"": "© Ada &amp; Co", " 2019–2027 <b>Ada ": "© 2019–2027 &lt;b&gt;Ada"}
        for theme, line in product(SHIPPED_THEMES, lines):
            Site.objects.filter(pk=self.site.pk).update(theme=theme)
            with self.subTest(theme=theme, line=line):
                self.assertRedirects(
                    self.client.post(SETTINGS, fields | {"copyright": line}), SETTINGS
                )
                for path in ("/", "/hello/", "/missing/"):
                    footer = self.get(path).text.partition("<footer")[2]
                    self.assertIn(lines[line], footer)

    def test_a_locked_blog_tells_its_name_alone(self):
        self.published()
        fields = {"copyright": "Ada Lovelace", "password": make_password("fog")}
        Site.objects.filter(pk=self.site.pk).update(**fields)
        text = self.get().text
        self.assertIn("© ada", text)
        self.assertNotIn('href="/search/"', text)
        self.assertNotIn("Ada Lovelace", text)


class IconTest(LookCase):
    def upload(self, size: tuple[int, int] = (400, 300), kind: str = "JPEG", **options):
        return self.post("change_icon", icon=image_file(size, kind, **options))

    def address(self, side: int = 192) -> str:
        self.site.refresh_from_db()
        return self.site.icon.url.replace(".png", f"-{side}.png")

    def stored(self, side: int | None = None) -> Pillow.Image:
        self.site.refresh_from_db()
        name = self.site.icon.name
        path = name.replace(".png", f"-{side}.png") if side else name
        return Pillow.open(Path(settings.MEDIA_ROOT) / path)

    def test_every_page_names_it_whatever_the_theme_is(self):
        self.published(draft__title="Fog", slug="fog")
        self.assertNotContains(self.get(), 'rel="icon"')
        self.assertRedirects(self.upload(), SETTINGS)
        for name in SHIPPED_THEMES:
            Site.objects.filter(pk=self.site.pk).update(theme=name)
            for path in ("/", "/archive/", "/missing/"):
                with self.subTest(name=name, path=path):
                    text = self.get(path).text
                    for side in (64, 192):
                        start = f'<link rel="icon" type="image/png" sizes="{side}x{side}"'
                        self.assertIn(f'{start} href="{self.address(side)}">', text)
                    apple = f'<link rel="apple-touch-icon" href="{self.address(180)}">'
                    self.assertIn(apple, text)

    def test_browsers_that_ask_without_a_link(self):
        self.assertEqual(self.get("/favicon.ico").status_code, 404)
        self.upload()
        response = self.get("/favicon.ico")
        self.assertEqual((response.status_code, response["Location"]), (302, self.address(64)))

    def test_a_blog_with_a_password_keeps_it(self):
        self.upload()
        self.site.password = make_password("sea")
        self.site.save(update_fields=["password"])
        self.assertNotContains(self.get(), self.address())
        self.assertEqual(self.get("/favicon.ico").status_code, 404)

    def test_the_feeds_and_the_studio_show_it(self):
        self.published()
        self.assertNotIn("icon", self.get("/feed.json").json())
        self.assertNotContains(self.get("/feed.xml"), "<icon>")
        self.upload()
        small = f"http://ada.example{self.address(64)}"
        large = f"http://ada.example{self.site.icon.url}"
        feed = self.get("/feed.json").json()
        self.assertEqual((feed["icon"], feed["favicon"]), (large, small))
        self.assertContains(self.get("/feed.xml"), f"<icon>{small}</icon>")
        self.assertContains(self.client.get(f"{SETTINGS}look/"), self.address(64))

    def test_the_default_theme_shows_it_above_the_latest_posts(self):
        self.assertNotContains(self.get(), "<img")
        self.upload()
        self.assertIn(f'<img src="{self.address()}"', without_classes(self.get().text))
        description = json.dumps(document(paragraph("Coffee & cats")))
        data = {"name": "Ada", "description": description, "language": "en", "time_zone": "UTC"}
        self.client.post(SETTINGS, data)
        self.assertContains(self.get(), "Coffee &amp; cats")

        for day in range(11):
            self.published(draft__title=f"P{day}")
        self.assertNotContains(self.get("/page/2/"), "intro")

    def test_it_is_a_small_square_without_metadata(self):
        exif = Pillow.Exif()
        exif[0x010F] = "Camera"
        self.upload((800, 600), exif=exif)
        for side in (None, 192, 180, 64):
            with self.subTest(side=side):
                icon = self.stored(side)
                self.assertEqual((icon.format, icon.size), ("PNG", (side or 512, side or 512)))
                self.assertFalse(icon.getexif())

        # None of the media.
        self.assertFalse(Image.objects.exists())

    def test_a_small_one_is_not_enlarged(self):
        self.upload((150, 100))
        for side, stored in ((None, 100), (192, 100), (180, 100), (64, 64)):
            with self.subTest(side=side):
                self.assertEqual(self.stored(side).size, (stored, stored))

        self.assertIn(f'sizes="100x100" href="{self.address()}"', self.get().text)
        self.assertContains(self.client.get(SETTINGS), "has only 100 x 100 pixels")

        self.upload((512, 600))
        self.assertNotContains(self.client.get(SETTINGS), "has only")
        self.assertContains(self.client.get(SETTINGS), "at least 512 x 512 pixels")

    def test_one_from_before_the_sizes_serves_all(self):
        self.published()
        Site.objects.filter(pk=self.site.pk).update(icon="sites/x.png")
        text = self.get().text
        self.assertEqual(text.count('rel="icon"'), 1)
        self.assertIn('sizes="192x192" href="/media/sites/x.png"', text)
        self.assertIn('<link rel="apple-touch-icon" href="/media/sites/x.png">', text)

        feed = self.get("/feed.json").json()
        full = "http://ada.example/media/sites/x.png"
        self.assertEqual((feed["icon"], feed["favicon"]), (full, full))
        self.assertEqual(self.get("/favicon.ico")["Location"], "/media/sites/x.png")
        self.assertContains(self.client.get(SETTINGS), "has only 192 x 192 pixels")

    def test_a_logo_stays_transparent(self):
        buffer = io.BytesIO()
        logo = Pillow.new("RGBA", (300, 300), (0, 0, 0, 0))
        logo.paste((200, 0, 0, 255), (100, 100, 200, 200))
        logo.save(buffer, "PNG")
        self.post("change_icon", icon=SimpleUploadedFile("logo.png", buffer.getvalue()))
        for side in (None, 192, 64):
            with self.subTest(side=side):
                icon = self.stored(side)
                middle = icon.width // 2
                self.assertEqual(icon.getchannel("A").getpixel((0, 0)), 0)
                self.assertEqual(icon.getpixel((middle, middle)), (200, 0, 0, 255))

        # An iPhone would put black behind it.
        icon = self.stored(180)
        self.assertEqual((icon.mode, icon.getpixel((0, 0))), ("RGB", (255, 255, 255)))
        self.assertEqual(icon.getpixel((90, 90)), (200, 0, 0))

    def test_a_refused_one_keeps_the_old_one(self):
        self.upload()
        before = self.address()
        self.assertContains(self.upload((40, 30)), "at least 96 x 96")
        self.assertContains(self.post("change_icon"), "This field is required.")
        text = SimpleUploadedFile("a.png", b"text")
        self.assertContains(self.post("change_icon", icon=text), "This is no image")
        self.assertEqual(self.address(), before)

    def test_no_old_file_stays(self):
        folder = Path(settings.MEDIA_ROOT)
        with self.captureOnCommitCallbacks(execute=True):
            self.upload()
        with self.captureOnCommitCallbacks(execute=True):
            self.upload(red=90)
        icon = folder / str(Site.objects.get(pk=self.site.pk).icon)
        self.assertCountEqual(
            [file for file in folder.rglob("*") if file.is_file()],
            [icon, *(icon.with_stem(f"{icon.stem}-{side}") for side in (192, 180, 64))],
        )
        with self.captureOnCommitCallbacks(execute=True):
            self.assertRedirects(self.post("remove_icon"), SETTINGS)
        self.assertEqual([file for file in folder.rglob("*") if file.is_file()], [])
        self.assertNotContains(self.get(), 'rel="icon"')

        self.upload()
        with self.captureOnCommitCallbacks(execute=True):
            Site.objects.get(slug="ada").delete()
        self.assertEqual([file for file in folder.rglob("*") if file.is_file()], [])

    def test_the_settings_form_keeps_one_chosen_meanwhile(self):
        is_valid = SiteForm.is_valid

        def chosen_before(form):
            Site.objects.filter(pk=self.site.pk).update(icon="sites/x.png")
            return is_valid(form)

        with mock.patch.object(SiteForm, "is_valid", chosen_before):
            data = {"name": "New", "language": "en", "time_zone": "UTC"}
            self.assertRedirects(self.client.post(SETTINGS, data), SETTINGS)
        self.site.refresh_from_db()
        self.assertEqual((self.site.name, self.site.icon.name), ("New", "sites/x.png"))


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
            entry.draft.content = single(image)
            entry.draft.save()
            entry.publish()
            self.assertNotContains(self.get(f"/{entry.address}/"), "minute")
        self.assertNotContains(self.get(), "minute")


class CardSettingsTest(LookCase):
    def save(self, name: str = "card_settings", **fields):
        values = {"card_style": "lines", "card_palette": "pink", "card_label": "on"} | fields
        return self.post(name, **values)

    def example(self, **fields) -> Pillow.Image | None:
        """The image in the preview for these choices."""

        response = self.save("preview_card", **fields)
        self.assertEqual(response.status_code, 200)
        found = re.search(rb'src="data:image/jpeg;base64,([^"]+)"', response.content)
        return Pillow.open(io.BytesIO(b64decode(found[1]))) if found else None

    def test_the_choices_reach_the_blog(self):
        self.published(draft__title="Fog").set_tags(["Sea"])
        fields = {"card_style": "shapes", "card_palette": "teal"}
        self.assertRedirects(self.save(card_label="", **fields), CARDS)
        self.site.refresh_from_db()

        for card in (
            sharing.entry_card(self.site, Post.objects.get()),
            sharing.tag_card(self.site, Tag.objects.get()),
            sharing.site_card(self.site),
        ):
            with self.subTest(card=card):
                self.assertEqual((card.style, card.palette, card.label), ("shapes", "teal", ""))
        self.save()
        self.site.refresh_from_db()
        self.assertEqual(sharing.entry_card(self.site, Post.objects.get()).label, "ada")

    def test_cards_draws_every_choice(self):
        self.assertEqual(set(Site.CardStyle.values), set(cards.STYLES))
        self.assertEqual(set(Site.CardPalette.values), set(cards.PALETTES))

    def test_the_preview_shows_choices_that_nobody_saved(self):
        self.published(draft__title="Fog")
        first, second = self.example(), self.example(card_style="shapes")
        assert first and second
        self.assertEqual(first.size, cards.SIZE)
        self.assertNotEqual(first.tobytes(), second.tobytes())
        self.site.refresh_from_db()
        self.assertEqual(self.site.card_style, "lines")

    def test_an_own_background(self):
        fields = {"card_style": "background"}
        self.assertIsNone(self.example(**fields))
        self.assertContains(self.save(**fields), "Choose an image.")

        example = self.example(background=image_file((1300, 700)), **fields)
        assert example
        # The colours of image_file(), a little darker.
        red, _green, blue = cast(cards.Color, example.getpixel((1100, 20)))
        self.assertTrue(red < 20 and 60 < blue < 160)
        self.assertFalse(Image.objects.exists())

        self.save(background=image_file((1300, 700)), **fields)
        self.site.refresh_from_db()
        image = Image.objects.get()
        self.assertEqual(self.site.card_background, image)
        self.assertEqual(sharing.site_card(self.site).background, image.file.name)
        # The next save needs no file.
        self.assertRedirects(self.save(**fields), CARDS)
        self.assertIsNotNone(self.example(**fields))

        url = reverse("trash_images", args=["ada"])
        self.client.post(url, {"selected": image.pk})
        self.assertTrue(Image.objects.exists())
        self.save()
        self.client.post(url, {"selected": image.pk})
        self.assertFalse(Image.objects.all().kept().exists())

    def test_a_background_comes_back_with_its_style(self):
        fields = {"card_style": "background"}
        self.save(background=image_file((1300, 700)), **fields)
        image = Image.objects.get()
        self.save()
        self.client.post(reverse("trash_images", args=["ada"]), {"selected": image.pk})
        self.assertFalse(Image.objects.all().kept().exists())

        self.assertRedirects(self.save(**fields), CARDS)
        self.assertEqual(Image.objects.all().kept().get(), image)

    def test_an_unusable_background_says_why(self):
        small, broken = image_file((300, 200)), SimpleUploadedFile("a.jpg", b"nothing")
        for file, message in (
            (small, "The image needs at least 600 x 315 pixels."),
            (broken, "This is no image that a blog can show."),
        ):
            with self.subTest(message=message):
                for name in ("card_settings", "preview_card"):
                    file.seek(0)
                    response = self.save(name, card_style="background", background=file)
                    self.assertContains(response, message)
                    self.assertNotContains(response, "Choose an image.")
        self.assertFalse(Image.objects.exists())

    def test_a_file_counts_only_for_an_own_background(self):
        # The page hides the field and its errors with every other style.
        broken = SimpleUploadedFile("a.jpg", b"nothing")
        self.assertRedirects(self.save(background=broken, card_palette="blue"), CARDS)
        self.save(background=image_file((1300, 700)))
        self.assertFalse(Image.objects.exists())

    def test_a_lost_background_gives_way_to_lines(self):
        self.save(card_style="background", background=image_file((1300, 700)))
        Image.objects.all().delete()
        self.site.refresh_from_db()
        self.assertEqual(sharing.site_card(self.site).style, "lines")

    def test_only_admins_choose(self):
        Membership.objects.filter(user=self.admin).update(role="editor")
        for name in ("card_settings", "preview_card"):
            self.assertEqual(self.save(name).status_code, 403)
