# SPDX-License-Identifier: AGPL-3.0-or-later
"""Posts and pages in the trash: out of sight, whole again after a restoration, gone in the end."""

from datetime import timedelta
from typing import Any, cast
from unittest import mock

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from model_bakery import baker

from chapisho import announcing, tasks
from chapisho.models import (
    Domain,
    Entry,
    Folder,
    Image,
    Link,
    Mention,
    Page,
    PageAddress,
    Post,
    SentMention,
    Tag,
    User,
)
from tests.test_media import single
from tests.test_publishing import PublishingCase
from tests.test_writing import Role, written
from tests.utils import image_file, stored_image

Status = Entry.Status


class TrashCase(PublishingCase):
    def list_url(self, model: type[Entry] = Post, query: str = "") -> str:
        return reverse(f"{model._meta.model_name}s", args=["ada"]) + query

    def trash_url(self, query: str = "") -> str:
        return reverse("trash", args=["ada"]) + query

    def change(self, action: str, *entries: Entry | Image, query: str = ""):
        """Trashes entries of one kind in their list, or changes any in the trash."""

        if action == "trash":
            url = reverse(f"change_{type(entries[0])._meta.model_name}s", args=["ada"])
            keys = [str(entry.pk) for entry in entries]
        else:
            url = reverse("change_trash", args=["ada"])
            keys = [f"{entry._meta.model_name}-{entry.pk}" for entry in entries]
        data = {"action": action, "selected": keys}
        return self.client.post(url + query, data, follow=True)

    def trashed(self, author: User | None = None, **fields) -> Post | Page:
        entry = self.entry(author=author, **fields)
        type(entry).everything.filter(pk=entry.pk).update(trashed_at=timezone.now())
        return entry

    def shown(self, query: str = "", model: type[Entry] = Post) -> set[str]:
        response = self.client.get(self.list_url(model, query))
        return {row.entry.draft.title for row in response.context["rows"]}

    def in_trash(self, query: str = "") -> list[str]:
        response = self.client.get(self.trash_url(query))
        return [row.label for row in response.context["rows"]]


class TrashTest(TrashCase):
    def test_several_go_into_the_trash_and_back(self):
        self.sign_in(Role.EDITOR)
        for model in (Post, Page):
            with self.subTest(model):
                first, second, _rest = (
                    self.entry(model, draft__title=title) for title in ("One", "Two", "Three")
                )
                response = self.change("trash", first, second, query="?q=o")
                self.assertRedirects(response, self.list_url(model, "?q=o"))
                link = rf'2 entries are in the <a href="{self.trash_url()}"[^>]*>trash</a>\.'
                self.assertRegex(response.text, link)
                self.assertEqual(self.shown(model=model), {"Three"})
                self.assertCountEqual(self.in_trash(), ["One", "Two"])
                self.assertEqual(self.in_trash("?q=two"), ["Two"])

                response = self.change("restore", first, query="?q=o")
                self.assertRedirects(response, self.trash_url("?q=o"))
                self.assertEqual(self.shown(model=model), {"One", "Three"})

                response = self.change("delete", second)
                self.assertEqual(model.everything.count(), 2)

    def test_posts_and_pages_lie_there_together(self):
        self.sign_in(Role.EDITOR)
        oldest = self.trashed(draft__title="Oldest")
        latest = self.trashed(draft__title="Latest")
        # Each table counts for itself, so a post and a page may have the same key.
        page = self.entry(Page, pk=oldest.pk, draft__title="Page")
        now = timezone.now()
        for age, entry in enumerate((latest, page, oldest)):
            days_ago = now - timedelta(days=age)
            type(entry).everything.filter(pk=entry.pk).update(trashed_at=days_ago)

        self.assertEqual(self.in_trash(), ["Latest", "Page", "Oldest"])
        self.assertEqual(self.in_trash("?kind=post"), ["Latest", "Oldest"])
        self.assertEqual(self.in_trash("?kind=page"), ["Page"])
        self.assertEqual(self.in_trash("?kind=other"), ["Latest", "Page", "Oldest"])

        self.change("delete", page)
        self.assertEqual(self.in_trash(), ["Latest", "Oldest"])
        self.assertContains(self.change("restore", oldest, latest), "2 entries are back.")
        self.assertContains(self.client.get(self.trash_url()), "The trash is empty.")

    def test_the_pages_of_a_long_trash_keep_the_order(self):
        self.sign_in(Role.EDITOR)
        for title in ("One", "Two", "Three"):
            self.trashed(draft__title=title)
        with mock.patch("chapisho.trash.PER_PAGE", 2):
            self.assertEqual(self.in_trash(), ["Three", "Two"])
            self.assertEqual(self.in_trash("?page=2"), ["One"])

    def test_the_lists_know_no_trash(self):
        self.sign_in(Role.EDITOR)
        self.entry(draft__title="Kept")
        self.trashed(draft__title="Trashed")
        self.assertEqual(self.shown("?status=trash"), {"Kept"})
        self.assertNotContains(self.client.get(self.list_url()), 'value="trash">')

    def test_the_editor_uses_the_trash(self):
        post = self.published(self.sign_in(Role.AUTHOR))
        response = self.act(post, "trash")
        self.assertRedirects(response, self.list_url())
        self.assertFalse(Post.objects.exists())
        self.assertTrue(Post.everything.exists())
        for name in ("edit", "preview", "card"):
            with self.subTest(name):
                self.assertEqual(self.client.get(self.url(name, post)).status_code, 404)
        self.assertEqual(self.save(post).status_code, 404)

    def test_only_what_is_in_the_trash_is_deleted_or_restored(self):
        post = self.draft(self.sign_in(Role.EDITOR))
        self.change("delete", post)
        self.assertTrue(Post.objects.exists())
        self.assertNotContains(self.change("restore", post), "is back")
        self.assertEqual(self.change("explode", post).status_code, 400)
        url = reverse("change_posts", args=["ada"])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertEqual(self.client.post(url, {"action": "delete"}).status_code, 400)

        url = reverse("change_trash", args=["ada"])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.client.post(url, {"action": "delete", "selected": [str(post.pk), "post-", "x-1"]})
        self.assertTrue(Post.objects.exists())

    def test_nobody_changes_what_they_may_not_edit(self):
        contributor = self.sign_in(Role.CONTRIBUTOR)
        own = self.draft(contributor, draft__title="Own")
        published = self.published(contributor, draft__title="Published")
        other = self.draft(draft__title="Other")
        foreign = self.draft(draft__title="Foreign", site=self.other_site)

        response = self.client.get(self.list_url())
        self.assertContains(response, f'name="selected" value="{own.pk}"')
        self.assertNotContains(response, f'name="selected" value="{published.pk}"')
        self.change("trash", own, published, other, foreign)
        self.assertEqual(set(Post.objects.all()), {published, other, foreign})

        # The trash shows and changes the same ones.
        Post.everything.update(trashed_at=timezone.now())
        page = self.trashed(model=Page, draft__title="Page")
        for query in ("", "?kind=page"):
            self.assertCountEqual(self.in_trash(query), ["Own", "Published"])
        self.assertNotContains(self.client.get(self.trash_url()), '<option value="page"')
        self.change("delete", page)
        self.assertTrue(Page.everything.exists())
        self.change("restore", published, other, foreign)
        self.change("delete", published, other, foreign)
        self.assertEqual(Post.everything.count(), 4)
        self.assertFalse(Post.objects.exists())

        url = reverse("change_pages", args=["ada"])
        self.assertEqual(self.client.post(url, {"action": "trash"}).status_code, 403)

    def test_a_restored_post_is_as_it_was(self):
        post = cast(Post, self.published(self.sign_in(Role.AUTHOR)))
        post.set_tags(["Sea"])
        fields = ("status", "published_at", "slug", "code", "updated_at", "updated_at")
        before = Post.objects.filter(pk=post.pk).values(*fields).get()

        self.change("trash", post)
        self.assertFalse(Post.objects.all().public().exists())
        self.assertContains(self.change("restore", post), "1 entry is back.")
        self.assertEqual(Post.objects.all().public().values(*fields).get(), before)
        self.assertEqual(post.tags.get().name, "Sea")

    def test_a_page_in_the_trash_gives_its_address_away(self):
        self.sign_in(Role.EDITOR)
        old = self.published(model=Page)
        self.change("trash", old)
        new = self.published(model=Page)

        response = self.change("restore", old)
        self.assertContains(response, "“Hello” has the address hello-2 now")
        old.refresh_from_db()
        self.assertEqual((old.slug, new.slug, old.status), ("hello-2", "hello", Status.PUBLISHED))
        self.assertTrue(PageAddress.objects.filter(page=old, slug="hello-2").exists())

    def test_a_long_address_leaves_room_for_the_number(self):
        self.sign_in(Role.EDITOR)
        slug = "a" * 100
        old = self.trashed(model=Page, slug=slug)
        self.entry(Page, slug=slug)

        self.change("restore", old)
        old.refresh_from_db()
        self.assertEqual(old.slug, "a" * 98 + "-2")

    def test_the_trash_is_emptied_after_30_days(self):
        old, recent = self.trashed(draft__title="Old"), self.trashed(draft__title="Recent")
        kept = self.draft()
        limit = timezone.now() - timedelta(days=30, minutes=1)
        Post.everything.filter(pk=old.pk).update(trashed_at=limit)
        tasks.empty_trash.call()
        self.assertEqual(set(Post.everything.all()), {recent, kept})


class ImagesInTheTrashTest(TrashCase):
    def image(self, **fields) -> Image:
        values: dict[str, Any] = {
            "site": self.site,
            "file": "images/x.jpg",
            "width": 4,
            "height": 3,
        }
        return baker.make(Image, **(values | fields))

    def trash(self, *images: Image) -> None:
        url = reverse("trash_images", args=["ada"])
        self.client.post(url, {"selected": [image.pk for image in images]})

    def test_an_image_comes_back_as_it_was(self):
        self.sign_in(Role.EDITOR)
        folder = Folder.objects.create(site=self.site, name="Sea")
        image = self.image(name="Boat", alt="A boat", credit="Eve", folder=folder)
        before = Image.objects.filter(pk=image.pk).values().get()

        self.trash(image)
        self.assertEqual(self.in_trash(), ["Boat"])
        self.assertEqual(self.in_trash("?kind=image&q=eve"), ["Boat"])
        self.assertEqual(self.in_trash("?kind=post"), [])
        for name in ("media", "choose_images"):
            with self.subTest(name):
                page = self.client.get(reverse(name, args=["ada"]))
                self.assertEqual(page.context["rows"], [])
        for name in ("edit_image", "image"):
            with self.subTest(name):
                page = self.client.get(reverse(name, args=["ada", image.pk]))
                self.assertEqual(page.status_code, 404)

        self.assertContains(self.change("restore", image), "1 entry is back.")
        self.assertEqual(Image.objects.filter(pk=image.pk).values().get(), before)

    def test_entries_and_images_are_changed_together(self):
        self.sign_in(Role.EDITOR)
        post = self.trashed()
        image = self.image(pk=post.pk, trashed_at=timezone.now())
        self.change("delete", image)
        self.assertEqual((Post.everything.count(), Image.objects.count()), (1, 0))

        image = self.image(trashed_at=timezone.now())
        self.assertContains(self.change("delete", image, post), "2 entries are deleted.")
        self.assertEqual((Post.everything.count(), Image.objects.count()), (0, 0))

    def test_everybody_sees_their_own(self):
        author = self.people[Role.AUTHOR]
        now = timezone.now()
        mine = self.image(name="mine", uploaded_by=author, trashed_at=now)
        other = self.image(name="other", uploaded_by=self.people[Role.EDITOR], trashed_at=now)
        foreign = self.image(name="foreign", site=self.other_site, trashed_at=now)

        self.sign_in(Role.AUTHOR)
        self.assertEqual(self.in_trash(), ["mine"])
        self.change("delete", other, foreign)
        self.assertEqual(Image.objects.count(), 3)
        self.change("restore", mine)
        self.assertEqual(Image.objects.all().kept().get(), mine)

        self.sign_in(Role.EDITOR)
        self.assertEqual(self.in_trash(), ["other"])

    def test_an_open_editor_brings_an_image_back(self):
        # It holds the block for an undo, while somebody tidies the media.
        author = self.sign_in(Role.AUTHOR)
        image, post = self.image(uploaded_by=author), self.draft(author)
        self.trash(image)
        self.assertEqual(self.save(post, content=single(image)).status_code, 200)

        image.refresh_from_db()
        self.assertIsNone(image.trashed_at)
        self.trash(image)
        self.assertEqual(self.in_trash(), [])

    def test_the_same_upload_brings_an_image_back(self):
        user = self.sign_in(Role.EDITOR)
        image = stored_image(self.site, user, image_file())
        Image.objects.filter(pk=image.pk).update(alt="A boat", trashed_at=timezone.now())

        stored_image(self.site, user, image_file())
        found = Image.objects.get()
        self.assertEqual((found.pk, found.alt, found.trashed_at), (image.pk, "A boat", None))

    def test_they_go_after_30_days(self):
        now = timezone.now()
        self.image(trashed_at=now - timedelta(days=30, minutes=1))
        recent, kept = self.image(trashed_at=now), self.image()
        tasks.empty_trash.call()
        self.assertEqual(set(Image.objects.all()), {recent, kept})

    def test_the_task_locks_them_before_it_deletes_them(self):
        # A text that is being saved may bring one back at the same time.
        self.image(trashed_at=timezone.now() - timedelta(days=31))
        with CaptureQueriesContext(connection) as queries:
            tasks.empty_trash.call()
        found = [query["sql"] for query in queries if "chapisho_image" in query["sql"]]
        locks = [number for number, sql in enumerate(found) if "FOR UPDATE" in sql]
        deletes = [number for number, sql in enumerate(found) if sql.startswith("DELETE")]
        self.assertTrue(locks and deletes)
        self.assertLess(locks[0], deletes[0])


class EverywhereElseTest(TrashCase):
    def test_its_images_count_as_used(self):
        self.sign_in(Role.EDITOR)
        image = Image.objects.create(site=self.site, file="images/x.jpg", width=4, height=3)
        self.trashed(draft__title="Beach", draft__content=single(image))

        response = self.client.get(f"/studio/sites/ada/media/{image.pk}/")
        self.assertContains(response, "Beach (trash)")
        self.assertContains(response, f'href="{self.trash_url()}"')
        self.client.post("/studio/sites/ada/media/trash/", {"selected": [image.pk]})
        self.assertTrue(Image.objects.all().kept().exists())

    def test_its_webmentions_wait_with_it(self):
        self.sign_in(Role.EDITOR)
        post = self.draft()
        for status in ("waiting", "shown"):
            source = f"https://eve.example/{status}"
            Mention.objects.create(
                site=self.site, post=post, source=source, host="eve.example", status=status
            )
        pages = ("/studio/sites/ada/mentions/", "/studio/sites/ada/mentions/checked/")
        for path in pages:
            self.assertContains(self.client.get(path), "eve.example")

        self.change("trash", post)
        for path in (*pages, "/studio/sites/ada/"):
            with self.subTest(path):
                page = self.client.get(path)
                self.assertNotContains(page, "eve.example")
                self.assertNotContains(page, "waiting</span>")

        self.change("restore", post)
        self.assertEqual(Mention.objects.all().waiting().count(), 1)

    def test_tags_and_menus_leave_it_out(self):
        self.sign_in(Role.EDITOR)
        post, page = cast(Post, self.draft()), self.published(model=Page)
        post.set_tags(["Sea"])
        Link.objects.create(site=self.site, place="menu", page=page)
        self.change("trash", post)
        self.change("trash", page)

        self.assertContains(self.client.get("/studio/sites/ada/tags/"), "0 posts")
        self.assertTrue(Tag.objects.exists())
        response = self.client.get("/studio/sites/ada/settings/menus/")
        self.assertEqual(response.status_code, 403)
        self.sign_in(Role.ADMIN)
        response = self.client.get("/studio/sites/ada/settings/menus/")
        self.assertContains(response, "Not published, so the blog leaves it out")

    def test_other_sites_learn_about_it(self):
        Domain.objects.create(site=self.site, host="ada.example", is_primary=True)
        self.sign_in(Role.EDITOR)
        post = self.published()
        content = written("x")
        link = {"type": "link", "url": "https://bob.example/", "children": []}
        content["root"]["children"][0]["children"].append(link)
        post.draft.content = content
        post.draft.save()
        post.publish()

        with mock.patch.object(announcing, "send_mention"):
            announcing.announce_links.call()
            sent = SentMention.objects.get()
            for action, is_withdrawn in (("trash", True), ("restore", False)):
                with self.subTest(action):
                    self.change(action, post)
                    announcing.announce_links.call()
                    sent.refresh_from_db()
                    self.assertEqual(sent.is_withdrawn, is_withdrawn)
