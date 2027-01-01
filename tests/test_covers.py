# SPDX-License-Identifier: AGPL-3.0-or-later
from typing import Any

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from model_bakery import baker

from chapisho import media, sharing
from chapisho.models import Image, Membership, Page, Post, Site, User
from tests.entries import make_entry, update_draft
from tests.test_blog import DAY, BlogCase
from tests.test_media import showing
from tests.test_publishing import PublishingCase
from tests.test_writing import written
from tests.utils import SHIPPED_THEMES

Role = Membership.Role


class CoverCase(PublishingCase):
    def setUp(self):
        Site.objects.filter(pk=self.site.pk).update(shows_covers=True)
        self.site.refresh_from_db()

    def image(self, user: User | None = None, **fields: Any) -> Image:
        values: dict[str, Any] = {"site": self.site, "file": "images/x.jpg"} | fields
        return baker.make(Image, uploaded_by=user, width=1600, height=900, **values)

    def cover(self, image: Image, caption: str = "") -> dict:
        return {"image": image.pk, "caption": caption}


class SettingTest(CoverCase):
    def test_the_settings_turn_covers_on_and_off(self):
        self.sign_in(Role.ADMIN)
        url = reverse("change_covers", args=["ada"])
        for value, expected in (("on", True), ("", False)):
            with self.subTest(expected=expected):
                response = self.client.post(url, {"shows_covers": value})
                self.assertRedirects(response, "/studio/sites/ada/settings/look/")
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
                self.assertEqual('id="cover"' in response.content.decode(), expected)

        Site.objects.filter(pk=self.site.pk).update(shows_covers=False)
        response = self.client.get(self.url("edit", entries[0][0]))
        self.assertNotContains(response, 'id="cover"')


class SaveCoverTest(CoverCase):
    def test_readers_get_the_cover_with_the_next_publication(self):
        user = self.sign_in(Role.AUTHOR)
        post = self.published(user)
        cover = self.cover(self.image(user, alt="Fog"), "At six")
        self.assertEqual(self.save(post, cover=cover).status_code, 200)

        post.refresh_from_db()
        self.assertEqual((post.draft.cover, post.cover), (cover, {}))
        self.assertTrue(post.has_changes)

        self.act(post, "publish", slug="hello")
        post.refresh_from_db()
        self.assertEqual(post.cover, cover)
        self.assertFalse(post.has_changes)

    def test_the_cover_can_be_removed(self):
        user = self.sign_in(Role.AUTHOR)
        post = self.entry(author=user, draft__cover=self.cover(self.image(user)))
        self.assertEqual(self.save(post, cover={}).status_code, 200)
        post.refresh_from_db()
        self.assertEqual(post.draft.cover, {})

    def test_a_cover_out_of_use_stays(self):
        user = self.sign_in(Role.AUTHOR)
        cover = self.cover(self.image(user))
        # An editor from before a deploy sends none.
        post = self.entry(author=user, draft__cover=cover)
        self.save(post)
        post.refresh_from_db()
        self.assertEqual(post.draft.cover, cover)

        Site.objects.filter(pk=self.site.pk).update(shows_covers=False)
        self.save(post, cover={})
        post.refresh_from_db()
        self.assertEqual(post.draft.cover, cover)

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
            {"image": 1, "caption": "a\0b"},
            {"image": 1, "caption": "x" * 1001},
        ]
        for cover in wrong:
            with self.subTest(cover=cover):
                self.assertEqual(self.save(post, cover=cover).status_code, 400)

        # Without an image, the texts describe nothing. Unknown keys are left out.
        for cover in ({"image": 0, "caption": "Fog"}, {"caption": "Fog"}, {"other": 1}):
            with self.subTest(cover=cover):
                post.refresh_from_db()
                self.assertEqual(self.save(post, cover=cover).status_code, 200)
                post.refresh_from_db()
                self.assertEqual(post.draft.cover, {})

    def test_a_cover_cannot_reveal_the_images_of_others(self):
        user = self.sign_in(Role.CONTRIBUTOR)
        placed, foreign = self.image(), self.image()
        post = self.entry(author=user, draft__cover=self.cover(placed))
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
        post = self.entry(author=user, draft__cover=self.cover(image, "Fog"))
        response = self.client.get(self.url("edit", post))
        data = self.data(response)
        self.assertEqual(data["cover"], self.cover(image, "Fog"))
        self.assertIn(str(image.pk), data["images"])
        self.assertContains(response, 'value="Fog"')


class UseTest(CoverCase):
    def test_the_image_of_a_cover_cannot_be_deleted(self):
        image = self.image()
        uses = [
            self.entry(draft__cover=self.cover(image)),
            self.entry(Page, draft__content=written("a"), cover=self.cover(image)),
        ]
        self.assertCountEqual(media.uses(image), uses)


class ReaderTest(BlogCase):
    def setUp(self):
        Site.objects.filter(pk=self.site.pk).update(shows_covers=True)
        self.site.refresh_from_db()

    def image(self, name: str = "cover", **fields: Any) -> Image:
        values: dict[str, Any] = {"width": 1600, "height": 900} | fields
        return Image.objects.create(site=self.site, file=f"images/{name}.jpg", **values)

    def article(self, model: type[Post | Page] = Post, **fields: Any) -> Post | Page:
        cover = {"image": self.image(alt="Fog & sea").pk, "caption": "At six"}
        return self.published(model, **{"draft__cover": cover} | fields)

    def test_the_themes_show_the_cover_above_the_text(self):
        for theme in SHIPPED_THEMES:
            Site.objects.filter(pk=self.site.pk).update(theme=theme)
            for model in (Post, Page):
                with self.subTest(theme=theme, model=model):
                    entry = self.article(model, draft__excerpt="The lead", text="First words")
                    html = self.get(f"/{entry.address}/").content.decode()
                    parts = ["The lead</p>", "images/cover.jpg", "At six", "First words</p>"]
                    places = [html.index(part, html.index("<article")) for part in parts]
                    self.assertEqual(places, sorted(places))
                    self.assertIn('alt="Fog &amp; sea"', html)
                    # It is what a reader sees first, so the browser must not wait with it.
                    picture = html[html.index("<img", html.index("The lead</p>")) :]
                    self.assertNotIn("lazy", picture[: picture.index(">")])
                    entry.delete()
                    Image.objects.all().delete()

    def test_lists_show_no_cover(self):
        self.article()
        self.assertNotContains(self.get(), "images/cover.jpg")

    def test_nobody_sees_the_cover_of_a_site_that_turned_them_off(self):
        Site.objects.filter(pk=self.site.pk).update(shows_covers=False, ai_bots="support")
        post = self.article()
        for path in (f"/{post.address}/", "/feed.xml", f"/{post.address}.md"):
            with self.subTest(path=path):
                response = self.get(path)
                self.assertEqual(response.status_code, 200)
                self.assertNotContains(response, "images/cover.jpg")
        post = Post.objects.get(pk=post.pk)
        self.assertEqual(sharing.entry_card(post.site, post).image, "")

    def test_readers_see_the_published_cover(self):
        post = self.article()
        update_draft(post, cover={"image": self.image("newer").pk})
        response = self.get(f"/{post.address}/")
        self.assertContains(response, "images/cover.jpg")
        self.assertNotContains(response, "newer")

    def test_a_deleted_image_leaves_no_gap(self):
        post = self.article()
        Image.objects.all().delete()
        self.assertNotContains(self.get(f"/{post.address}/"), "At six")

    def test_feeds_and_markdown_begin_with_the_cover(self):
        Site.objects.filter(pk=self.site.pk).update(ai_bots="support")
        post = self.article(text="First words")
        for path in ("/feed.xml", f"/{post.address}.md"):
            with self.subTest(path=path):
                text = self.get(path).content.decode()
                url = "http://ada.example/media/images/cover.jpg"
                self.assertLess(text.index(url), text.rindex("First words"))

    def test_more_covers_need_no_more_queries(self):
        counts: dict[str, list[int]] = {"/": [], "/feed.xml": []}
        for _number in range(2):
            self.article()
            for path, found in counts.items():
                with CaptureQueriesContext(connection) as queries:
                    self.get(path)
                found.append(len(queries))

        for path, (one, two) in counts.items():
            with self.subTest(path=path):
                self.assertEqual(one, two)

    def test_the_cover_stands_for_the_post_on_other_sites(self):
        inside, chosen = self.image("inside"), self.image("chosen")
        content = showing({"type": "image", "image": inside.pk})
        post = make_entry(
            Post, site=self.site, draft__title="Hello", slug="hello", draft__content=content
        )
        post.draft.cover = {"image": self.image(alt="Fog").pk, "caption": ""}
        post.draft.save()
        post.publish(DAY)

        def shown() -> tuple[str, str]:
            card = sharing.entry_card(self.site, post)
            return card.image, card.alt

        self.assertEqual(shown(), ("images/cover.jpg", "Fog"))
        post.card_image = chosen
        self.assertEqual(shown()[0], "images/chosen.jpg")
        post.card_image, post.card_is_drawn = None, True
        self.assertEqual(shown()[0], "")

        # One that is too small leaves its place to the next image.
        post.card_is_drawn = False
        post.cover = {"image": self.image("small", width=90, height=90).pk}
        self.assertEqual(shown()[0], "images/inside.jpg")
