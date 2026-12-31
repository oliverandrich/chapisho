# SPDX-License-Identifier: AGPL-3.0-or-later
"""Each site decides whether an image without an alt text may reach the readers."""

from typing import Any

from django.urls import reverse
from model_bakery import baker

from chapisho.models import Entry, Image, Page, Post, Site, User
from tests.test_media import showing
from tests.test_publishing import PublishingCase
from tests.test_writing import Role

Status = Entry.Status


class AltTextCase(PublishingCase):
    def image(self, alt: str = "", **fields: Any) -> Image:
        values: dict[str, Any] = {"site": self.site, "file": "images/x.jpg"} | fields
        return baker.make(Image, alt=alt, width=1600, height=900, **values)

    def showing(self, author: User, *images: Image, **fields: Any) -> Post | Page:
        nodes = [{"type": "image", "image": image.pk} for image in images]
        return self.entry(author=author, draft__content=showing(*nodes), **fields)

    def status(self, entry: Post | Page) -> str:
        entry.refresh_from_db()
        return entry.status


class PublicationTest(AltTextCase):
    def test_an_image_without_an_alt_text_stops_the_publication(self):
        user = self.sign_in(Role.EDITOR)
        for action in ("publish", "submit"):
            for model in (Post, Page):
                with self.subTest(action=action, model=model):
                    images = self.image(), self.image(), self.image("Fog")
                    nodes = [{"type": "image", "image": image.pk} for image in images]
                    entry = self.entry(model, author=user, draft__content=showing(*nodes))
                    response = self.act(entry, action)
                    self.assertContains(response, "2 images have no alt text yet.")
                    self.assertEqual(self.status(entry), Status.DRAFT)

                    Image.objects.filter(alt="").update(alt="Sea")
                    self.assertRedirects(self.act(entry, action), self.url("edit", entry))
                    self.assertNotEqual(self.status(entry), Status.DRAFT)

    def test_a_draft_is_saved_without_alt_texts(self):
        post = self.showing(self.sign_in(Role.AUTHOR), self.image())
        self.assertRedirects(self.act(post, "save"), self.url("edit", post))

    def test_an_update_needs_them_too_and_the_public_text_stays(self):
        user = self.sign_in(Role.AUTHOR)
        image = self.image(uploaded_by=user)
        post = self.showing(user, image, slug="hello")
        post.publish()

        response = self.act(post, "publish", slug="hello")
        self.assertContains(response, "1 image has no alt text yet.")
        self.assertEqual(self.status(post), Status.PUBLISHED)
        self.assertEqual(post.content, showing({"type": "image", "image": image.pk}))

    def test_galleries_and_shown_covers_count(self):
        user = self.sign_in(Role.EDITOR)
        image = self.image()
        gallery = showing({"type": "gallery", "images": [{"image": image.pk}]})
        post = self.entry(author=user, draft__content=gallery)
        self.assertContains(self.act(post, "publish"), "1 image has no alt text yet.")

        cover = {"image": image.pk, "caption": ""}
        for is_shown in (True, False):
            with self.subTest(is_shown=is_shown):
                Site.objects.filter(pk=self.site.pk).update(shows_covers=is_shown)
                post = self.draft(user, draft__cover=cover)
                self.act(post, "publish")
                self.assertEqual(self.status(post) == Status.DRAFT, is_shown)

    def test_images_of_other_sites_and_missing_ones_do_not_count(self):
        image = self.image(is_fetched=True)
        nodes = (
            {"type": "embed", "url": "https://youtu.be/dQw4w9WgXcQ", "image": image.pk},
            {"type": "bookmark", "url": "https://example.org/", "image": image.pk},
            {"type": "image", "image": 999_999},
        )
        post = self.entry(author=self.sign_in(Role.EDITOR), draft__content=showing(*nodes))
        self.act(post, "publish")
        self.assertEqual(self.status(post), Status.PUBLISHED)

    def test_the_message_tells_who_can_describe_the_image_of_somebody_else(self):
        user = self.sign_in(Role.AUTHOR)
        hint = "You may not edit all of them. Please ask an editor."
        own = self.showing(user, self.image(uploaded_by=user))
        self.assertNotContains(self.act(own, "publish"), hint)
        foreign = self.showing(user, self.image(uploaded_by=baker.make(User)))
        self.assertContains(self.act(foreign, "publish"), hint)

        # Readers see this one elsewhere, so its texts are locked.
        image = self.image(uploaded_by=user)
        self.showing(baker.make(User), image, slug="x").publish()
        self.assertContains(self.act(self.showing(user, image), "publish"), hint)


class SettingTest(AltTextCase):
    def test_the_settings_turn_it_off_and_on(self):
        self.sign_in(Role.ADMIN)
        url = reverse("writing_settings", args=["ada"])
        self.assertContains(self.client.get(url), "checked")

        self.assertRedirects(self.client.post(url), url)
        self.site.refresh_from_db()
        self.assertFalse(self.site.requires_alt_texts)
        self.assertRedirects(self.client.post(url, {"requires_alt_texts": "on"}), url)
        self.site.refresh_from_db()
        self.assertTrue(self.site.requires_alt_texts)

    def test_without_the_setting_nothing_stops_the_publication(self):
        Site.objects.filter(pk=self.site.pk).update(requires_alt_texts=False)
        post = self.showing(self.sign_in(Role.EDITOR), self.image())
        self.act(post, "publish")
        self.assertEqual(self.status(post), Status.PUBLISHED)

    def test_only_an_admin_changes_it(self):
        self.sign_in(Role.EDITOR)
        response = self.client.post(reverse("writing_settings", args=["ada"]))
        self.assertEqual(response.status_code, 403)
