# SPDX-License-Identifier: AGPL-3.0-or-later
"""The name and the texts of an image, which the media page edits."""

import unicodedata
from typing import Any

from django.urls import reverse
from model_bakery import baker

from chapisho.models import Image, Post, Site
from tests.test_writing import Role, WritingCase

TEXTS = {
    "name": "sea.jpg",
    "alt": "Waves at dusk",
    "credit": "Jane Doe",
    "credit_url": "https://unsplash.com/@jane",
}


class ImageDetailsTest(WritingCase):
    def image(self, **fields) -> Image:
        values: dict[str, Any] = {"site": self.site, "file": "x.jpg", "width": 40, "height": 30}
        return baker.make(Image, **(values | fields))

    def address(self, image: Image, query: str = "") -> str:
        return reverse("edit_image", args=["ada", image.pk]) + query

    def change(self, image: Image, query: str = "", headers: Any = None, **fields: str):
        return self.client.post(self.address(image, query), TEXTS | fields, headers=headers)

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
            baker.make(
                Post, site=self.site, author=author, title=title, content=content, revision=1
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
                picture=image, card_background=image, card_style=Site.CardStyle.BACKGROUND
            )
            page = self.client.get(self.address(image))
            for name, text in (
                ("look_settings", "Picture of the site"),
                ("card_settings", "Background of the preview images"),
            ):
                with self.subTest(role, text=text):
                    self.assertContains(page, text)
                    # Editors cannot change the site.
                    link = f'<a href="{reverse(name, args=["ada"])}" class="text-accent'
                    self.assertEqual(link in page.content.decode(), role == Role.ADMIN)
