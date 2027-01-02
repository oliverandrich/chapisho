# SPDX-License-Identifier: AGPL-3.0-or-later
"""A blog from Ghost or WordPress moves into a site: entries, images and old addresses."""

from copy import deepcopy
from datetime import UTC, datetime
from typing import Any
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.tasks import TaskResultStatus
from django.urls import reverse
from django_tasks_db.models import DBTaskResult
from model_bakery import baker

from chapisho import announcing, importing, outbound
from chapisho.ghost import PLACE
from chapisho.models import (
    Domain,
    Entry,
    Image,
    ImportedEntry,
    Membership,
    OldAddress,
    Page,
    Post,
    SentMention,
    Tag,
    User,
)
from chapisho.outbound import Answer
from tests.test_bookmarks import headers
from tests.test_ghost import DATA, OLD, block, exported, lexical, words
from tests.test_site_look import LookCase
from tests.test_wordpress import UPLOADS, item
from tests.test_wordpress import exported as wordpress_export
from tests.utils import image_file

State = ImportedEntry.State


class ImportCase(LookCase):
    def setUp(self):
        super().setUp()
        self.visits: list[str] = []
        self.answers = {
            f"{OLD}/": (200, b"<title>Old</title>"),
            f"{OLD}/content/images/a.jpg": (200, image_file().read()),
        }
        web = mock.patch.object(outbound, "request", self.request)
        web.start()
        self.addCleanup(web.stop)

    def request(self, url: str, **_options: object) -> Answer:
        self.visits.append(url)
        if url not in self.answers:
            raise OSError("Nobody answers.")
        status, body = self.answers[url]
        return Answer(url, status, headers("image/jpeg"), body)

    def upload(self, data: dict[str, Any], address: str = f"{OLD}/"):
        # The tasks of the tests run as soon as the transaction ends.
        with self.captureOnCommitCallbacks(execute=True):
            return self.post(
                "import_settings",
                address=address,
                export=SimpleUploadedFile("export.json", exported(data)),
            )

    def data(self, *blocks, **fields: Any) -> dict[str, Any]:
        """An export with one published post."""

        post = {
            "id": "1",
            "title": "Going sovereign",
            "slug": "going-sovereign",
            "type": "post",
            "status": "published",
            "visibility": "public",
            "published_at": "2025-03-04T05:06:07.000Z",
            "updated_at": "2025-04-01T00:00:00.000Z",
            "lexical": lexical(*(blocks or [block("paragraph", words("Hello"))])),
        }
        return deepcopy(DATA) | {"posts": [post | fields], "posts_meta": []}

    def bring(self, *blocks, **fields: Any) -> Entry:
        """Import one post or page."""

        self.assertRedirects(self.upload(self.data(*blocks, **fields)), self.url)
        item = ImportedEntry.objects.get()
        entry = item.post or item.page
        assert entry is not None, item.problems
        return entry

    @property
    def url(self) -> str:
        return reverse("import_settings", args=["ada"])

    def page(self) -> str:
        return self.client.get(self.url).content.decode()


class EntryTest(ImportCase):
    def test_a_post(self):
        post = self.bring(custom_excerpt="Short")

        assert isinstance(post, Post)
        self.assertEqual((post.title, post.excerpt), ("Going sovereign", "Short"))
        self.assertEqual(post.author, self.admin)
        self.assertEqual(post.published_at, datetime(2025, 3, 4, 5, 6, 7, tzinfo=UTC))
        self.assertEqual(post.updated_at, datetime(2025, 4, 1, tzinfo=UTC))
        self.assertFalse(post.has_changes)
        self.assertEqual([tag.name for tag in post.tags.all()], ["Sea"])
        response = self.get("/going-sovereign/")
        self.assertRedirects(response, f"/{post.address}/", 301)
        self.assertContains(self.get(f"/{post.address}/"), "<p>Hello</p>")

    def test_a_page_keeps_its_address(self):
        page = self.bring(type="page", slug="about")
        self.assertIsInstance(page, Page)
        self.assertEqual(page.slug, "about")
        self.assertContains(self.get("/about/"), "Hello")

    def test_a_page_whose_address_is_taken(self):
        self.published(Page, slug="about")
        self.assertEqual(self.bring(type="page", slug="about").slug, "about-2")

    def test_what_nobody_could_read_becomes_a_draft(self):
        for fields in (
            {"status": "draft", "published_at": None},
            {"status": "scheduled", "published_at": "2099-01-01T00:00:00.000Z"},
            {"visibility": "paid"},
        ):
            with self.subTest(fields=fields):
                post = self.bring(slug=f"a-{len(fields)}-{fields.get('status')}", **fields)
                self.assertEqual(post.status, Post.Status.DRAFT)
                self.assertEqual(post.draft.title, "Going sovereign")
                self.assertEqual(self.get(f"/{post.address}/").status_code, 404)
        self.assertIn("Only members could read it", self.page())

    def test_nobody_is_told(self):
        link = block("paragraph", block("link", words("x"), url="https://sea.example/"))
        post = self.bring(link)
        assert isinstance(post, Post)
        self.assertIs(post.shares_on_mastodon, False)
        announcing.announce_links.call()
        self.assertFalse(SentMention.objects.exists())

    def test_the_author(self):
        ada = baker.make(User, email="ADA@old.example")
        self.assertEqual(self.bring(slug="a").author, self.admin)
        baker.make(Membership, user=ada, site=self.site, role="author")
        self.assertEqual(self.bring(slug="b").author, ada)

    def test_a_tag_keeps_its_address(self):
        data = self.data()
        data["tags"][0] = {"id": "8", "name": "Sea, sun", "slug": "the-sea"}
        self.upload(data)
        self.assertEqual(Tag.objects.values_list("name", "slug").get(), ("Sea sun", "the-sea"))

    def test_a_known_tag_is_used(self):
        tag = Tag.objects.create(site=self.site, name="sea", slug="water")
        post = self.bring()
        assert isinstance(post, Post)
        self.assertEqual(post.tags.get(), tag)

    def test_long_texts_fit(self):
        post = self.bring(title="a" * 300, custom_excerpt="b" * 400, slug="c" * 190)
        self.assertEqual((len(post.title), len(post.excerpt), len(post.slug)), (250, 300, 100))
        self.assertEqual(self.get(f"/{'c' * 190}/").status_code, 301)


class ImageTest(ImportCase):
    IMAGE = f"{PLACE}/content/images/a.jpg"

    def test_an_image_in_the_text_and_as_the_cover(self):
        post = self.bring(
            block("image", src=self.IMAGE, alt="A boat", caption="Boat"), feature_image=self.IMAGE
        )

        image = Image.objects.get()
        self.assertEqual((image.name, image.alt), ("a.jpg", "A boat"))
        self.assertEqual(image.uploaded_by, self.admin)
        self.assertEqual(post.cover, {"image": image.pk, "caption": ""})
        self.assertEqual(self.visits.count(f"{OLD}/content/images/a.jpg"), 1)
        self.assertContains(self.get(f"/{post.address}/"), image.file.url)

    def test_a_missing_image(self):
        for name, answer in (("b", (404, b"")), ("c", (200, b"<svg/>"))):
            with self.subTest(name=name):
                address = f"/content/images/{name}.jpg"
                self.answers[OLD + address] = answer
                post = self.bring(block("image", src=PLACE + address), slug=name)
                self.assertEqual(post.status, Post.Status.PUBLISHED)
                self.assertIn(f"An image could not be loaded: {OLD}{address}", self.page())


class SecondImportTest(ImportCase):
    def test_it_changes_nothing(self):
        post = self.bring()
        post.draft.title = "Mine"
        post.draft.save()

        self.upload(self.data())

        self.assertEqual(Post.objects.get().draft.title, "Mine")
        self.assertEqual(ImportedEntry.objects.get().state, State.KNOWN)

    def test_it_leaves_the_trash_alone(self):
        post = self.bring()
        Post.objects.filter(pk=post.pk).update(trashed_at=datetime.now(UTC))
        self.upload(self.data())
        self.assertEqual(Post.everything.count(), 1)
        self.assertEqual(ImportedEntry.objects.get().state, State.KNOWN)

    def test_a_page_with_the_address_of_a_post(self):
        self.bring(slug="sea")
        page = self.bring(slug="sea", type="page")
        self.assertIsInstance(page, Page)
        self.upload(self.data(slug="sea", type="page"))
        self.assertEqual(ImportedEntry.objects.get().page, page)
        self.assertEqual(Page.objects.count(), 1)

    def test_a_deleted_entry_comes_again(self):
        self.bring().delete()
        self.assertFalse(OldAddress.objects.exists())
        self.bring()
        self.assertEqual(Post.objects.count(), 1)


class ReportTest(ImportCase):
    def test_a_text_of_an_old_ghost(self):
        self.upload(self.data(lexical=None, html="<p>Old</p>"))
        self.assertFalse(Post.objects.exists())
        self.assertIn("Its text has an old format", self.page())

    def test_one_broken_entry_stops_no_other(self):
        data = self.data()
        data["posts"].append(data["posts"][0] | {"id": "2", "slug": "b", "lexical": "{]"})
        with mock.patch.object(importing.logger, "exception") as log:
            self.upload(data)
        log.assert_called_once()

        self.assertEqual(Post.objects.get().slug, "going-sovereign")
        states = ImportedEntry.objects.order_by("pk").values_list("state", flat=True)
        self.assertEqual([*states], [State.DONE, State.SKIPPED])
        self.assertIn("It could not be imported", self.page())

    def test_a_lost_task_keeps_nothing_waiting(self):
        with mock.patch.object(importing.import_entry.__class__, "enqueue"):
            self.upload(self.data())
        item = ImportedEntry.objects.get()
        task = baker.make(
            DBTaskResult,
            task_path=importing.import_entry.module_path,
            status=TaskResultStatus.RUNNING,
        )
        self.assertNotIn("Start the import", self.page())

        DBTaskResult.objects.filter(pk=task.pk).update(status=TaskResultStatus.FAILED)

        page = self.page()
        self.assertIn("It could not be imported", page)
        self.assertIn("Start the import", page)
        item.refresh_from_db()
        self.assertEqual((item.state, item.data), (State.SKIPPED, {}))

    def test_no_text_stays_behind(self):
        self.bring()
        self.assertEqual(ImportedEntry.objects.get().data, {})

    def test_a_title_is_text(self):
        self.bring(title="<b>Bold</b>", codeinjection_head="<style></style>")
        self.assertIn("&lt;b&gt;Bold&lt;/b&gt;", self.page())


class FormTest(ImportCase):
    def refuse(self, message: str, **fields: Any):
        self.assertContains(self.upload(self.data(), **fields), message)
        self.assertFalse(ImportedEntry.objects.exists())

    def test_the_old_blog_has_to_answer(self):
        self.refuse("does not answer", address="https://gone.example/")
        self.answers[f"{OLD}/"] = (503, b"")
        self.refuse("does not answer")

    def test_the_domain_may_not_lead_here(self):
        Domain.objects.create(site=self.site, host="old.example")
        self.refuse("Import first")

    def test_another_file(self):
        file = SimpleUploadedFile("export.json", b"{}")
        response = self.post("import_settings", address=f"{OLD}/", export=file)
        self.assertContains(response, "This is no export of Ghost or WordPress.")


class WordPressTest(ImportCase):
    def setUp(self):
        super().setUp()
        self.answers[f"{UPLOADS}/a.jpg"] = (200, image_file().read())

    def upload_items(self, *items: str):
        with self.captureOnCommitCallbacks(execute=True):
            file = SimpleUploadedFile("export.xml", wordpress_export(*items))
            response = self.post("import_settings", address=f"{OLD}/", export=file)
        self.assertRedirects(response, self.url)

    def test_a_post(self):
        text = f'a\n\n[caption id="x"]<img src="{UPLOADS}/a.jpg">Boat[/caption]'
        self.upload_items(item(text=text, terms=[("category", "boats", "Boats")]))

        post = Post.objects.get()
        self.assertEqual(post.published_at, datetime(2025, 3, 4, 5, 6, 7, tzinfo=UTC))
        self.assertEqual(post.updated_at, datetime(2025, 4, 1, tzinfo=UTC))
        self.assertEqual(Tag.objects.values_list("name", "slug").get(), ("Boats", "boats"))
        page = self.get(f"/{post.address}/")
        self.assertContains(page, Image.objects.get().file.url)
        self.assertContains(page, "<figcaption>Boat</figcaption>")
        for path in ("/2025/03/04/going-sovereign/", "/?p=7"):
            with self.subTest(path=path):
                self.assertRedirects(self.get(path), f"/{post.address}/", 301)
        self.assertRedirects(self.get("/category/boats/"), "/tag/boats/", 301)

    def test_a_draft_that_was_published_later_is_known(self):
        self.upload_items(item(status="draft", name="", link=f"{OLD}/?p=7"))
        self.upload_items(item())
        self.assertEqual(ImportedEntry.objects.get().state, State.KNOWN)
        self.assertEqual(Post.objects.get().status, Post.Status.DRAFT)

    def test_two_blogs_with_the_same_numbers(self):
        self.upload_items(item())
        other = item(title="Other").replace(OLD, "https://other.example")
        self.upload_items(other)
        self.assertEqual(Post.objects.count(), 2)
        first = Post.objects.get(title="Going sovereign")
        self.assertRedirects(self.get("/?p=7"), f"/{first.address}/", 301)

    def test_what_nobody_should_read(self):
        self.upload_items(item(status="private"), item(id=8, password="x", type="page"))
        for entry in (Post.objects.get(), Page.objects.get()):
            self.assertEqual(entry.status, Post.Status.DRAFT)
        self.assertIn("It was private or had a password", self.page())

    def test_entries_of_a_plugin(self):
        self.upload_items(item(), item(id=8, type="product"))
        self.assertIn("Entries of a plugin were not imported: 1", self.page())
