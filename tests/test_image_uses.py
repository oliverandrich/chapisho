# SPDX-License-Identifier: AGPL-3.0-or-later
"""The table of the images that posts and pages show. One without a row can be deleted."""

from typing import Any

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase
from django.utils import timezone

from chapisho import blog, content, media
from chapisho.models import Image, ImageUse, Page, Post, Site
from chapisho.versions import versions
from tests.entries import make_entry
from tests.test_content import paragraph
from tests.test_media import showing, single
from tests.test_versions import VersionCase
from tests.test_writing import Role

Place = ImageUse.Place
# The last migration without the table.
BEFORE = "0067_site_verifies_authors"


class ImageUseTest(VersionCase):
    def setUp(self):
        self.sign_in(Role.EDITOR)
        self.sea, self.tea, self.fog = (self.image(name) for name in ("sea", "tea", "fog"))

    def image(self, name: str, **fields: Any) -> Image:
        values = {"site": self.site, "name": name, "alt": name, "file": f"images/{name}.jpg"}
        return Image.objects.create(**values | {"width": 1200, "height": 630} | fields)

    def rows(self, entry: Post | Page, place: str) -> dict[str, int | None]:
        """The names of the images in this place, each with its position."""

        found = ImageUse.objects.all().of(entry).filter(place=place)
        return dict(found.values_list("image__name", "position"))

    def assert_agrees(self, entry: Post | Page) -> None:
        """The rows name what the contents hold."""

        entry.refresh_from_db()
        public = content.with_cover(entry.content or {}, entry.cover)
        expected = {
            Place.WORKING: entry.draft.shown_image_ids,
            Place.PUBLIC: content.image_ids(public) | ({entry.card_image_id} - {None}),
        }
        for place, numbers in expected.items():
            found = ImageUse.objects.all().of(entry).filter(place=place)
            self.assertEqual(set(found.values_list("image", flat=True)), numbers)

    def test_each_kind_of_block_and_the_cover(self):
        blocks = (
            {"type": "image", "image": self.sea.pk},
            {"type": "gallery", "images": [{"image": self.sea.pk}]},
            {"type": "bookmark", "image": self.sea.pk},
            {"type": "embed", "image": self.sea.pk},
            {"type": "social-post", "avatar": self.sea.pk},
            {"type": "html", "images": [{"image": self.sea.pk}]},
        )
        for block in blocks:
            with self.subTest(block["type"]):
                post = make_entry(Post, site=self.site, draft__content=showing(block))
                self.assertEqual(self.rows(post, Place.WORKING), {"sea": None})
        page = make_entry(Page, site=self.site, draft__cover={"image": self.sea.pk})
        self.assertEqual(self.rows(page, Place.WORKING), {"sea": None})

    def test_only_the_placed_images_of_the_public_text_have_a_position(self):
        gallery = {"type": "gallery", "images": [{"image": self.tea.pk}, {"image": self.sea.pk}]}
        fetched = {"type": "bookmark", "image": self.fog.pk}
        again = {"type": "image", "image": self.tea.pk}
        state = showing(paragraph("Text"), gallery, fetched, again)
        post = make_entry(
            Post, site=self.site, draft__content=state, draft__cover={"image": self.fog.pk}
        )
        post.publish()
        self.assertEqual(self.rows(post, Place.WORKING), dict.fromkeys(("tea", "sea", "fog")))
        self.assertEqual(self.rows(post, Place.PUBLIC), {"tea": 0, "sea": 1, "fog": None})
        expected = [(self.tea.pk, post.pk), (self.sea.pk, post.pk)]
        self.assertEqual(blog.photos_of(self.site), expected)

    def test_the_rows_follow_every_change(self):
        post = self.draft(self.people[Role.EDITOR])
        self.save(post, content=single(self.sea))
        self.assertEqual(self.rows(post, Place.WORKING), {"sea": None})
        self.assertEqual(self.rows(post, Place.PUBLIC), {})
        post.refresh_from_db()

        self.act(post, "publish", slug="hello", card_image=self.fog.pk)
        self.assertEqual(self.rows(post, Place.PUBLIC), {"sea": 0, "fog": None})
        self.assert_agrees(post)

        # Readers still see the first image.
        self.save(post, content=single(self.tea))
        self.assertEqual(self.rows(post, Place.WORKING), {"tea": None, "fog": None})
        self.assertEqual(self.rows(post, Place.PUBLIC), {"sea": 0, "fog": None})
        self.assert_agrees(post)

        self.act(post, "publish", slug="hello", card_image="")
        self.assertEqual(self.rows(post, Place.PUBLIC), {"tea": 0})
        # Each publication is kept as a version, also the present one.
        self.assertEqual(self.rows(post, Place.VERSION), dict.fromkeys(("sea", "fog", "tea")))
        self.assert_agrees(post)

        # Back to the first text.
        first = list(versions(post))[-1]
        address = f"{self.url('versions', post)}{first.pk}/restore/"
        self.assertEqual(self.client.post(address).status_code, 302)
        self.assertEqual(self.rows(post, Place.WORKING), {"sea": None, "fog": None})
        self.assertEqual(self.rows(post, Place.PUBLIC), {"tea": 0})
        self.assert_agrees(post)

    def test_the_trash_keeps_the_rows_and_a_deletion_takes_them(self):
        post = make_entry(Post, site=self.site, draft__content=single(self.sea))
        post.publish()
        Post.objects.filter(pk=post.pk).trash()
        self.assertEqual(self.rows(post, Place.WORKING), {"sea": None})
        self.assertEqual(blog.photos_of(self.site), [])
        post.delete()
        self.assertFalse(ImageUse.objects.exists())

    def test_what_belongs_to_nobody_or_to_another_site_gets_no_row(self):
        other = Site.objects.create(name="Bob", slug="cleo")
        foreign = self.image("foreign", site=other)
        blocks = [{"type": "image", "image": number} for number in (foreign.pk, 999_999)]
        post = make_entry(Post, site=self.site, draft__content=showing(*blocks))
        self.assertFalse(ImageUse.objects.all().of(post).exists())

    def test_a_save_without_other_images_writes_nothing(self):
        post = self.entry(author=self.people[Role.EDITOR], draft__content=single(self.sea))
        known = list(ImageUse.objects.values_list("pk", flat=True))
        self.save(post, content=showing(paragraph("More"), {"type": "image", "image": self.sea.pk}))
        self.assertEqual(list(ImageUse.objects.values_list("pk", flat=True)), known)

    def test_the_pages_read_no_text(self):
        make_entry(Post, site=self.site, draft__content=single(self.sea)).publish()
        with self.assertNumQueries(1) as found:
            blog.photos_of(self.site)
        with self.assertNumQueries(2) as others:
            media.use_counts([self.sea.pk])
            list(Image.objects.filter(media.in_use(self.site)))
        for query in (*found.captured_queries, *others.captured_queries):
            self.assertNotIn('"content"', query["sql"])


class MigrationTest(TransactionTestCase):
    def test_the_table_begins_with_the_known_contents_and_versions(self):
        executor = MigrationExecutor(connection)
        newest = [key for key in executor.loader.graph.leaf_nodes() if key[0] == "chapisho"]
        executor.migrate([("chapisho", BEFORE)])
        self.addCleanup(lambda: MigrationExecutor(connection).migrate(newest))

        old = executor.loader.project_state([("chapisho", BEFORE)]).apps
        model = lambda name, app="chapisho": old.get_model(app, name)  # noqa: E731
        site = model("Site").objects.create(name="Ada", slug="ada")
        sea, tea, fog = (
            model("Image").objects.create(
                site=site, name=name, file=f"{name}.jpg", width=4, height=3
            )
            for name in ("sea", "tea", "fog")
        )
        now = timezone.now()
        post = model("Post").objects.create(
            site=site,
            code="abcd",
            content=single(tea),
            public_content=single(sea),
            status="published",
            published_at=now,
            card_image=tea,
        )
        page = model("Page").objects.create(site=site, cover={"image": sea.pk})
        kind = model("ContentType", "contenttypes").objects.get_or_create(
            app_label="chapisho", model="post"
        )[0]
        # The number of an image that is gone, and an entry that is gone.
        for key, reason, numbers in (
            (post.pk, "published", [fog.pk, 999_999]),
            (post.pk, "writing", [sea.pk]),
            (999_999, "published", [sea.pk]),
        ):
            revision = model("Revision", "reversion").objects.create(date_created=now)
            model("Version", "reversion").objects.create(
                revision=revision,
                object_id=str(key),
                content_type=kind,
                db="default",
                format="json",
                serialized_data="[]",
            )
            model("EntryVersion").objects.create(
                revision=revision, reason=reason, image_ids=numbers
            )

        MigrationExecutor(connection).migrate(newest)
        found = ImageUse.objects.values_list("post", "page", "place", "image__name", "position")
        self.assertCountEqual(
            found,
            [
                (post.pk, None, "working", "tea", None),
                (post.pk, None, "public", "sea", 0),
                (post.pk, None, "public", "tea", None),
                (post.pk, None, "version", "fog", None),
                (None, page.pk, "working", "sea", None),
            ],
        )
