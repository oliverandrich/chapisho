# SPDX-License-Identifier: AGPL-3.0-or-later
"""Readers see the credit of an image wherever a post shows it."""

import json
from dataclasses import replace
from datetime import timedelta
from typing import Any

from django.test import SimpleTestCase
from django.utils import timezone

from chapisho import blog, images
from chapisho.content import plain_text, render
from chapisho.forms import ImageForm
from chapisho.markdown import markdown
from chapisho.models import Image, Post, Site
from tests.test_blog import BlogCase
from tests.test_content import PICTURE, PLAIN, document
from tests.test_media import showing

JANE = replace(PLAIN, credit="Jane <Doe>", credit_url="https://a.example/?a=1&b=2")
JOHN = replace(PLAIN, credit="John")
LINK = '<a href="https://a.example/?a=1&amp;b=2">Jane &lt;Doe&gt;</a>'


class RenderTest(SimpleTestCase):
    def caption(self, node: dict, pictures: dict) -> str:
        html = render(document(node), pictures)
        return html.partition("<figcaption>")[2].partition("</figcaption>")[0]

    def test_the_credit_follows_the_caption(self):
        for caption, picture, expected in (
            ("At six", JANE, f'At six · <small class="credit">{LINK}</small>'),
            ("", JANE, f'<small class="credit">{LINK}</small>'),
            ("At six", JOHN, 'At six · <small class="credit">John</small>'),
            ("At six", PLAIN, "At six"),
            ("", PLAIN, ""),
        ):
            with self.subTest(caption=caption, credit=picture.credit):
                node = {"type": "image", "image": 1, "caption": caption}
                self.assertEqual(self.caption(node, {1: picture}), expected)

    def test_a_gallery_names_each_credit_once(self):
        items = [{"image": number} for number in (1, 2, 3, 4, 9)]
        node = {"type": "gallery", "images": items, "caption": "All"}
        found = self.caption(node, {1: JANE, 2: JOHN, 3: PLAIN, 4: JANE})
        self.assertEqual(found, f'All · <small class="credit">{LINK} · John</small>')

    def test_previews_of_other_pages_have_no_credit(self):
        for node in (
            {"type": "embed", "url": "https://youtu.be/dQw4w9WgXcQ", "image": 1},
            {"type": "bookmark", "url": "https://a.example", "title": "A", "image": 1},
        ):
            with self.subTest(node["type"]):
                self.assertNotIn("Jane", render(document(node), {1: JANE}, on_page=True))

    def test_excerpts_leave_the_credit_out(self):
        node = {"type": "image", "image": 1}
        self.assertEqual(plain_text(render(document(node), {1: JANE})).strip(), "")

    def test_markdown(self):
        base = "https://ada.example/post/"
        image = "![](https://ada.example/media/b.gif)"
        credit = r"[Jane \<Doe\>](https://a.example/?a=1&b=2)"
        one = {"type": "image", "image": 1, "caption": "1. Mia"}
        gallery = {"type": "gallery", "images": [{"image": 1}, {"image": 2}, {"image": 1}]}
        for node, expected in (
            (one, rf"{image}\n\n1\. Mia · {credit}".replace(r"\n", "\n")),
            (one | {"caption": ""}, f"{image}\n\n{credit}"),
            (gallery, f"{image}\n{image}\n{image}\n\n{credit} · John"),
        ):
            with self.subTest(expected):
                self.assertEqual(markdown(document(node), {1: JANE, 2: JOHN}, base), expected)
        self.assertIn(PICTURE.src, markdown(document(one), {1: PICTURE}, base))


class PageTest(BlogCase):
    def image(self, **fields: Any) -> Image:
        values = {"width": 1600, "height": 900, "credit": "Jane"} | fields
        return Image.objects.create(site=self.site, file="images/x.jpg", **values)

    def post(self, image: Image) -> Post:
        post = Post(site=self.site, title="Hello", slug="hello")
        post.content = showing({"type": "image", "image": image.pk, "caption": "At six"})
        post.publish(timezone.now() - timedelta(days=9))
        return post

    def test_the_themes_credit_the_cover(self):
        image = self.image(credit="Jane <Doe>", credit_url="https://a.example/?a=1&b=2")
        for theme in ("default", "plain"):
            Site.objects.filter(pk=self.site.pk).update(theme=theme, shows_covers=True)
            for caption, start in (("At six", "At six · "), ("", "")):
                with self.subTest(theme=theme, caption=caption):
                    Post.objects.all().delete()
                    cover = {"image": image.pk, "caption": caption}
                    post = self.published(cover=cover)
                    html = self.get(f"/{post.address}/").content.decode()
                    found = html.partition("<figcaption>")[2].partition("</figcaption>")[0]
                    self.assertEqual(found, f'{start}<small class="credit">{LINK}</small>')

    def test_a_theme_gets_no_date_of_the_texts(self):
        data = blog.picture_data(images.picture(self.image()))
        self.assertEqual(data["credit"], "Jane")
        self.assertNotIn("texts_changed_at", data)

    def test_a_correction_reaches_readers_at_once(self):
        Site.objects.filter(pk=self.site.pk).update(ai_bots="support")
        image = self.image()
        post = self.post(image)
        entry = json.loads(self.get("/feed.json").content)["items"][0]

        form = ImageForm({"name": "x", "credit": "John"}, instance=image)
        self.assertTrue(form.is_valid())
        form.save()
        for path in (f"/{post.address}/", "/feed.xml", "/feed.json", f"/{post.address}.md"):
            with self.subTest(path=path):
                self.assertContains(self.get(path), "John")
        later = json.loads(self.get("/feed.json").content)["items"][0]
        self.assertGreater(later["date_modified"], entry["date_modified"])

    def test_only_visible_texts_date_an_image(self):
        image = self.image()
        form = ImageForm({"name": "Another name", "credit": "Jane"}, instance=image)
        self.assertTrue(form.is_valid())
        form.save()
        image.refresh_from_db()
        self.assertIsNone(image.texts_changed_at)
        self.assertEqual(images.picture(image).credit, "Jane")
