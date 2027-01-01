# SPDX-License-Identifier: AGPL-3.0-or-later
"""Readers see the credit of an image wherever a post shows it."""

import json
from dataclasses import replace
from datetime import timedelta
from typing import Any
from unittest.mock import patch
from urllib.parse import urlsplit

from django.test import SimpleTestCase
from django.utils import timezone, translation
from model_bakery import baker

from chapisho import images, theme, theme_data
from chapisho.content import plain_text, render
from chapisho.forms import ImageForm
from chapisho.models import Image, Membership, Post, Site
from chapisho.preview import preview_url
from chapisho.rights import Access
from tests.entries import make_entry
from tests.test_blog import BlogCase
from tests.test_content import PLAIN, document
from tests.test_media import showing
from tests.utils import SHIPPED_THEMES

JANE = replace(PLAIN, credit="Jane <Doe>", credit_url="https://a.example/?a=1&b=2")
JOHN = replace(PLAIN, credit="John")
LINK = '<a href="https://a.example/?a=1&amp;b=2">Jane &lt;Doe&gt;</a>'


class RenderTest(SimpleTestCase):
    def caption(self, node: dict, pictures: dict) -> str:
        html = render(document(node), pictures)
        return html.partition("<figcaption>")[2].partition("</figcaption>")[0]

    def test_the_credit_follows_the_caption(self):
        for caption, picture, expected in (
            ("At six", JANE, f'At six · <small class="credit">Photo: {LINK}</small>'),
            ("", JANE, f'<small class="credit">Photo: {LINK}</small>'),
            ("At six", JOHN, 'At six · <small class="credit">Photo: John</small>'),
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
        self.assertEqual(found, f'All · <small class="credit">Photo: {LINK} · John</small>')

    def test_the_word_before_the_name(self):
        node = {"type": "image", "image": 1}
        for label, expected in (("By", "By John"), ("", "John"), ("<b>", "&lt;b&gt; John")):
            with self.subTest(label):
                html = render(document(node), {1: JOHN}, credit_label=label)
                self.assertIn(f'<small class="credit">{expected}</small>', html)

        # Feeds have no theme, and their readers the language of the blog.
        with translation.override("de"):
            self.assertIn(">Foto: John</small>", render(document(node), {1: JOHN}))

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


class PageTest(BlogCase):
    def image(self, **fields: Any) -> Image:
        values = {"width": 1600, "height": 900, "credit": "Jane"} | fields
        return Image.objects.create(site=self.site, file="images/x.jpg", **values)

    def post(self, image: Image) -> Post:
        post = make_entry(Post, site=self.site, draft__title="Hello", slug="hello")
        post.draft.content = showing({"type": "image", "image": image.pk, "caption": "At six"})
        post.draft.save()
        post.publish(timezone.now() - timedelta(days=9))
        return post

    def test_the_themes_credit_the_cover(self):
        image = self.image(credit="Jane <Doe>", credit_url="https://a.example/?a=1&b=2")
        for name in SHIPPED_THEMES:
            Site.objects.filter(pk=self.site.pk).update(theme=name, shows_covers=True)
            for caption, start in (("At six", "At six · "), ("", "")):
                with self.subTest(theme=name, caption=caption):
                    Post.objects.all().delete()
                    cover = {"image": image.pk, "caption": caption}
                    post = self.published(draft__cover=cover)
                    html = self.get(f"/{post.address}/").content.decode()
                    found = html.partition("<figcaption>")[2].partition("</figcaption>")[0]
                    self.assertEqual(found, f'{start}<small class="credit">Photo: {LINK}</small>')

    def test_the_theme_has_the_word_before_the_name(self):
        post = self.post(self.image())
        # Lists show an article by its excerpt alone.
        Post.objects.update(kind=Post.Kind.PHOTO)
        address = f"/{post.address}/"
        for language, word in (("en", "Photo:"), ("de", "Foto:")):
            with self.subTest(language):
                Site.objects.filter(pk=self.site.pk).update(language=language)
                shown = f'<small class="credit">{word} Jane</small>'
                for path in (address, "/"):
                    self.assertContains(self.get(path), shown)
                self.assertContains(self.get(address), f'data-credit="{word}"')

        editor = baker.make(Membership, site=self.site, role=Membership.Role.EDITOR).user
        access = Access(self.site, editor.pk, Membership.Role.EDITOR)
        preview = urlsplit(str(preview_url(access, post))).path
        found = theme.load(theme.DEFAULT)
        for texts, expected in (({"credit": "Picture by"}, "Picture by Jane"), ({}, "Jane")):
            with self.subTest(texts), patch.object(found, "texts", {"en": texts}):
                for path in (address, "/", preview):
                    self.assertContains(self.get(path), f'<small class="credit">{expected}</small>')

    def test_a_cover_without_the_word_shows_the_name_alone(self):
        cover = {"image": self.image().pk, "caption": ""}
        post = self.published(draft__cover=cover)
        for name in SHIPPED_THEMES:
            Site.objects.filter(pk=self.site.pk).update(theme=name, shows_covers=True)
            with self.subTest(name), patch.object(theme.load(name), "texts", {}):
                self.assertContains(
                    self.get(f"/{post.address}/"), '<small class="credit">Jane</small>'
                )

    def test_a_broken_theme_leaves_the_word_of_the_default_theme(self):
        post = self.post(self.image())
        Site.objects.filter(pk=self.site.pk).update(theme="gone")
        with self.assertLogs("chapisho.blog", "ERROR"):
            response = self.get(f"/{post.address}/")
        self.assertContains(response, '<small class="credit">Photo: Jane</small>')

    def test_a_theme_gets_no_date_of_the_texts(self):
        data = theme_data.picture_data(images.picture(self.image()))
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
