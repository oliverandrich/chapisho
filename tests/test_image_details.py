# SPDX-License-Identifier: AGPL-3.0-or-later
"""The name and the texts of an image, which the media page edits."""

import unicodedata
from datetime import timedelta
from typing import Any

from django.urls import reverse
from django.utils import timezone
from model_bakery import baker

from chapisho import images
from chapisho.models import Image, Page, Post, Site, User
from chapisho.rights import Access
from tests.entries import make_entry
from tests.test_image_texts import ALT, CREDIT, STATEMENT, packet
from tests.test_media import single
from tests.test_writing import Role, WritingCase
from tests.utils import image_file

TEXTS = {
    "name": "sea.jpg",
    "alt": "Waves at dusk",
    "credit": "Jane Doe",
    "credit_url": "https://unsplash.com/@jane",
}


class ImageCase(WritingCase):
    def image(self, **fields) -> Image:
        values: dict[str, Any] = {"site": self.site, "file": "x.jpg", "width": 40, "height": 30}
        return baker.make(Image, **(values | fields))

    def address(self, image: Image, query: str = "") -> str:
        return reverse("edit_image", args=["ada", image.pk]) + query

    def change(self, image: Image, query: str = "", headers: Any = None, **fields: str):
        return self.client.post(self.address(image, query), TEXTS | fields, headers=headers)


class ImageDetailsTest(ImageCase):
    def errors(self, response) -> dict:
        self.assertEqual(response.status_code, 200)
        return dict(response.context["form"].errors)

    def test_the_texts_are_saved(self):
        self.sign_in(Role.EDITOR)
        image = self.image(name="x")
        response = self.change(image, "?q=x&page=2", alt=" Waves\n at  dusk ")
        self.assertRedirects(response, reverse("media", args=["ada"]) + "?q=x&page=2")
        image.refresh_from_db()
        self.assertEqual({name: getattr(image, name) for name in TEXTS}, TEXTS)

        page = self.client.get(self.address(image))
        for text in TEXTS.values():
            self.assertContains(page, text)

    def test_the_editor_gets_the_image_and_no_page(self):
        self.sign_in(Role.EDITOR)
        image = self.image()
        wanted = {"Accept": "application/json"}
        response = self.change(image, headers=wanted)
        self.assertEqual((response.status_code, response.json()["alt"]), (200, TEXTS["alt"]))
        # Nobody has seen this one, so it must not appear on the next page.
        self.assertNotContains(self.client.get(self.address(image)), "Saved.")

        # A refused form comes back as a page.
        self.assertEqual({*self.errors(self.change(image, headers=wanted, credit=""))}, {"credit"})

    def test_every_text_may_be_empty(self):
        self.sign_in(Role.EDITOR)
        image = self.image(**TEXTS)
        empty: dict[str, Any] = dict.fromkeys(TEXTS, "")
        self.assertEqual(self.change(image, **empty).status_code, 302)
        image.refresh_from_db()
        self.assertEqual({getattr(image, name) for name in TEXTS}, {""})

    def test_the_link_of_the_credit_is_checked(self):
        self.sign_in(Role.EDITOR)
        image = self.image()
        for address in ("javascript:alert(1)", "ftp://example.org/x", "no address"):
            with self.subTest(address):
                self.assertEqual(
                    {*self.errors(self.change(image, credit_url=address))}, {"credit_url"}
                )

        # Without a text, nothing on the page would hold the link.
        self.assertEqual({*self.errors(self.change(image, credit=" "))}, {"credit"})
        image.refresh_from_db()
        self.assertEqual(image.credit_url, "")

        self.change(image, credit_url="unsplash.com/@jane")
        image.refresh_from_db()
        self.assertEqual(image.credit_url, "https://unsplash.com/@jane")

    def test_an_error_stays_in_the_dialog(self):
        self.sign_in(Role.EDITOR)
        response = self.change(self.image(), headers={"HX-Target": "ul#found"}, credit="")
        for name in ("HX-Retarget", "HX-Reselect"):
            self.assertEqual(response[name], "#image-details")

        # The page of its own shows the whole answer.
        self.assertNotIn(
            "HX-Retarget", self.change(self.image(), headers={"HX-Target": "body"}, credit="")
        )

    def test_the_media_page_finds_the_texts(self):
        self.sign_in(Role.EDITOR)
        self.image(**TEXTS)
        self.image(name="tea")
        for view in ("media", "choose_images"):
            # Every word may be in another text.
            for words in ("DUSK", "jane", "waves doe"):
                with self.subTest(view=view, words=words):
                    page = self.client.get(reverse(view, args=["ada"]), {"q": words})
                    self.assertEqual(
                        [str(row["image"]) for row in page.context["rows"]], ["sea.jpg"]
                    )

    def test_a_text_from_a_mac_is_found(self):
        self.sign_in(Role.EDITOR)
        self.change(self.image(), alt=unicodedata.normalize("NFD", "Küste"))
        page = self.client.get(reverse("media", args=["ada"]), {"q": "küste"})
        self.assertEqual(len(page.context["rows"]), 1)

    def test_only_those_who_may_use_an_image_edit_it(self):
        image = self.image(name="theirs")
        for role in (Role.AUTHOR, Role.CONTRIBUTOR):
            with self.subTest(role):
                user = self.sign_in(role)
                self.assertEqual(self.client.get(self.address(image)).status_code, 404)
                self.assertEqual(self.change(image).status_code, 404)
                own = self.image(uploaded_by=user)
                self.assertEqual(self.change(own).status_code, 302)

        image.refresh_from_db()
        self.assertEqual(image.name, "theirs")

    def test_the_page_names_the_uses(self):
        user = self.sign_in(Role.AUTHOR)
        image = self.image(uploaded_by=user)
        self.assertNotContains(self.client.get(self.address(image)), "Used in")
        content = {"root": {"type": "root", "children": [{"type": "image", "image": image.pk}]}}
        for title, author in (("Mine", user), ("Theirs", None)):
            make_entry(
                Post,
                site=self.site,
                author=author,
                draft__title=title,
                draft__content=content,
                draft__revision=1,
            )

        page = self.client.get(self.address(image))
        self.assertContains(page, "Used in")
        self.assertContains(page, "Mine")
        self.assertContains(page, "1 entry that you cannot open")
        # The title of somebody else's draft stays hidden.
        self.assertNotContains(page, "Theirs")

    def test_the_page_names_the_uses_by_the_site(self):
        for role in (Role.EDITOR, Role.ADMIN):
            image = self.image(uploaded_by=self.sign_in(role))
            Site.objects.filter(pk=self.site.pk).update(
                card_background=image, card_style=Site.CardStyle.BACKGROUND
            )
            page = self.client.get(self.address(image))
            with self.subTest(role):
                self.assertContains(page, "Background of the preview images")
                # Editors cannot change the site.
                link = f'<a href="{reverse("card_settings", args=["ada"])}" class="text-accent'
                self.assertEqual(link in page.content.decode(), role == Role.ADMIN)


class PublishedImageTest(ImageCase):
    """Who may change the texts of an image that readers see."""

    def publish(self, model: Any, image: Image, author: User | None, **fields: Any) -> Any:
        entry = self.entry(model, author=author, draft__content=single(image), slug="x")
        entry.publish(fields.pop("date", None))
        for name, value in fields.items():
            in_draft = name.startswith("draft__")
            setattr(entry.draft if in_draft else entry, name.removeprefix("draft__"), value)
        entry.draft.save()
        entry.save()
        return entry

    def is_open(self, image: Image) -> bool:
        """Change every text, and compare what is stored with what the dialog showed."""

        Image.objects.filter(pk=image.pk).update(name="x", alt="Old", credit="", credit_url="")
        shown = self.client.get(self.address(image))
        self.assertEqual(self.change(image).status_code, 302)

        image.refresh_from_db()
        # Only the studio shows the name.
        self.assertEqual(image.name, TEXTS["name"])
        texts = {image.alt, image.credit, image.credit_url}
        self.assertIn(texts, ({"Old", ""}, {*TEXTS.values()} - {TEXTS["name"]}))
        is_open = image.alt != "Old"
        notice = "The blog shows this image in a place that you may not edit."
        self.assertEqual(notice not in shown.text, is_open)
        self.assertEqual(shown.text.count(" disabled"), 0 if is_open else 3)
        return is_open

    def test_an_entry_of_somebody_else(self):
        later = timezone.now() + timedelta(days=1)
        editor = self.people[Role.EDITOR]
        cases: list[tuple[str, Any, dict[str, Any], bool]] = [
            ("post", Post, {}, False),
            ("page", Page, {}, False),
            ("planned", Post, {"date": later}, False),
            ("unlisted", Post, {"is_unlisted": True, "secret": "k" * 16}, False),
            ("draft", Post, {"status": "draft"}, True),
            ("trash", Post, {"trashed_at": timezone.now()}, True),
        ]
        for role in (Role.CONTRIBUTOR, Role.AUTHOR, Role.EDITOR):
            user = self.sign_in(role)
            for name, model, fields, is_open in cases:
                with self.subTest(name, role=role):
                    image = self.image(uploaded_by=user)
                    entry = self.publish(model, image, editor, **fields)
                    found = self.is_open(image)
                    entry.delete()
                    self.assertEqual(found, is_open or role == Role.EDITOR)

    def test_a_post_of_ones_own(self):
        for role in (Role.CONTRIBUTOR, Role.AUTHOR):
            with self.subTest(role):
                user = self.sign_in(role)
                image = self.image(uploaded_by=user)
                self.entry(author=user, draft__content=single(image), status="review")
                self.assertTrue(self.is_open(image))
                entry = self.publish(Post, image, user)
                # An editor published the post of a contributor, who no longer edits it.
                self.assertEqual(self.is_open(image), role == Role.AUTHOR)
                entry.delete()

    def test_other_places_of_an_image(self):
        user = self.sign_in(Role.AUTHOR)
        editor = self.people[Role.EDITOR]
        image, other = (self.image(uploaded_by=user) for _ in range(2))
        places: dict[str, tuple[dict[str, Any], bool]] = {
            "cover": ({"cover": {"image": image.pk}}, False),
            "preview image": ({"card_image": image}, False),
            # Nobody has published these yet.
            "changed text": ({"draft__content": single(image)}, True),
        }
        for name, (fields, is_open) in places.items():
            with self.subTest(name):
                entry = self.publish(Post, other, editor, **fields)
                found = self.is_open(image)
                entry.delete()
                self.assertEqual(found, is_open)

        by_site: dict[str, dict[str, Any]] = {
            "theme": {"theme_settings": {"default": {"logo": image.pk}}},
            "background": {"card_background": image, "card_style": Site.CardStyle.BACKGROUND},
        }
        for name, fields in by_site.items():
            with self.subTest(name):
                Site.objects.filter(pk=self.site.pk).update(**fields)
                self.assertFalse(self.is_open(image))
                Site.objects.filter(pk=self.site.pk).update(theme_settings={}, card_style="lines")

    def test_the_same_file_again_fills_no_text(self):
        described = packet(ALT + CREDIT + STATEMENT)
        for role in (Role.CONTRIBUTOR, Role.EDITOR):
            with self.subTest(role):
                access = Access(self.site, self.people[role].pk, role)
                image = images.store(access, image_file())
                entry = self.publish(Post, image, None)
                again = images.store(access, image_file(xmp=described))
                self.assertEqual(again, image)
                again.refresh_from_db()
                self.assertEqual(bool(again.alt or again.credit_url), role == Role.EDITOR)

                # Nobody sees it any more.
                entry.delete()
                images.store(access, image_file(xmp=described))
                again.refresh_from_db()
                self.assertTrue(again.alt and again.credit_url)
                Image.objects.all().delete()
