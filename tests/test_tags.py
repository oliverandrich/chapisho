# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tags on the blog and in the studio, and the archive of all posts."""

import json
import re
from datetime import UTC, datetime, timedelta

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from django.utils.html import escape

from chapisho import theme as themes
from chapisho.models import Domain, Image, Membership, Page, Post, Series, Site, Tag
from tests.entries import make_entry, save_both
from tests.test_blog import DAY, BlogCase
from tests.test_content import document, paragraph
from tests.test_media import showing, single
from tests.test_writing import WritingCase, written
from tests.utils import SHIPPED_THEMES, without_classes, words_of_link


class TagPageTest(BlogCase):
    def tagged(self, *names: str, **fields) -> Post:
        post = self.published(**fields)
        post.set_tags(names)
        return post

    def test_a_tag_lists_its_posts(self):
        post = self.tagged("Sea & Sun", "Travel", draft__title="Beach")
        self.tagged("Travel", draft__title="Mountain")

        response = self.get(f"/{post.address}/")
        link = '<a href="/tag/sea-sun/" rel="tag">Sea &amp; Sun</a>'
        self.assertIn(link, without_classes(response.text))
        response = self.get("/tag/sea-sun/")
        self.assertIn("<h1>Sea &amp; Sun</h1>", without_classes(response.text))
        self.assertContains(response, "<title>Sea &amp; Sun – ada</title>")
        self.assertContains(response, "Beach")
        self.assertNotContains(response, "Mountain")

    def test_the_first_page_of_a_tag_shows_its_description(self):
        self.site.description = document(paragraph("Notes from the coast"))
        self.site.save()
        # One more than any theme shows on a page.
        for n in range(13):
            self.tagged("Sea", draft__title=f"Post {n}")
        Tag.objects.update(description=document(paragraph("Waves <& wind>")))

        for theme in SHIPPED_THEMES:
            Site.objects.update(theme=theme)
            with self.subTest(theme):
                self.assertContains(self.get("/tag/sea/"), "Waves &lt;&amp; wind&gt;</p>")
                self.assertNotContains(self.get("/tag/sea/page/2/"), "wind&gt;</p>")

    def test_other_sites_get_the_description_of_a_tag(self):
        self.site.description = document(paragraph("Notes from the coast"))
        self.site.save()
        self.tagged("Sea")
        self.assertContains(self.get("/tag/sea/"), 'content="Notes from the coast"', count=2)

        Tag.objects.update(description=document(paragraph("Waves and wind")))
        response = self.get("/tag/sea/")
        self.assertContains(response, '<meta name="description" content="Waves and wind">')
        self.assertContains(response, '<meta property="og:description" content="Waves and wind">')

    def test_a_tag_without_public_posts_does_not_exist(self):
        self.tagged("Secret", date=timezone.now() + timedelta(days=1))
        draft = make_entry(Post, site=self.site, draft__title="Draft")
        draft.set_tags(["Hidden"])
        for path in ("/tag/secret/", "/tag/hidden/", "/tag/nothing/", "/tag/"):
            with self.subTest(path=path):
                self.assertEqual(self.get(path).status_code, 404)

        self.tagged("Sea")
        self.assertEqual(self.get("/tag/sea/", host="bob.example").status_code, 404)

    def test_a_long_tag_has_pages(self):
        for number in range(11):
            self.tagged("Sea", draft__title=f"Post {number}", date=DAY + timedelta(days=number))
        self.assertContains(self.get("/tag/sea/"), 'href="/tag/sea/page/2/"')
        response = self.get("/tag/sea/page/2/")
        self.assertContains(response, "Post 0<")
        self.assertContains(response, 'href="/tag/sea/"')
        self.assertEqual(self.get("/tag/sea/page/3/").status_code, 404)
        self.assertRedirects(
            self.get("/tag/sea/page/1/"), "/tag/sea/", 301, fetch_redirect_response=False
        )

    def test_the_number_of_queries_does_not_grow(self):
        for _ in range(3):
            self.tagged("Sea", "Sun")
        # The host, the count, the posts, their tags, the links of the site and its account
        # on Mastodon.
        with self.assertNumQueries(6):
            self.get()


class ArchiveTest(BlogCase):
    def test_every_post_stands_under_its_year(self):
        self.published(draft__title="Old", date=datetime(2024, 3, 1, tzinfo=UTC))
        # In Berlin, the new year has begun.
        self.published(draft__title="Party", date=datetime(2024, 12, 31, 23, 30, tzinfo=UTC))
        self.published(
            draft__title="", slug="", text="A note", date=datetime(2025, 5, 1, tzinfo=UTC)
        )
        self.published(Page, draft__title="Imprint", slug="imprint")
        make_entry(Post, site=self.site, draft__title="Draft")
        self.site.time_zone = "Europe/Berlin"
        self.site.save()

        text = self.get("/archive/").content.decode()
        order = ["2025</h2>", "A note", "Party", "2024</h2>", "Old"]
        places = [text.index(each) for each in order]
        self.assertEqual(places, sorted(places))
        self.assertNotIn("Imprint", text)
        self.assertNotIn("Draft", text)

    def test_a_photo_without_words_has_a_name(self):
        image = Image.objects.create(site=self.site, file="images/x.jpg", width=4, height=3)
        for kind, name in (("photo", "Photo"), ("article", "Untitled")):
            with self.subTest(kind=kind):
                post = make_entry(Post, site=self.site, kind=kind, draft__content=single(image))
                post.publish()
                found = words_of_link(self.get("/archive/").text, f"/{post.address}/")
                self.assertEqual(found, name)
                self.assertContains(self.get(f"/{post.address}/"), "<title>ada</title>")

    def test_a_photo_without_a_title_is_called_by_its_caption(self):
        shown, other = (
            Image.objects.create(
                site=self.site, file=f"images/{name}.jpg", width=4, height=3, alt=f"The {name}"
            )
            for name in ("sea", "wood")
        )
        gallery = {"type": "gallery", "images": [{"image": shown.pk}, {"image": other.pk}]}
        words = paragraph("Three walks in the fog")
        series = Series.objects.create(site=self.site, name="Walks", slug="walks")
        for blocks, title, name in (
            ([gallery | {"caption": "Two <walks>"}, words], "", "Two <walks>"),
            ([gallery, words], "", "Three walks in the fog"),
            ([gallery], "", "The sea"),
            ([gallery | {"caption": "Two walks"}], "Fog", "Fog"),
        ):
            with self.subTest(name):
                Post.objects.all().delete()
                post = make_entry(
                    Post,
                    site=self.site,
                    kind="photo",
                    draft__title=title,
                    draft__content=showing(*blocks),
                )
                post.draft.series = series
                post.publish()
                for path in ("/archive/", "/series/walks/"):
                    found = words_of_link(self.get(path).text, f"/{post.address}/")
                    self.assertEqual(found, name)
                article = make_entry(
                    Post,
                    site=self.site,
                    draft__title="Part",
                    draft__content=written("a"),
                    series=series,
                )
                article.publish()
                found = words_of_link(self.get(f"/{article.address}/").text, f"/{post.address}/")
                self.assertEqual(found, name)

    def test_an_icon_names_the_kind_of_each_post(self):
        icons = set()
        for kind, label in Post.Kind.choices:
            with self.subTest(kind=kind):
                Post.objects.all().delete()
                self.published(draft__title="Fog", kind=kind)
                posts = self.get("/archive/").text.partition("<main")[2].partition("</main>")[0]
                [icon] = re.findall(r"<svg.*?</svg>", posts, re.DOTALL)
                self.assertIn(f'role="img" aria-label="{label}"', icon)
                icons.add(icon.partition(">")[2])
        self.assertEqual(len(icons), len(Post.Kind))

    def test_the_words_of_a_note_end_with_a_whole_word(self):
        for text, name in (
            ("Cinnamon rolls " * 9, "Cinnamon rolls " * 4 + "Cinnamon rolls…"),
            ("x" * 90, "x" * 79 + "…"),
        ):
            with self.subTest(text):
                self.published(draft__title="", slug="", text=text, kind="note")
                self.assertContains(self.get("/archive/"), f">{name}<")

    def test_the_archive_shows_the_day_alone(self):
        self.published(date=datetime(2024, 12, 30, tzinfo=UTC))
        for name in themes.names():
            for language, day in (("en", "Dec. 30"), ("de", "30. Dez.")):
                with self.subTest(theme=name, language=language):
                    Site.objects.filter(pk=self.site.pk).update(theme=name, language=language)
                    self.assertContains(self.get("/archive/"), f">{day}</time>")

    def test_the_images_of_the_archive_need_one_query(self):
        def count() -> int:
            with CaptureQueriesContext(connection) as queries:
                self.get("/archive/")
            return len(queries)

        counts = []
        for number in range(3):
            image = Image.objects.create(
                site=self.site, file=f"images/{number}.jpg", width=4, height=3
            )
            make_entry(Post, site=self.site, kind="photo", draft__content=single(image)).publish()
            counts.append(count())
        self.assertEqual(len(set(counts)), 1)

    def test_a_long_archive_has_pages(self):
        posts = [
            Post(
                site=self.site,
                code=f"{n:04}",
                status="published",
                published_at=DAY + timedelta(days=n),
                title=f"Post {n}.",
                content=written("Text"),
            )
            for n in range(101)
        ]
        Post.objects.bulk_create(posts)
        response = self.get("/archive/")
        self.assertContains(response, "Post 100.")
        self.assertNotContains(response, "Post 0.")
        self.assertContains(response, 'href="/archive/page/2/"')
        self.assertContains(self.get("/archive/page/2/"), "Post 0.")
        self.assertEqual(self.get("/archive/page/3/").status_code, 404)
        self.assertRedirects(
            self.get("/archive/page/1/"), "/archive/", 301, fetch_redirect_response=False
        )

    def test_the_timeline_leads_to_the_archive(self):
        self.assertNotContains(self.get(), "/archive/")
        self.published()
        self.assertContains(self.get(), 'href="/archive/"')

    def test_no_page_takes_the_address(self):
        page = make_entry(Page, site=self.site, draft__title="Archive")
        page.save()
        page.take_address("")
        self.assertEqual(page.slug, "archive-2")


class TagManagementTest(WritingCase):
    def setUp(self):
        super().setUp()
        self.post = make_entry(Post, site=self.site, draft__title="Hello", draft__revision=1)
        self.post.set_tags(["Sea", "Sun"])
        save_both(self.post)
        self.sea, self.sun = Tag.objects.order_by("name")

    def rename(self, tag: Tag, name: str):
        return self.client.post(f"/studio/sites/ada/tags/{tag.pk}/", {"name": name})

    def delete(self, *tags: Tag):
        data = {"selected": [tag.pk for tag in tags]}
        return self.client.post("/studio/sites/ada/tags/selected/", data, follow=True)

    def test_editors_manage_the_tags(self):
        for role, status in ((Membership.Role.EDITOR, 200), (Membership.Role.AUTHOR, 403)):
            self.sign_in(role)
            with self.subTest(role):
                self.assertEqual(self.client.get("/studio/sites/ada/tags/").status_code, status)
                address = f"/studio/sites/ada/tags/{self.sea.pk}/"
                self.assertEqual(self.client.get(address).status_code, status)
                link = 'href="/studio/sites/ada/tags/"'
                self.assertEqual(
                    link in self.client.get("/studio/sites/ada/").content.decode(), status == 200
                )

    def test_a_new_name_keeps_the_address_and_the_posts(self):
        self.sign_in(Membership.Role.EDITOR)
        self.assertRedirects(self.rename(self.sea, "  The   sea "), "/studio/sites/ada/tags/")
        self.sea.refresh_from_db()
        self.assertEqual((self.sea.name, self.sea.slug), ("The sea", "sea"))
        self.assertEqual(self.post.tags.count(), 2)

        self.rename(self.sea, "THE SEA")
        self.sea.refresh_from_db()
        self.assertEqual(self.sea.name, "THE SEA")

    def test_the_page_of_a_tag_links_to_the_blog_once_it_has_readers(self):
        Domain.objects.create(site=self.site, host="ada.example", is_primary=True)
        self.sign_in(Membership.Role.EDITOR)
        address = f"/studio/sites/ada/tags/{self.sea.pk}/"
        self.assertNotContains(self.client.get(address), "ada.example/tag/")

        self.post.draft.tags.set([self.sea])
        self.post.publish()
        self.assertContains(self.client.get(address), "ada.example/tag/sea/</a>")

    def test_an_unusable_name_says_why(self):
        self.sign_in(Membership.Role.EDITOR)
        for name, message in (
            ("sun", "Another tag has this name."),
            ("a, b", "A tag has no comma."),
            ("", "This field is required."),
        ):
            with self.subTest(name=name):
                self.assertContains(self.rename(self.sea, name), message)
        self.sea.refresh_from_db()
        self.assertEqual(self.sea.name, "Sea")

    def test_a_details_form_from_before_the_rename_changes_nothing(self):
        self.sign_in(Membership.Role.EDITOR)
        data = {
            "action": "publish",
            "revision": self.post.draft.revision,
            "tags": "Sea, Sun",
        }
        self.rename(self.sea, "Ocean")
        response = self.client.post(self.url("change", self.post), data, follow=True)
        self.assertContains(response, "Somebody changed this in another window.")
        self.post.refresh_from_db()
        self.assertEqual({tag.name for tag in self.post.draft.shown_tags}, {"Ocean", "Sun"})

    def test_a_deletion_waits_for_a_post_that_is_being_saved(self):
        self.sign_in(Membership.Role.EDITOR)
        with CaptureQueriesContext(connection) as queries:
            self.delete(self.sea)
        statements = [query["sql"] for query in queries]
        lock = next(n for n, sql in enumerate(statements) if "FOR NO KEY UPDATE" in sql)
        read = next(n for n, sql in enumerate(statements) if 'FROM "chapisho_tag"' in sql)
        self.assertLess(lock, read)

    def test_deleting_a_tag_leaves_the_posts(self):
        self.sign_in(Membership.Role.EDITOR)
        self.assertContains(self.client.get("/studio/sites/ada/tags/"), "1 post")
        self.assertContains(self.delete(self.sea), "1 tag is deleted.")
        self.assertEqual([tag.name for tag in self.post.tags.all()], ["Sun"])

    def test_the_filters_find_tags(self):
        self.sign_in(Membership.Role.EDITOR)
        Tag.objects.create(site=self.site, name="Seal", slug="seal")
        for query, names in {
            "": ["Sea", "Seal", "Sun"],
            "?q=SEA": ["Sea", "Seal"],
            "?use=unused": ["Seal"],
            "?use=used": ["Sea", "Sun"],
            "?use=x": ["Sea", "Seal", "Sun"],
            "?q=sun&use=unused": [],
        }.items():
            with self.subTest(query=query):
                response = self.client.get(f"/studio/sites/ada/tags/{query}")
                self.assertEqual([tag.name for tag in response.context["rows"]], names)
        self.assertContains(response, "No entry matches")

    def test_a_new_description_disturbs_no_open_editor(self):
        self.sign_in(Membership.Role.EDITOR)
        before = self.post.draft.revision
        data = {"name": "Sea", "description": json.dumps(document(paragraph("Waves")))}
        self.client.post(f"/studio/sites/ada/tags/{self.sea.pk}/", data)
        self.sea.refresh_from_db()
        self.assertTrue(self.sea.description)
        self.post.draft.refresh_from_db()
        self.assertEqual(self.post.draft.revision, before)

    def test_the_editor_suggests_known_tags_of_own_drafts(self):
        author = self.sign_in(Membership.Role.AUTHOR)
        Tag.objects.create(site=self.site, name="Seal", slug="seal")
        first, second = (
            make_entry(Post, site=self.site, author=author, draft__title="Own") for _n in range(2)
        )
        first.draft.set_tags(["Seal"])
        response = self.client.get(self.url("edit", second))
        self.assertIn("Seal", response.context["data"]["tags"])

        self.sign_in(Membership.Role.CONTRIBUTOR)
        own = make_entry(Post, site=self.site, author=self.people[Membership.Role.CONTRIBUTOR])
        response = self.client.get(self.url("edit", own))
        self.assertNotIn("Seal", response.context["data"]["tags"])

    def test_the_number_of_posts_includes_drafts(self):
        self.sign_in(Membership.Role.EDITOR)
        seal = Tag.objects.create(site=self.site, name="Seal", slug="seal")
        self.post.draft.tags.set([seal])
        kept, trashed = (make_entry(Post, site=self.site) for _n in range(2))
        kept.set_tags(["Sea"])
        trashed.set_tags(["Sea"])
        Post.objects.filter(pk=trashed.pk).trash()

        rows = self.client.get("/studio/sites/ada/tags/").context["rows"]
        found = {tag.name: tag.post_count for tag in rows}
        # The first post has "Sea" and "Sun" for its readers, and "Seal" in its draft.
        self.assertEqual(found, {"Sea": 2, "Seal": 1, "Sun": 1})

    def test_a_change_leads_back_to_the_same_list(self):
        self.sign_in(Membership.Role.EDITOR)
        query = "?q=s&use=used"
        page = self.client.get(f"/studio/sites/ada/tags/{query}")
        for path, attribute in (("selected/", "action"), (f"{self.sea.pk}/", "href")):
            with self.subTest(path=path):
                address = f"/studio/sites/ada/tags/{path}{query}"
                self.assertContains(page, f'{attribute}="{escape(address)}"')
                response = self.client.post(address, {"name": "Seas"})
                self.assertRedirects(response, f"/studio/sites/ada/tags/{query}")

    def test_a_refused_name_stays_in_the_form(self):
        self.sign_in(Membership.Role.EDITOR)
        waves = json.dumps(document(paragraph("Waves")))
        data = {"name": "sun", "description": waves}
        response = self.client.post(f"/studio/sites/ada/tags/{self.sea.pk}/", data)
        self.assertContains(response, 'value="sun"')
        self.assertContains(response, "Waves")
        # The heading keeps the stored name.
        self.assertContains(response, "Sea</h1>")

    def test_several_tags_are_deleted(self):
        foreign = Tag.objects.create(site=self.other_site, name="Foreign", slug="foreign")
        seal = Tag.objects.create(site=self.site, name="Seal", slug="seal")
        self.sign_in(Membership.Role.AUTHOR)
        self.assertEqual(self.delete(self.sea).status_code, 403)

        self.sign_in(Membership.Role.EDITOR)
        self.assertEqual(self.client.get("/studio/sites/ada/tags/selected/").status_code, 405)
        response = self.delete(self.sea, seal, foreign)
        # The number leaves out the posts that lost a tag.
        self.assertContains(response, "2 tags are deleted.")
        self.assertEqual(set(Tag.objects.all()), {self.sun, foreign})
        self.assertEqual(self.post.tags.get(), self.sun)

    def test_the_tags_of_another_site_are_out_of_reach(self):
        self.sign_in(Membership.Role.EDITOR)
        foreign = Tag.objects.create(site=self.other_site, name="Foreign", slug="foreign")
        self.assertNotContains(self.client.get("/studio/sites/ada/tags/"), "Foreign")
        self.assertEqual(self.rename(foreign, "Mine").status_code, 404)
        self.delete(foreign)
        self.assertTrue(Tag.objects.filter(name="Foreign").exists())

    def test_the_editor_suggests_only_tags_that_the_person_can_see(self):
        self.post.publish()
        hidden = make_entry(Post, site=self.site, draft__title="Draft")
        hidden.set_tags(["Secret"])

        author = self.sign_in(Membership.Role.AUTHOR)
        own = make_entry(Post, site=self.site, author=author, draft__title="Own")
        own.set_tags(["Mine", "Sun"])
        response = self.client.get(self.url("edit", own))
        self.assertEqual(response.context["data"]["tags"], ["Sun", "Mine", "Sea"])

        self.sign_in(Membership.Role.EDITOR)
        response = self.client.get(self.url("edit", own))
        self.assertEqual(response.context["data"]["tags"], ["Sun", "Mine", "Sea", "Secret"])
