# SPDX-License-Identifier: AGPL-3.0-or-later
from typing import Any

from django.urls import reverse
from model_bakery import baker

from chapisho import media
from chapisho.models import Image, Membership, Page, Site, User
from tests.test_publishing import PublishingCase
from tests.test_writing import written

Role = Membership.Role


class CoverCase(PublishingCase):
    def setUp(self):
        Site.objects.filter(pk=self.site.pk).update(shows_covers=True)
        self.site.refresh_from_db()

    def image(self, user: User | None = None, **fields: Any) -> Image:
        values: dict[str, Any] = {"site": self.site, "file": "images/x.jpg"} | fields
        return baker.make(Image, uploaded_by=user, width=1600, height=900, **values)

    def cover(self, image: Image, alt: str = "", caption: str = "") -> dict:
        return {"image": image.pk, "alt": alt, "caption": caption}


class SettingTest(CoverCase):
    def test_the_settings_turn_covers_on_and_off(self):
        self.sign_in(Role.ADMIN)
        url = reverse("site_settings", args=["ada"])
        fields = {"name": "Ada", "language": "en", "time_zone": "UTC"}
        for value, expected in (("on", True), ("", False)):
            with self.subTest(expected=expected):
                self.client.post(url, fields | {"shows_covers": value})
                self.site.refresh_from_db()
                self.assertEqual(self.site.shows_covers, expected)

    def test_only_articles_and_pages_of_such_a_site_have_a_place_for_a_cover(self):
        user = self.sign_in(Role.EDITOR)
        entries = [
            (self.entry(author=user), True),
            (self.entry(Page, author=user), True),
            (self.entry(author=user, kind="note"), False),
            (self.entry(author=user, kind="photo"), False),
        ]
        for entry, expected in entries:
            with self.subTest(entry=entry):
                response = self.client.get(self.url("edit", entry))
                self.assertEqual("Add a cover image" in response.content.decode(), expected)

        Site.objects.filter(pk=self.site.pk).update(shows_covers=False)
        response = self.client.get(self.url("edit", entries[0][0]))
        self.assertNotContains(response, "Add a cover image")


class SaveCoverTest(CoverCase):
    def test_readers_get_the_cover_with_the_next_publication(self):
        user = self.sign_in(Role.AUTHOR)
        post = self.published(user)
        cover = self.cover(self.image(user), "Fog", "At six")
        self.assertEqual(self.save(post, cover=cover).status_code, 200)

        post.refresh_from_db()
        self.assertEqual((post.cover, post.public_cover), (cover, {}))
        self.assertTrue(post.has_changes)

        self.act(post, "publish", slug="hello")
        post.refresh_from_db()
        self.assertEqual(post.public_cover, cover)
        self.assertFalse(post.has_changes)

    def test_the_cover_can_be_removed(self):
        user = self.sign_in(Role.AUTHOR)
        post = self.entry(author=user, cover=self.cover(self.image(user)))
        self.assertEqual(self.save(post, cover={}).status_code, 200)
        post.refresh_from_db()
        self.assertEqual(post.cover, {})

    def test_a_cover_out_of_use_stays(self):
        user = self.sign_in(Role.AUTHOR)
        cover = self.cover(self.image(user))
        # An editor from before a deploy sends none.
        post = self.entry(author=user, cover=cover)
        self.save(post)
        post.refresh_from_db()
        self.assertEqual(post.cover, cover)

        Site.objects.filter(pk=self.site.pk).update(shows_covers=False)
        self.save(post, cover={})
        post.refresh_from_db()
        self.assertEqual(post.cover, cover)

    def test_a_repeated_request_is_no_conflict_unless_the_cover_differs(self):
        user = self.sign_in(Role.AUTHOR)
        post = self.entry(author=user)
        cover = self.cover(self.image(user))
        for _attempt in range(2):
            self.assertEqual(self.save(post, cover=cover, revision=1).status_code, 200)
        self.assertEqual(self.save(post, cover={}, revision=1).status_code, 409)

    def test_only_a_cover_is_saved(self):
        post = self.entry(author=self.sign_in(Role.AUTHOR))
        wrong = [
            1,
            [],
            "x",
            {"image": "1"},
            {"image": -1},
            {"image": True},
            {"image": 1, "alt": 1},
            {"image": 1, "caption": "a\0b"},
            {"image": 1, "caption": "x" * 1001},
        ]
        for cover in wrong:
            with self.subTest(cover=cover):
                self.assertEqual(self.save(post, cover=cover).status_code, 400)

        # Without an image, the texts describe nothing. Unknown keys are left out.
        for cover in ({"image": 0, "alt": "Fog"}, {"alt": "Fog"}, {"other": 1}):
            with self.subTest(cover=cover):
                post.refresh_from_db()
                self.assertEqual(self.save(post, cover=cover).status_code, 200)
                post.refresh_from_db()
                self.assertEqual(post.cover, {})

    def test_a_cover_cannot_reveal_the_images_of_others(self):
        user = self.sign_in(Role.CONTRIBUTOR)
        placed, foreign = self.image(), self.image()
        post = self.entry(author=user, cover=self.cover(placed))
        data = self.data(self.client.get(self.url("edit", post)))
        self.assertEqual(self.save(post, cover=self.cover(foreign)).status_code, 400)

        # The one that an editor chose can be removed and put back.
        self.save(post, cover={})
        state = {"cover": self.cover(placed), "revision": 2, "shown": data["shown"]}
        self.assertEqual(self.save(post, **state).status_code, 200)

    def test_the_editor_learns_that_the_image_is_gone(self):
        user = self.sign_in(Role.AUTHOR)
        post = self.entry(author=user)
        image = self.image(user)
        cover = self.cover(image)
        image.delete()
        self.assertEqual(self.save(post, cover=cover).json()["missing"], [cover["image"]])

    def test_the_page_brings_the_cover_along(self):
        user = self.sign_in(Role.AUTHOR)
        image = self.image(user)
        post = self.entry(author=user, cover=self.cover(image, "Fog"))
        response = self.client.get(self.url("edit", post))
        data = self.data(response)
        self.assertEqual(data["cover"], self.cover(image, "Fog"))
        self.assertIn(str(image.pk), data["images"])
        self.assertContains(response, 'value="Fog"')


class UseTest(CoverCase):
    def test_the_image_of_a_cover_cannot_be_deleted(self):
        image = self.image()
        uses = [
            self.entry(cover=self.cover(image)),
            self.entry(Page, content=written("a"), public_cover=self.cover(image)),
        ]
        self.assertCountEqual(media.uses(self.site, {image.pk})[image.pk], uses)
