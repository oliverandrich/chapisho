# SPDX-License-Identifier: AGPL-3.0-or-later
"""The feeds of a blog: valid Atom and JSON Feed with the whole text of each post."""

from datetime import timedelta
from importlib import import_module
from typing import Any
from xml.etree import ElementTree

from django.apps import apps
from django.db import connection
from django.utils import timezone

from chapisho.models import Image, Page, Post
from tests.test_content import document, node
from tests.test_blog import DAY, BlogCase
from tests.test_media import showing
from tests.test_writing import written
from tests.utils import without_classes

ATOM = "{http://www.w3.org/2005/Atom}"


class FeedCase(BlogCase):
    def atom(self, path: str = "/feed.xml") -> ElementTree.Element:
        response = self.get(path)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/atom+xml; charset=utf-8")
        return ElementTree.fromstring(response.content)

    def json(self, path: str = "/feed.json") -> dict[str, Any]:
        response = self.get(path)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/feed+json")
        return response.json()

    def titles(self, path: str) -> list[str]:
        """The titles of the posts, which both formats agree on."""

        found = [entry.findtext(f"{ATOM}title") for entry in self.atom(path).iter(f"{ATOM}entry")]
        items = self.json(path.replace(".xml", ".json"))["items"]
        self.assertEqual([item.get("title") for item in items], found)
        return [str(title) for title in found]


class FeedTest(FeedCase):
    def test_a_post_with_everything_a_reader_needs(self):
        post = self.published(title="Sea & Sun", text="Whole <text>")
        post.set_tags(["Travel"])
        link = f"http://ada.example/{post.address}/"

        feed = self.atom()
        self.assertEqual(feed.findtext(f"{ATOM}title"), "ada")
        self.assertEqual(feed.findtext(f"{ATOM}author/{ATOM}name"), "ada")
        links = {each.get("rel"): each.get("href") for each in feed.findall(f"{ATOM}link")}
        self.assertEqual(
            links, {"alternate": "http://ada.example/", "self": "http://ada.example/feed.xml"}
        )
        entry = feed.find(f"{ATOM}entry")
        assert entry is not None
        content, tag = entry.find(f"{ATOM}content"), entry.find(f"{ATOM}category")
        assert content is not None and tag is not None
        self.assertEqual((content.get("type"), content.text), ("html", "<p>Whole &lt;text&gt;</p>"))
        self.assertEqual(tag.get("term"), "Travel")
        self.assertEqual(entry.findtext(f"{ATOM}published"), "2026-05-04T12:00:00+00:00")

        feed = self.json()
        self.assertEqual(feed["version"], "https://jsonfeed.org/version/1.1")
        self.assertEqual(feed["feed_url"], "http://ada.example/feed.json")
        item = feed["items"][0]
        self.assertEqual(item["content_html"], "<p>Whole &lt;text&gt;</p>")
        self.assertEqual((item["title"], item["url"]), ("Sea & Sun", link))
        self.assertEqual(item["tags"], ["Travel"])
        self.assertEqual(item["id"], entry.findtext(f"{ATOM}id"))

    def test_only_what_readers_may_see(self):
        self.published(title="Old")
        self.published(title="New", date=DAY + timedelta(days=1))
        self.published(title="Later", date=timezone.now() + timedelta(days=1))
        self.published(Page, title="Imprint", slug="imprint")
        Post.objects.create(site=self.site, title="Draft")
        foreign = Post(site=self.other, title="Foreign", content=written("Text"))
        foreign.publish()
        self.assertEqual(self.titles("/feed.xml"), ["New", "Old"])

    def test_a_note_has_no_title(self):
        self.published(title="", slug="", kind="note", text="Just a thought")
        self.assertNotIn("title", self.json()["items"][0])
        # Atom requires one.
        entry = self.atom().find(f"{ATOM}entry")
        assert entry is not None
        self.assertEqual(entry.findtext(f"{ATOM}title"), "Just a thought")

    def test_the_text_works_outside_the_blog(self):
        image = Image.objects.create(
            site=self.site, file="images/x.jpg", width=1600, height=900, has_variants=True
        )
        link = {"type": "text", "text": "a", "format": 0}
        links = [
            {"type": "link", "url": url, "children": [link]}
            for url in ("/about/", "#top", "//cdn.example/x", "https://other.example/")
        ]
        post = Post(site=self.site, title="Links")
        post.content = showing(
            {"type": "image", "image": image.pk}, {"type": "paragraph", "children": links}
        )
        post.publish()

        html = self.json()["items"][0]["content_html"]
        self.assertIn('src="http://ada.example/media/images/x.jpg"', html)
        self.assertNotIn("srcset", html)
        for url in (
            "http://ada.example/about/",
            f"http://ada.example/{post.address}/#top",
            "//cdn.example/x",
            "https://other.example/",
        ):
            self.assertIn(f'href="{url}"', html)

    def test_characters_that_xml_forbids_are_left_out(self):
        post = self.published(title="A\x0bB", text="C\x1fD\ufffeE")
        post.set_tags(["F\x02G"])
        self.assertEqual(self.titles("/feed.xml"), ["AB"])
        self.assertIn("<p>CDE</p>", self.json()["items"][0]["content_html"])

    def test_the_newest_posts_only(self):
        for number in range(21):
            self.published(title=f"P{number}", date=DAY + timedelta(days=number))
        self.assertEqual(self.titles("/feed.xml"), [f"P{n}" for n in range(20, 0, -1)])

    def test_an_unchanged_feed_is_not_sent_again(self):
        self.published()
        for path in ("/feed.xml", "/feed.json"):
            with self.subTest(path=path):
                headers = {"host": "ada.example", "if-none-match": self.get(path)["ETag"]}
                self.assertEqual(self.client.get(path, headers=headers).status_code, 304)

    def test_the_number_of_queries_does_not_grow(self):
        for _ in range(3):
            self.published().set_tags(["Sea"])
        # The host, the posts and their tags.
        with self.assertNumQueries(3):
            self.get("/feed.xml")


class CodeTest(FeedCase):
    def test_only_the_page_shows_code_in_colors(self):
        post = self.published()
        code = {"type": "text", "text": "return 1", "format": 0}
        post.content = document(node("code", code, language="python"))
        post.publish(DAY)

        self.assertContains(self.get(f"/{post.address}/"), '<span class="code-keyword">return')
        html = self.json()["items"][0]["content_html"]
        self.assertEqual(html, '<pre><code class="language-python">return 1</code></pre>')


class IdentityTest(FeedCase):
    def test_a_post_keeps_its_id_and_tells_only_public_changes(self):
        post = self.published()
        before = self.json()["items"][0]

        # The autosave changes the draft, and the address may change too.
        post.refresh_from_db()
        post.title, post.slug = "Draft of an update", "other"
        post.save()
        after = self.json()["items"][0]
        self.assertEqual(after["id"], before["id"])
        self.assertNotEqual(after["url"], before["url"])
        self.assertEqual(after["date_modified"], before["date_modified"])

        post.publish()
        updated = self.json()["items"][0]
        self.assertGreater(updated["date_modified"], before["date_modified"])
        self.assertEqual(updated["date_published"], before["date_published"])

    def test_a_planned_post_is_new_on_its_day(self):
        date = timezone.now() + timedelta(days=1)
        self.assertEqual(self.published(date=date).public_updated_at, date)

    def test_the_migration_dates_existing_posts(self):
        post = self.published()
        draft = Post.objects.create(site=self.site, title="Draft")
        Post.objects.update(public_updated_at=None)
        migration = import_module("chapisho.migrations.0010_public_updated_at")
        with connection.schema_editor() as editor:
            migration.add_dates(apps, editor)
        post.refresh_from_db()
        draft.refresh_from_db()
        self.assertEqual((post.public_updated_at, draft.public_updated_at), (DAY, None))


class ChoiceTest(FeedCase):
    def test_feeds_of_one_kind_or_tag(self):
        self.published(title="Article").set_tags(["Sea"])
        self.published(title="Note", kind="note", date=DAY + timedelta(days=1))
        self.published(title="Photo", kind="photo", date=DAY + timedelta(days=2)).set_tags(["Sea"])
        for path, titles in (
            ("/feed/articles.xml", ["Article"]),
            ("/feed/notes.xml", ["Note"]),
            ("/feed/photos.xml", ["Photo"]),
            ("/tag/sea/feed.xml", ["Photo", "Article"]),
        ):
            with self.subTest(path=path):
                self.assertEqual(self.titles(path), titles)
        self.assertEqual(self.atom("/tag/sea/feed.xml").findtext(f"{ATOM}title"), "ada – Sea")

        self.site.language = "de"
        self.site.save()
        self.assertEqual(self.json("/feed/notes.json")["title"], "ada – Notizen")

    def test_every_feed_has_an_id_of_its_own(self):
        self.published().set_tags(["Sea"])
        paths = ("/feed.xml", "/feed/notes.xml", "/tag/sea/feed.xml")
        ids = [self.atom(path).findtext(f"{ATOM}id") for path in paths]
        self.assertEqual(ids, [f"http://ada.example{path}" for path in paths])

    def test_unknown_feeds_are_missing(self):
        draft = Post.objects.create(site=self.site, title="Draft")
        draft.set_tags(["Secret"])
        for path in ("/feed/pages.xml", "/tag/secret/feed.xml", "/tag/nothing/feed.json"):
            with self.subTest(path=path):
                self.assertEqual(self.get(path).status_code, 404)

    def test_an_empty_blog_has_an_empty_feed(self):
        self.assertEqual(self.titles("/feed.xml"), [])

    def test_the_pages_of_the_blog_name_their_feeds(self):
        self.published().set_tags(["Sea"])
        link = '<link rel="alternate" type="application/atom+xml" title="{}" href="{}">'
        for path in ("/", "/tag/sea/", "/archive/", "/hello/"):
            with self.subTest(path=path):
                response = self.get(path)
                status = response.status_code
                self.assertContains(response, link.format("ada", "/feed.xml"), status_code=status)
        self.assertContains(self.get(), link.format("ada – Notes", "/feed/notes.xml"))
        self.assertContains(self.get("/tag/sea/"), link.format("ada – Sea", "/tag/sea/feed.xml"))
        self.assertIn('<a href="/feed.xml">Feed</a>', without_classes(self.get("/").text))
