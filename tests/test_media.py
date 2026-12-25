# SPDX-License-Identifier: AGPL-3.0-or-later
import json
import threading
from typing import Any
from unittest import mock

from django.test import TransactionTestCase
from django.test.utils import CaptureQueriesContext
from django.db import connection
from django.urls import reverse
from django.utils import timezone
from model_bakery import baker

from chapisho import content, media
from chapisho.models import Entry, EntryQuerySet, Image, Membership, Page, Post, Site, User
from tests.test_writing import Role, WritingCase, written


def showing(*blocks: dict[str, Any]) -> dict:
    return {"root": {"type": "root", "children": list(blocks)}}


def single(image: Image) -> dict:
    return showing({"type": "image", "image": image.pk})


class MediaTest(WritingCase):
    def image(self, **fields) -> Image:
        values: dict[str, Any] = {
            "site": self.site,
            "file": "images/x.jpg",
            "width": 4,
            "height": 3,
        }
        return baker.make(Image, **(values | fields))

    def page(self, **query):
        return self.client.get(reverse("media", args=["ada"]), query)

    def delete(self, image: Image, **fields):
        return self.client.post(reverse("delete_image", args=["ada", image.pk]), fields)

    def test_everybody_sees_the_images_they_may_use(self):
        author = self.people[Role.AUTHOR]
        self.image(name="mine.jpg", uploaded_by=author)
        self.image(name="theirs.jpg", uploaded_by=self.people[Role.EDITOR])
        self.image(name="elsewhere.jpg", site=self.other_site, uploaded_by=author)

        for role, names in (
            (Role.CONTRIBUTOR, set()),
            (Role.AUTHOR, {"mine.jpg"}),
            (Role.EDITOR, {"mine.jpg", "theirs.jpg"}),
        ):
            with self.subTest(role):
                self.sign_in(role)
                text = self.page().content.decode()
                known = ("mine.jpg", "theirs.jpg", "elsewhere.jpg")
                self.assertEqual({name for name in known if name in text}, names)

    def test_an_image_in_use_is_protected(self):
        self.sign_in(Role.EDITOR)
        image = self.image()
        gallery = showing({"type": "gallery", "images": [{"image": 0}, {"image": image.pk}]})
        uses: list[tuple[type[Post | Page], dict]] = [
            (Post, {"content": single(image)}),
            (Post, {"content": gallery}),
            (Page, {"content": single(image)}),
            # Readers still see it, although the working copy has another text.
            (Post, {"content": written("a"), "public_content": single(image)}),
        ]
        for model, fields in uses:
            with self.subTest(model=model, fields=fields):
                entry = self.entry(model, title="Holiday", **fields)
                self.assertContains(self.page(), self.url("edit", entry))
                self.assertRedirects(self.delete(image), reverse("media", args=["ada"]))
                self.assertTrue(Image.objects.filter(pk=image.pk).exists())
                self.assertContains(self.page(), "Holiday")
                entry.delete()

        self.delete(image)
        self.assertFalse(Image.objects.filter(pk=image.pk).exists())

    def test_only_blocks_that_show_an_image_count(self):
        # Nothing checks the unknown keys of a node, so anybody can save these.
        self.sign_in(Role.EDITOR)
        image = self.image()
        for value in ([image.pk], {"a": 1}, True, str(image.pk), image.pk):
            with self.subTest(value=value):
                paragraph = {"type": "paragraph", "children": [], "image": value}
                self.entry(content=showing(paragraph))
                response = self.page()
                self.assertEqual(response.status_code, 200)
                self.assertNotContains(response, "In use")

        self.delete(image)
        self.assertFalse(Image.objects.filter(pk=image.pk).exists())

    def test_a_post_deleted_meanwhile_is_no_use(self):
        image = self.image()
        self.entry(content=single(image))
        in_bulk = EntryQuerySet.in_bulk

        def deleted_before(entries, *args, **kwargs):
            Post.objects.all().delete()
            return in_bulk(entries, *args, **kwargs)

        with mock.patch.object(EntryQuerySet, "in_bulk", deleted_before):
            self.assertEqual(media.uses(self.site, {image.pk}), {image.pk: []})

    def test_the_editor_learns_that_an_image_is_gone(self):
        # Undo in an open editor brings it back. The text is saved nevertheless.
        post = self.entry(author=self.sign_in(Role.EDITOR))
        image = self.image()
        state = single(image)
        image.delete()
        response = self.save(post, content=state)
        gone = content.image_ids(state).pop()
        self.assertEqual(
            response.json(), {"revision": 2, "slug": "new", "excerpt": "", "missing": [gone]}
        )

    def test_who_deletes_what(self):
        for role, owner, deletes in (
            (Role.CONTRIBUTOR, Role.CONTRIBUTOR, True),
            (Role.CONTRIBUTOR, Role.AUTHOR, False),
            (Role.AUTHOR, Role.EDITOR, False),
            (Role.EDITOR, Role.AUTHOR, True),
        ):
            with self.subTest(role, owner=owner):
                self.sign_in(role)
                image = self.image(uploaded_by=self.people[owner])
                self.assertEqual(self.delete(image).status_code, 302 if deletes else 404)
                self.assertNotEqual(Image.objects.filter(pk=image.pk).exists(), deletes)

    def test_a_use_in_the_post_of_another_names_no_title(self):
        author = self.sign_in(Role.AUTHOR)
        image = self.image(uploaded_by=author)
        self.entry(author=self.people[Role.EDITOR], title="Secret", content=single(image))
        response = self.page()
        self.assertContains(response, "In use")
        self.assertNotContains(response, "Secret")
        self.delete(image)
        self.assertTrue(Image.objects.filter(pk=image.pk).exists())

    def test_the_number_of_queries_does_not_grow(self):
        self.sign_in(Role.EDITOR)

        def count() -> int:
            with CaptureQueriesContext(connection) as queries:
                self.page()
            return len(queries)

        self.entry(content=single(self.image(uploaded_by=self.people[Role.AUTHOR])))
        self.page()
        before = count()
        for _number in range(5):
            image = self.image(uploaded_by=baker.make("chapisho.User"))
            self.entry(content=single(image))
        self.assertEqual(count(), before)

    def test_deleting_returns_to_the_same_page(self):
        self.sign_in(Role.EDITOR)
        response = self.delete(self.image(), page="3")
        self.assertEqual(response["Location"], reverse("media", args=["ada"]) + "?page=3")

    def test_saving_locks_the_images_it_adds(self):
        # A deletion waits for the lock, and then finds the use.
        post = self.entry(author=self.sign_in(Role.EDITOR))
        image = self.image()
        with CaptureQueriesContext(connection) as queries:
            self.assertEqual(self.save(post, content=single(image)).status_code, 200)
        locks = [q["sql"] for q in queries if "chapisho_image" in q["sql"] and "FOR " in q["sql"]]
        self.assertEqual(len(locks), 1)


class DeletionDuringSaveTest(TransactionTestCase):
    def test_an_image_added_meanwhile_stays(self):
        site = Site.objects.create(name="ada", slug="ada")
        user = baker.make(User)
        baker.make(Membership, user=user, site=site, role=Role.EDITOR)
        post = Post.objects.create(site=site, author=user)
        image = baker.make(Image, site=site, file="images/x.jpg", width=4, height=3)

        def delete() -> None:
            self.client.force_login(user)
            self.client.post(reverse("delete_image", args=["ada", image.pk]))
            connection.close()

        thread = threading.Thread(target=delete)
        saver = self.client_class()
        saver.force_login(user)
        state = {"title": "", "content": single(image), "revision": 0}
        stored = Entry.save

        def slow_save(entry, **kwargs) -> None:
            # The deletion arrives after the checks of the save, and before its commit.
            thread.start()
            thread.join(0.5)
            stored(entry, **kwargs)

        with mock.patch.object(Entry, "save", slow_save):
            url = reverse("save_post", args=["ada", post.pk])
            response = saver.post(url, json.dumps(state), content_type="application/json")
        thread.join(10)

        self.assertEqual(response.status_code, 200)
        self.assertTrue(Image.objects.filter(pk=image.pk).exists())


class KindTest(WritingCase):
    def create(self, **fields) -> Post:
        response = self.client.post(reverse("new_post", args=["ada"]), fields)
        self.assertEqual(response.status_code, 302)
        return Post.objects.get(pk=response["Location"].rstrip("/").rpartition("/")[2])

    def test_each_kind_has_its_own_start(self):
        self.sign_in(Role.CONTRIBUTOR)
        self.assertEqual(self.create().kind, "article")
        for kind in Post.Kind:
            with self.subTest(kind):
                post = self.create(kind=kind)
                self.assertEqual(post.kind, kind)
                response = self.client.get(self.url("edit", post))
                self.assertEqual(self.data(response)["kind"], kind)

        response = self.client.post(reverse("new_post", args=["ada"]), {"kind": "poem"})
        self.assertEqual(response.status_code, 400)

    def test_a_page_has_no_kind(self):
        self.sign_in(Role.EDITOR)
        response = self.client.post(reverse("new_page", args=["ada"]), {"kind": "note"})
        self.assertEqual(response.status_code, 302)

    def test_the_list_shows_the_beginning_of_a_text_without_a_title(self):
        self.sign_in(Role.EDITOR)
        self.entry(title="", kind="note", content=written("Fish & <chips> " + "x " * 200))
        response = self.client.get(reverse("posts", args=["ada"]))
        self.assertContains(response, "Fish &amp; &lt;chips&gt; x")
        self.assertContains(response, "Note")
        self.assertNotContains(response, "x " * 100)

    def test_a_note_gets_an_address_without_a_title(self):
        user = self.sign_in(Role.AUTHOR)
        post = self.entry(author=user, title="", kind="note", content=written("Hi"), slug="note")
        post.publish(timezone.now())
        self.assertTrue(Post.objects.all().public().exists())


class ExcerptTest(WritingCase):
    def test_blocks_are_separate_words(self):
        heading = {"type": "heading", "tag": "h2", "children": [{"type": "text", "text": "One"}]}
        bold = [{"type": "text", "text": "T"}, {"type": "text", "text": "wo", "format": 1}]
        state = showing(heading, {"type": "paragraph", "children": bold})
        self.assertEqual(content.excerpt(state), "One Two")
        self.assertEqual(content.excerpt({}), "")
        heading = {"type": "heading", "tag": "h4", "children": [{"type": "text", "text": "One"}]}
        state = written("Two")
        state["root"]["children"].insert(0, heading)
        self.assertEqual(content.excerpt(state), "One Two")
        self.assertLessEqual(len(content.excerpt(written("word " * 99))), 100)
