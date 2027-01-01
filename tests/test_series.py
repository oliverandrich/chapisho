# SPDX-License-Identifier: AGPL-3.0-or-later
"""Series of posts: their parts, the box in a post, the page on the blog and those in the studio."""

import json
import re
from datetime import timedelta
from typing import Any, cast

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from chapisho import sharing
from chapisho.content import ContentError, render, rendered_blocks
from chapisho.models import Image, Membership, Page, Post, Series, Site, User
from chapisho.theme_data import series_box
from tests.entries import make_entry, save_both, update_draft
from tests.test_blog import DAY, BlogCase
from tests.test_content import document, paragraph
from tests.test_media import single
from tests.test_page_files import PageFilesCase
from tests.test_writing import WritingCase, written
from tests.utils import SHIPPED_THEMES

Role = Membership.Role
BLOCK = {"type": "series"}


def parts_of(series: Series) -> list[Post]:
    return list(Post.objects.filter(series=series).in_series())


def with_block() -> dict:
    content = written("Before")
    content["root"]["children"] += [BLOCK, *written("After")["root"]["children"]]
    return content


class SeriesCase(BlogCase):
    def part(self, title: str, name: str = "Walks", **fields: Any) -> Post:
        values: dict[str, Any] = {"draft__title": title, "slug": title.lower()} | fields
        post = cast(Post, self.published(**values))
        post.set_series(name)
        save_both(post)
        return post

    def page(self, post: Post) -> str:
        return self.get(f"/{post.address}/").content.decode()

    def box(self, post: Post) -> str:
        page = self.page(post)
        self.assertEqual(page.count('<nav class="series"'), 1)
        start = page.index('<nav class="series"')
        return page[start : page.index("</nav>", start)]


class BoxTest(SeriesCase):
    def test_the_box_names_the_parts_in_their_order(self):
        # The date does not matter.
        first = self.part("One", date=DAY)
        second = self.part("Two", date=DAY - timedelta(days=1))

        box = self.box(second)
        self.assertIn('<a href="/series/walks/">Walks</a>', box)
        self.assertIn(f'<li><a href="/{first.address}/">One</a></li>', box)
        self.assertIn('<li aria-current="true">Two</li>', box)
        self.assertLess(box.index("One"), box.index("Two"))

    def test_readers_see_public_parts_only(self):
        first = self.part("One")
        self.part("Later", date=timezone.now() + timedelta(days=1))
        draft = make_entry(Post, site=self.site, draft__title="Draft")
        draft.set_series("Walks")
        draft.save()
        hidden = self.part("Hidden")
        hidden.set_unlisted(is_unlisted=True)
        hidden.save()

        for name in ("Later", "Draft", "Hidden"):
            self.assertNotIn(name, self.box(first))
        # An unlisted part leads to the others.
        self.assertIn(">One</a>", self.box(hidden))
        self.assertNotIn("Hidden", self.box(hidden))

    def test_the_preview_of_a_new_photo_shows_the_box(self):
        self.part("One")
        image = Image.objects.create(site=self.site, file="images/x.jpg", width=4, height=3)
        draft = make_entry(
            Post,
            site=self.site,
            kind=Post.Kind.PHOTO,
            draft__title="Sea",
            draft__content=single(image),
        )
        draft.draft.series = Series.objects.get()
        box = series_box(draft, is_public=False)
        assert box is not None
        self.assertEqual([part.title for part in box.parts], ["One", "Sea"])

        # Nobody has published the series yet.
        draft.draft.new_series = "Trips"
        box = series_box(draft, is_public=False)
        assert box is not None
        self.assertEqual((box.name, [part.title for part in box.parts]), ("Trips", ["Sea"]))

    def test_the_box_stands_at_the_end_or_where_somebody_put_it(self):
        post = self.part("One")
        self.assertLess(self.page(post).index("Text</p>"), self.page(post).index('class="series"'))

        post.draft.content = with_block()
        post.draft.save()
        post.publish()
        page = self.page(post)
        self.box(post)
        places = [page.index(each) for each in ("Before</p>", 'class="series"', "After</p>")]
        self.assertEqual(places, sorted(places))

        Series.objects.update(shows_box=False)
        self.box(post)
        post.draft.content = written("Text")
        post.draft.save()
        post.publish()
        self.assertNotIn('class="series"', self.page(post))

    def test_the_box_stands_at_a_side_of_the_text(self):
        post = self.part("One")
        for position, classes in (
            ("regular", "series"),
            ("left", "series left"),
            ("right", "series right"),
        ):
            with self.subTest(position):
                post.draft.content = document(BLOCK | {"position": position}, paragraph("After"))
                post.draft.save()
                post.publish()
                self.assertIn(f'<nav class="{classes}" ', self.page(post))

    def test_an_unknown_position_is_refused(self):
        for position in ("above", 1, None):
            for on_page in (True, False):
                with self.subTest(position, on_page=on_page), self.assertRaises(ContentError):
                    render(document(BLOCK | {"position": position}), {}, on_page=on_page)

    def test_a_block_without_a_series_shows_nothing(self):
        for model in (Post, Page):
            entry = self.published(model, slug=model.__name__.lower())
            entry.draft.content = with_block()
            entry.draft.save()
            entry.publish()
            with self.subTest(model.__name__):
                page = self.page(entry)
                self.assertNotIn('class="series"', page)
                self.assertIn("After</p>", page)

    def test_a_series_without_public_parts_has_no_box(self):
        post = self.part("Hidden")
        post.set_unlisted(is_unlisted=True)
        post.save()
        self.assertNotIn('class="series"', self.page(post))

    def test_a_part_without_words_can_be_clicked(self):
        image = Image.objects.create(site=self.site, file="images/x.jpg", width=4, height=3)
        photo = make_entry(Post, site=self.site, kind="photo", draft__content=single(image))
        photo.publish(DAY)
        photo.set_series("Walks")
        photo.save()
        self.assertIn(">Untitled</a>", self.box(self.part("One")))
        self.assertIn(">Untitled</li>", self.box(photo))

    def test_lists_and_descriptions_leave_the_box_out(self):
        post = self.part("", kind="note", text="Tea")
        self.assertNotIn('class="series"', self.get("/").content.decode())
        self.assertIn('<meta name="description" content="Tea">', self.page(post))

    def test_a_description_leaves_out_a_box_at_a_side(self):
        post = self.part("", kind="note")
        for position in ("left", "right"):
            with self.subTest(position):
                block = BLOCK | {"position": position}
                post.draft.content = document(block, paragraph("Tea"))
                post.draft.save()
                post.publish()
                self.assertIn('<meta name="description" content="Tea">', self.page(post))

    def test_versions_differ_in_the_position_of_the_box(self):
        keys = {
            block.key
            for position in ("regular", "left", "right")
            for block in rendered_blocks(document(BLOCK | {"position": position}), {})
        }
        self.assertEqual(len(keys), 3)

    def test_a_name_is_text(self):
        post = self.part("<b>One</b>", name="<i>Walks</i>", slug="one")
        self.assertIn("&lt;i&gt;Walks&lt;/i&gt;</a>", self.box(post))
        self.assertIn("&lt;b&gt;One&lt;/b&gt;</li>", self.box(post))

    def test_feeds_and_markdown_link_to_the_series(self):
        Site.objects.update(ai_bots=Site.AIBots.SUPPORT)
        post = self.part("One")
        for ending in ("xml", "json"):
            with self.subTest(ending):
                feed = self.get(f"/feed.{ending}").content.decode()
                self.assertIn("http://ada.example/series/walks/", feed)
                self.assertNotIn("<nav", feed)
        markdown = self.get(f"/{post.address}.md").content.decode()
        self.assertIn("[Series: Walks](http://ada.example/series/walks/)", markdown)


class PageTest(SeriesCase):
    def test_the_page_lists_the_parts(self):
        self.part("One", date=DAY)
        self.part("Two", date=DAY - timedelta(days=1))
        Series.objects.update(description=document(paragraph("Along the coast")))
        for theme in SHIPPED_THEMES:
            Site.objects.update(theme=theme)
            with self.subTest(theme):
                page = self.get("/series/walks/").content.decode()
                self.assertIn("<title>Walks – ada</title>", page)
                self.assertIn('<meta name="description" content="Along the coast">', page)
                self.assertIn("Along the coast</p>", page)
                self.assertLess(page.index(">One</a>"), page.index(">Two</a>"))
                self.assertEqual(Site.objects.get(slug="ada").theme_error, "")

    def test_the_preview_image(self):
        def card() -> str:
            page = self.get("/series/walks/").content.decode()
            [path] = re.findall(r'property="og:image" content="[^"]*?(/card/[^"]+)"', page)
            return path

        part = self.part("One")
        old = card()
        self.assertTrue(old.startswith("/card/series/walks/"))
        response = self.get(old)
        self.assertEqual((response.status_code, response["Content-Type"]), (200, "image/jpeg"))
        self.assertEqual(sharing.series_card(self.site, Series.objects.get()).title, "Walks")

        # Another name needs another image, and the old address leads there.
        Series.objects.update(name="Hikes")
        self.assertNotEqual(card(), old)
        self.assertRedirects(self.get(old), card(), fetch_redirect_response=False)

        # Its name may belong to a hidden post alone.
        self.assertEqual(self.get(old, host="bob.example").status_code, 404)
        part.publish(timezone.now() + timedelta(days=1))
        self.assertEqual(self.get(old).status_code, 404)

    def test_a_series_without_public_parts_does_not_exist(self):
        self.part("Later", date=timezone.now() + timedelta(days=1))
        for path in ("/series/walks/", "/series/other/", "/series/"):
            with self.subTest(path):
                self.assertEqual(self.get(path).status_code, 404)
        self.part("One")
        self.assertEqual(self.get("/series/walks/", host="bob.example").status_code, 404)


class DetailsTest(WritingCase):
    def setUp(self):
        super().setUp()
        self.author = self.sign_in(Role.AUTHOR)
        self.post = self.draft()

    def draft(self, **fields: Any) -> Post:
        fields = {"draft__content": written("a")} | fields
        return cast(Post, self.entry(author=self.author, **fields))

    def change(self, action: str = "save", post: Post | None = None, **data: Any):
        post = post or self.post
        post.refresh_from_db()
        form = {"action": action, "revision": post.draft.revision}
        if action == "save":
            response = self.save_details(post, **data)
        else:
            response = self.client.post(self.url("change", post), form | data)
        post.refresh_from_db()
        return response

    def test_a_new_series_and_the_choice_of_a_known_one(self):
        self.change("publish", series="new", new_series=" My  walks ")
        series = Series.objects.get()
        self.assertEqual((series.name, series.slug), ("My walks", "my-walks"))
        self.assertEqual(series.site, self.site)
        self.assertEqual(self.post.series, series)

        other = self.draft()
        self.change("publish", post=other, series=series.pk)
        self.assertEqual(parts_of(series), [self.post, other])

        # The same name is the same series.
        third = self.draft()
        self.change("publish", post=third, series="new", new_series="MY WALKS")
        self.assertEqual(third.series, series)

        # A change of other details keeps the place.
        self.change("publish", series=series.pk, share_title="x")
        self.assertEqual(parts_of(series)[0], self.post)

        self.change("publish", series="")
        self.assertIsNone(self.post.series)

    def test_what_the_form_refuses(self):
        foreign = Series.objects.create(site=self.other_site, name="Foreign", slug="foreign")
        refused: list[dict[str, Any]] = [
            {"series": "new", "new_series": " "},
            {"series": "new", "new_series": "x" * 101},
            {"series": foreign.pk},
        ]
        for data in refused:
            with self.subTest(data):
                self.assertEqual(self.change("publish", **data).status_code, 200)
                self.assertIsNone(self.post.series)
                self.change(**data)
                self.assertIsNone(self.post.draft.shown_series)

    def test_the_choice_names_no_series_that_only_others_can_see(self):
        def series(name: str) -> Series:
            return Series.objects.create(site=self.site, name=name, slug=name.lower())

        def post(author: User, **fields: Any) -> Post:
            values: dict[str, Any] = {"draft__content": written("a"), "author": author} | fields
            return cast(Post, self.entry(**values))

        other, now = self.people[Role.EDITOR], timezone.now()
        post(other, series=series("Public")).publish()
        post(other, series=series("Planned")).publish(now + timedelta(days=1))
        # Somebody added it for everybody, and a choice in a draft does not hide it.
        update_draft(post(other), series=series("Chosen"))
        post(self.author, series=series("Own"))
        trashed = post(other, series=series("Trash"))
        Post.objects.filter(pk=trashed.pk).trash()
        series("Empty")

        def offered(entry: Post | Page) -> list[str]:
            form = self.client.get(self.url("edit", entry)).context["form"]
            return [name for key, name in form.fields["series"].choices if key and key != "new"]

        self.assertEqual(offered(self.post), ["Chosen", "Empty", "Own", "Public"])
        hidden = Series.objects.get(name="Planned")
        self.assertEqual(self.change("publish", series=hidden.pk).status_code, 200)

        # An editor chose it, so it stays.
        update_draft(self.post, series=hidden)
        self.assertEqual(offered(self.post), ["Chosen", "Empty", "Own", "Planned", "Public"])

        self.sign_in(Role.EDITOR)
        everything = ["Chosen", "Empty", "Own", "Planned", "Public", "Trash"]
        self.assertEqual(offered(self.post), everything)

    def test_pages_have_no_series(self):
        self.sign_in(Role.EDITOR)
        page = self.entry(Page)
        self.assertNotContains(self.client.get(self.url("edit", page)), 'name="series"')
        self.assertContains(self.client.get(self.url("edit", self.post)), 'name="series"')

    def test_the_editor_knows_the_box(self):
        self.change(series="new", new_series="Walks")
        data = self.data(self.client.get(self.url("edit", self.post)))
        parts = [{"title": "Hello", "isCurrent": True}]
        self.assertEqual(data["series"], {"name": "Walks", "parts": parts})

    def test_the_block_can_be_saved(self):
        self.assertEqual(self.save(self.post, content=with_block()).status_code, 200)

    def test_the_block_alone_is_no_text(self):
        only = {"root": {"type": "root", "children": [BLOCK]}}
        update_draft(self.post, content=only)
        response = self.change("publish", series="new", new_series="Walks")
        self.assertContains(response, "There is nothing to publish yet.")


class StudioTest(WritingCase):
    def setUp(self):
        super().setUp()
        found = [
            self.entry(draft__title=title, draft__content=written("a")) for title in ("One", "Two")
        ]
        self.posts = cast(list[Post], found)
        for post in self.posts:
            post.set_series("Walks")
            save_both(post)
        self.series = Series.objects.get()
        self.address = f"/studio/sites/ada/series/{self.series.pk}/"

    def parts(self) -> list[str]:
        return [post.draft.title for post in parts_of(self.series)]

    def test_editors_manage_the_series(self):
        for role, status in ((Role.EDITOR, 200), (Role.AUTHOR, 403)):
            self.sign_in(role)
            with self.subTest(role):
                self.assertEqual(self.client.get("/studio/sites/ada/series/").status_code, status)
                self.assertEqual(self.client.get(self.address).status_code, status)
                self.assertEqual(
                    'href="/studio/sites/ada/series/"'
                    in self.client.get("/studio/sites/ada/").content.decode(),
                    status == 200,
                )

    def test_the_number_of_posts_includes_drafts(self):
        other = Series.objects.create(site=self.site, name="Trips", slug="trips")
        update_draft(self.posts[0], series=other)
        self.sign_in(Role.EDITOR)
        rows = self.client.get("/studio/sites/ada/series/").context["rows"]
        self.assertEqual({each.name: each.post_count for each in rows}, {"Trips": 1, "Walks": 2})
        # Readers do not see the post there yet, so it has no place.
        self.assertEqual(parts_of(other), [])

    def test_a_new_series_starts_without_posts(self):
        self.sign_in(Role.EDITOR)
        add = "/studio/sites/ada/series/new/"
        data = {"name": " By  bike ", "description": json.dumps(document(paragraph("Two wheels")))}
        self.assertContains(self.client.post(add, data, follow=True), "By bike")
        new = Series.objects.get(name="By bike")
        self.assertEqual(
            (new.slug, new.description_text, new.shows_box), ("by-bike", "Two wheels", True)
        )
        self.assertContains(
            self.client.get(f"/studio/sites/ada/series/{new.pk}/"),
            "Choose the series in the details",
        )

        for name, message in {
            "WALKS": "Another series has this name.",
            "": "This field is required.",
        }.items():
            with self.subTest(name):
                response = self.client.post(
                    add, {"name": name, "description": json.dumps(document(paragraph("Kept")))}
                )
                self.assertContains(response, message)
                self.assertContains(response, "Kept")
        self.assertEqual(Series.objects.count(), 2)

        self.sign_in(Role.AUTHOR)
        self.assertEqual(self.client.post(add, {"name": "Mine"}).status_code, 403)

    def test_a_change_keeps_the_address(self):
        self.sign_in(Role.EDITOR)
        self.assertContains(self.client.get(self.address), "Two")
        data = {"name": "Hikes", "description": json.dumps(document(paragraph("By the sea")))}
        self.assertRedirects(self.client.post(self.address, data), "/studio/sites/ada/series/")
        self.series.refresh_from_db()
        self.assertEqual((self.series.name, self.series.slug), ("Hikes", "walks"))
        self.assertEqual(self.series.description_text, "By the sea")
        self.assertFalse(self.series.shows_box)

    def test_the_parts_change_places(self):
        self.sign_in(Role.EDITOR)
        move = f"{self.address}parts/{self.posts[1].pk}/move/"
        self.assertRedirects(self.client.post(move, {"direction": "up"}), self.address)
        self.assertEqual(self.parts(), ["Two", "One"])
        self.client.post(move, {"direction": "down"})
        self.assertEqual(self.parts(), ["One", "Two"])

        stranger = self.entry(draft__title="Stranger")
        address = f"{self.address}parts/{stranger.pk}/move/"
        self.assertEqual(self.client.post(address, {"direction": "up"}).status_code, 404)

    def test_every_change_locks_the_site_before_the_posts(self):
        """Two parts that are saved at once would otherwise wait for each other."""

        self.sign_in(Role.EDITOR)
        post = self.posts[0]
        form = {"revision": post.draft.revision}
        for address, data in (
            (self.url("change", post), {"action": "publish", **form}),
            ("/studio/sites/ada/posts/selected/", {"action": "trash", "selected": [post.pk]}),
        ):
            with self.subTest(address=address), CaptureQueriesContext(connection) as queries:
                self.assertEqual(self.client.post(address, data).status_code, 302)
            # FOR UPDATE and FOR NO KEY UPDATE.
            locks = [query["sql"] for query in queries if " UPDATE" in query["sql"]]
            self.assertIn('FROM "chapisho_site"', locks[0])

    def test_the_posts_outlive_their_series(self):
        self.sign_in(Role.EDITOR)
        data = {"selected": [self.series.pk]}
        response = self.client.post("/studio/sites/ada/series/selected/", data, follow=True)
        self.assertContains(response, "1 series is deleted.")
        self.assertEqual(Post.objects.filter(series=None).count(), 2)

    def test_the_series_of_another_site_are_out_of_reach(self):
        foreign = Series.objects.create(site=self.other_site, name="Foreign", slug="foreign")
        self.sign_in(Role.EDITOR)
        self.assertNotContains(self.client.get("/studio/sites/ada/series/"), "Foreign")
        self.assertEqual(
            self.client.get(f"/studio/sites/ada/series/{foreign.pk}/").status_code, 404
        )
        self.client.post("/studio/sites/ada/series/selected/", {"selected": [foreign.pk]})
        self.assertTrue(Series.objects.filter(pk=foreign.pk).exists())


class RenewedTest(PageFilesCase):
    """The box of each part shows all others, so their pages change together."""

    def setUp(self):
        super().setUp()
        self.stranger = self.published(draft__title="Stranger", slug="stranger")
        self.second = self.published(draft__title="Second", slug="second")
        for post in (self.post, self.second):
            post.set_series("Walks")
            save_both(post)
        self.series = Series.objects.get()
        self.path = f"/{self.post.address}/"
        self.update()

    def file(self) -> str:
        self.update()
        return self.text(f"{self.post.address}/index.html")

    def test_a_changed_part(self):
        self.assertIn("Second", self.get(self.path).content.decode())
        self.assertTrue(self.is_cached(self.path))
        stranger = self.text(f"{self.stranger.address}/index.html")

        with self.captureOnCommitCallbacks(execute=True):
            self.second.draft.title = "Rain"
            self.second.draft.save()
            self.second.publish()
        self.assertIn("Rain", self.get(self.path).content.decode())
        self.assertIn("Rain", self.file())
        self.assertEqual(self.text(f"{self.stranger.address}/index.html"), stranger)

    def test_a_part_that_leaves(self):
        self.get(self.path)
        data = {"action": "publish", "revision": 1}
        self.studio("change_post", self.second.pk, **data, series="")
        self.assertNotIn("Second", self.get(self.path).content.decode())
        self.assertNotIn("Second", self.file())

    def test_a_new_order_and_a_new_name(self):
        self.get(self.path)
        self.studio("move_part", self.series.pk, self.second.pk, direction="up")
        page = self.get(self.path).content.decode()
        self.assertLess(page.index("Second"), page.index('aria-current="true"'))

        self.studio("edit_series", self.series.pk, name="Hikes", shows_box="on")
        self.assertIn("Hikes", self.get(self.path).content.decode())
        self.assertIn("Hikes", self.file())
        self.assertIn("Hikes", self.text("series/walks/index.html"))

    def test_a_planned_part_appears_in_time(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.second.publish(timezone.now() + timedelta(hours=1))
        self.assertNotIn("Second", self.file())

        # Time alone changes no version.
        Post.objects.filter(pk=self.second.pk).update(published_at=timezone.now())
        self.assertIn("Second", self.file())

    def test_a_part_in_the_trash_is_gone_from_the_files_at_once(self):
        name = f"{self.post.address}/index.html"
        with self.without_worker():
            self.studio("change_post", self.second.pk, action="trash")
        self.assertNotIn(name, self.names())
        self.assertIn(f"{self.stranger.address}/index.html", self.names())
