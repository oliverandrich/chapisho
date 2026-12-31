# SPDX-License-Identifier: AGPL-3.0-or-later
import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest import mock
from urllib.parse import urlencode

from django.conf import settings
from django.db import connection
from django.test import SimpleTestCase, TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.text import slugify
from model_bakery import baker

from chapisho import tasks, writing
from chapisho.models import Entry, Image, Membership, Page, Post, Site, User
from tests.entries import make_entry, update_draft

Role = Membership.Role


def written(text: str) -> dict:
    paragraph = {"type": "paragraph", "children": [{"type": "text", "text": text}]}
    return {"root": {"type": "root", "children": [paragraph]}}


class WritingCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.site, cls.other_site = (Site.objects.create(name=n, slug=n) for n in ("ada", "bob"))
        cls.people = {role: baker.make(User) for role in Role}
        for role, user in cls.people.items():
            baker.make(Membership, user=user, site=cls.site, role=role)

    def sign_in(self, role: Role) -> User:
        self.client.force_login(self.people[role])
        return self.people[role]

    def entry(self, model: type[Post | Page] = Post, **fields: Any) -> Post | Page:
        values: dict[str, Any] = {
            "site": self.site,
            "draft__title": "Hello",
            "draft__revision": 1,
        } | fields
        return make_entry(model, **values)

    def url(self, name: str, entry: Entry) -> str:
        return reverse(f"{name}_{entry._meta.model_name}", args=[entry.site.slug, entry.pk])

    def save(self, entry: Entry, **changes):
        state = {
            "title": "New",
            "content": written("a"),
            "revision": entry.draft.revision,
        } | changes
        url = self.url("save", entry)
        return self.client.post(url, json.dumps(state), content_type="application/json")

    def save_details(self, entry: Entry, *, revision: int | None = None, **details):
        """What the editor sends after a change in the panel. It leaves out nothing but these."""

        draft = type(entry).objects.get(pk=entry.pk).draft
        text = {name: getattr(draft, name) for name in ("title", "excerpt", "cover", "content")}
        number = draft.revision if revision is None else revision
        return self.save(entry, **text, revision=number, details=urlencode(details))

    def data(self, response) -> dict:
        found = re.search(
            r'<script id="editor-data" type="application/json">(.*?)</script>',
            response.content.decode(),
        )
        assert found
        return json.loads(found[1])


class SaveTest(WritingCase):
    def test_a_text_that_no_page_could_show_is_refused(self):
        post = self.entry(author=self.sign_in(Role.AUTHOR))
        response = self.save(post, content=written("&" * 300_000))
        self.assertEqual(response.status_code, 400)
        self.assertIn("too long", response.json()["message"])

    def test_the_working_copy_is_saved(self):
        user = self.sign_in(Role.CONTRIBUTOR)
        post = self.entry(author=user)

        response = self.save(post, title="  A \n title ", content=written("Text"))
        answer = response.json()
        self.assertEqual((answer["revision"], answer["slug"]), (2, "a-title"))

        post.refresh_from_db()
        self.assertEqual((post.draft.title, post.draft.content), ("A title", written("Text")))

    def test_readers_of_a_published_post_see_nothing_of_it(self):
        user = self.sign_in(Role.AUTHOR)
        post = self.entry(
            author=user,
            draft__title="Old",
            status="published",
            slug="old",
            published_at=timezone.now(),
            title="Old",
            content=written("old"),
        )

        self.assertEqual(self.save(post).status_code, 200)
        post.refresh_from_db()
        self.assertEqual((post.draft.title, post.title), ("New", "Old"))
        self.assertEqual(post.content, written("old"))

    def test_an_older_state_never_overwrites_a_newer_one(self):
        post = self.entry(
            author=self.sign_in(Role.AUTHOR), draft__revision=5, draft__content=written("newer")
        )
        self.assertEqual(self.save(post, revision=4).status_code, 409)
        # A revision nobody handed out, such as after a restored backup.
        self.assertEqual(self.save(post, revision=6).status_code, 409)

        post.refresh_from_db()
        self.assertEqual((post.draft.revision, post.draft.content), (5, written("newer")))

    def test_a_repeated_request_after_a_change_of_the_details_is_a_conflict(self):
        post = self.entry(author=self.sign_in(Role.AUTHOR))
        opened = post.draft.revision
        self.save(post)
        # Another window changed the details, which this one does not show.
        post.draft.refresh_from_db()
        post.draft.share_title = "Look"
        post.draft.revision += 1
        post.draft.save()

        self.assertEqual(self.save(post, revision=opened).status_code, 409)

    def test_a_repeated_request_is_no_conflict(self):
        # The browser sends the same state again when the answer got lost.
        post = self.entry(author=self.sign_in(Role.AUTHOR))
        for _attempt in range(2):
            answer = self.save(post, revision=1).json()
            self.assertEqual((answer["revision"], answer["slug"]), (2, "new"))

    def test_only_a_state_of_the_editor_is_saved(self):
        post = self.entry(author=self.sign_in(Role.AUTHOR))
        wrong = [
            {"title": "x" * 251},
            {"title": "a\0b"},
            {"title": 1},
            {"revision": "1"},
            {"revision": None},
            {"content": {"root": {"type": "root", "children": [{"type": "script"}]}}},
            {"content": None},
        ]
        for changes in wrong:
            with self.subTest(changes):
                response = self.save(post, **changes)
                self.assertEqual(response.status_code, 400)
                self.assertTrue(response.json()["message"])

        for body in ("", "[]", "{", '{"title": "\\ud800", "content": {}, "revision": 1}'):
            with self.subTest(body):
                url = self.url("save", post)
                response = self.client.post(url, body, content_type="application/json")
                self.assertEqual(response.status_code, 400)

        post.refresh_from_db()
        self.assertEqual((post.draft.title, post.draft.revision), ("Hello", 1))

    def test_who_may_save(self):
        mine, theirs = "mine", "theirs"
        allowed = {
            (Role.CONTRIBUTOR, mine),
            (Role.AUTHOR, mine),
            (Role.EDITOR, mine),
            (Role.EDITOR, theirs),
            (Role.ADMIN, mine),
            (Role.ADMIN, theirs),
        }
        for role in Role:
            for owner in (mine, theirs):
                with self.subTest(role, owner=owner):
                    user = self.sign_in(role)
                    post = self.entry(author=user if owner == mine else baker.make(User))
                    for response in (self.save(post), self.client.get(self.url("edit", post))):
                        status = 200 if (role, owner) in allowed else 404
                        self.assertEqual(response.status_code, status)

                    page = self.entry(Page, author=user)
                    for response in (self.save(page), self.client.get(self.url("edit", page))):
                        status = 200 if role in {Role.EDITOR, Role.ADMIN} else 403
                        self.assertEqual(response.status_code, status)

    def test_a_contributor_loses_the_post_with_its_publication(self):
        user = self.sign_in(Role.CONTRIBUTOR)
        for status, answer in (("review", 200), ("published", 403)):
            with self.subTest(status):
                post = self.entry(
                    author=user,
                    status=status,
                    slug=status,
                    published_at=timezone.now(),
                    content={},
                )
                self.assertEqual(self.save(post).status_code, answer)
                self.assertEqual(self.client.get(self.url("edit", post)).status_code, answer)

    def test_the_entry_belongs_to_the_site_of_the_address(self):
        self.sign_in(Role.ADMIN)
        post = self.entry(site=self.other_site)
        url = reverse("save_post", args=["ada", post.pk])
        state = {"title": "x", "content": {}, "revision": 1}
        response = self.client.post(url, json.dumps(state), content_type="application/json")
        self.assertEqual(response.status_code, 404)


class NewEntryTest(WritingCase):
    def test_a_new_post_opens_in_the_editor_and_is_listed_once_written(self):
        user = self.sign_in(Role.CONTRIBUTOR)
        response = self.client.post(reverse("new_post", args=["ada"]))
        post = Post.objects.get()
        self.assertRedirects(response, self.url("edit", post))
        self.assertEqual((post.author, post.site, post.status), (user, self.site, "draft"))

        listing = reverse("posts", args=["ada"])
        self.assertNotContains(self.client.get(listing), self.url("edit", post))
        self.save(post, title="Written")
        self.assertContains(self.client.get(listing), "Written")

    def test_opening_an_address_creates_nothing(self):
        self.sign_in(Role.ADMIN)
        self.assertEqual(self.client.get(reverse("new_post", args=["ada"])).status_code, 405)
        self.assertFalse(Post.objects.exists())

    def test_entries_nobody_wrote_in_are_deleted_after_a_month(self):
        old, new = timezone.now() - timedelta(days=31), timezone.now()
        for model in (Post, Page):
            for revision, created_at in ((0, old), (0, new), (1, old)):
                entry = self.entry(model, draft__revision=revision)
                model.objects.filter(pk=entry.pk).update(created_at=created_at)

        tasks.prune_unwritten_entries.call()
        for model in (Post, Page):
            left = {(entry.draft.revision, entry.created_at) for entry in model.objects.all()}
            self.assertEqual(left, {(0, new), (1, old)})


class ListTest(WritingCase):
    def test_the_posts_of_a_site(self):
        user = self.sign_in(Role.CONTRIBUTOR)
        mine = self.entry(author=user, draft__title="Mine")
        self.entry(author=self.people[Role.ADMIN], draft__title="Theirs")
        self.entry(site=self.other_site, author=user, draft__title="Elsewhere")

        response = self.client.get(reverse("posts", args=["ada"]))
        self.assertContains(response, self.url("edit", mine))
        self.assertNotContains(response, "Theirs")
        self.assertNotContains(response, "Elsewhere")

        self.sign_in(Role.EDITOR)
        response = self.client.get(reverse("posts", args=["ada"]))
        self.assertContains(response, "Mine")
        self.assertContains(response, "Theirs")

    def test_a_post_the_account_may_not_edit_is_no_link(self):
        user = self.sign_in(Role.CONTRIBUTOR)
        post = self.entry(
            author=user,
            status="published",
            slug="a",
            published_at=timezone.now(),
            content={},
        )
        response = self.client.get(reverse("posts", args=["ada"]))
        self.assertContains(response, "Hello")
        self.assertNotContains(response, self.url("edit", post))

    def test_the_state_of_a_post(self):
        self.sign_in(Role.EDITOR)
        public = {"content": {}, "draft__content": {}, "title": "Hello"}
        now = timezone.now()
        later = now + timedelta(days=1)
        states: dict[str, tuple[str, dict[str, Any]]] = {
            "draft": ("Draft", {}),
            "review": ("In review", {"status": "review"}),
            "published": ("Published", {"status": "published", "published_at": now} | public),
            "scheduled": ("Scheduled", {"status": "published", "published_at": later} | public),
        }
        for stage, (label, fields) in states.items():
            with self.subTest(stage):
                Post.objects.all().delete()
                post = self.entry(slug="a", **fields)
                badge = f'<span class="badge" data-stage="{stage}">{label}</span>'
                response = self.client.get(reverse("posts", args=["ada"]))
                self.assertContains(response, badge, html=True)
                self.assertNotContains(response, "Unpublished changes")
                self.assertContains(self.client.get(self.url("edit", post)), badge, html=True)

        Post.objects.update(title="Other", published_at=now)
        badge = '<span class="badge" data-stage="changed">Unpublished changes</span>'
        self.assertContains(self.client.get(reverse("posts", args=["ada"])), badge, html=True)

    def test_a_post_shows_when_it_appears_and_when_it_changed(self):
        self.sign_in(Role.EDITOR)
        now = timezone.now()
        post = self.entry(slug="a", status="published", published_at=now, content={})
        url, change = reverse("posts", args=["ada"]), now - timedelta(days=2)

        for days, words in ((3, "Appears on"), (-1, "Published on")):
            with self.subTest(days=days):
                date = now + timedelta(days=days)
                Post.objects.filter(pk=post.pk).update(published_at=date)
                update_draft(post, updated_at=change)
                response = self.client.get(url)
                shown = date_format(timezone.localtime(date), "SHORT_DATETIME_FORMAT")
                changed = date_format(timezone.localtime(change), "SHORT_DATETIME_FORMAT")
                self.assertContains(response, changed)
                self.assertContains(response, f"{words} {shown}", count=1)

        # The date of a draft is only a plan.
        Post.objects.filter(pk=post.pk).update(status="draft")
        self.assertNotContains(self.client.get(url), " on ")

    def test_the_image_beside_an_entry(self):
        self.sign_in(Role.EDITOR)
        Site.objects.filter(pk=self.site.pk).update(shows_covers=True)
        names = ("chosen", "cover", "first", "second")
        images = {
            name: baker.make(Image, site=self.site, file=f"{name}.jpg", width=4, height=3)
            for name in names
        }
        foreign = baker.make(Image, site=self.other_site, file="foreign.jpg", width=4, height=3)

        def showing(*found: Image) -> dict:
            items = [{"image": image.pk} for image in found]
            return {"root": {"type": "root", "children": [{"type": "gallery", "images": items}]}}

        text = showing(images["first"], images["second"])
        cover = {"image": images["cover"].pk}
        cases: dict[str, tuple[str | None, dict[str, Any]]] = {
            "the chosen one": (
                "chosen",
                {"draft__content": text, "draft__cover": cover, "card_image": images["chosen"]},
            ),
            "a drawn card": (
                "cover",
                {
                    "draft__content": text,
                    "draft__cover": cover,
                    "card_image": images["chosen"],
                    "card_is_drawn": True,
                },
            ),
            "the cover": ("cover", {"draft__content": text, "draft__cover": cover}),
            "the first in the text": ("first", {"draft__content": text}),
            "one of another site": (
                "second",
                {"draft__content": showing(foreign, images["second"])},
            ),
            "none": (None, {"draft__content": written("a")}),
        }
        for case, (name, fields) in cases.items():
            with self.subTest(case):
                Post.objects.all().delete()
                self.entry(**fields)
                response = self.client.get(reverse("posts", args=["ada"]))
                shown = re.findall(r'<img src="[^"]*?(\w+)\.jpg"', response.content.decode())
                self.assertEqual(shown, [name] if name else [])

    def test_the_kind_of_a_post(self):
        self.sign_in(Role.EDITOR)
        for kind in Post.Kind:
            self.entry(kind=kind, draft__title=f"My {kind}")
        response = self.client.get(reverse("posts", args=["ada"]))
        for kind in Post.Kind:
            with self.subTest(kind):
                # The icon alone would tell nothing to people who cannot see it.
                self.assertContains(response, f'<span class="sr-only">{kind.label}:</span>')

    def test_the_filter_for_each_state(self):
        self.sign_in(Role.EDITOR)
        now = timezone.now()
        public: dict[str, Any] = {"status": "published", "content": {}}
        self.entry(draft__title="My draft")
        self.entry(draft__title="My review", status="review")
        self.entry(draft__title="My published", slug="a", published_at=now, **public)
        self.entry(
            draft__title="My scheduled", slug="b", published_at=now + timedelta(days=1), **public
        )

        url, stages = reverse("posts", args=["ada"]), ["draft", "review", "scheduled", "published"]
        self.assertContains(self.client.get(url), 'truncate">My ', count=4)
        for stage in stages:
            with self.subTest(stage):
                response = self.client.get(url, {"status": stage})
                self.assertContains(response, f"My {stage}")
                self.assertContains(response, 'truncate">My ', count=1)
                self.assertContains(self.client.get(url), f'<option value="{stage}">')
        self.assertContains(self.client.get(url, {"status": "x"}), 'truncate">My ', count=4)

    def test_the_search_finds_every_word_somewhere_in_the_entry(self):
        self.sign_in(Role.EDITOR)
        caption = {"root": {"type": "root", "children": [{"type": "image", "caption": "Harbour"}]}}
        first = self.entry(draft__title="Entry one", draft__content=written("A Zugfahrt north"))
        self.entry(
            draft__title="Entry two", draft__excerpt="By Zug", draft__content=caption, kind="photo"
        )
        self.entry(
            draft__title="Entry three", reference="https://a.example/", reference_title="100% tea"
        )

        def found(query: str) -> set[str]:
            response = self.client.get(reverse("posts", args=["ada"]), {"q": query})
            return set(re.findall(r"Entry (\w+)", response.content.decode()))

        cases = {
            "zug": {"one", "two"},
            "  ZUG   north ": {"one"},
            "one zug": {"one"},
            "harbour": {"two"},
            "0% t": {"three"},
            "a.example": {"three"},
            "zug tea": set(),
            "%": {"three"},
            "": {"one", "two", "three"},
            "\0": {"one", "two", "three"},
        }
        for query, expected in cases.items():
            with self.subTest(query):
                self.assertEqual(found(query), expected)

        # A name copied from a Mac has its accents as characters of their own.
        self.entry(
            draft__title="Entry four Gru\u0308\u00dfe",
            draft__cover={"image": 1, "caption": "Lighthouse"},
        )
        self.assertEqual(found("Gr\u00fc\u00dfe"), {"four"})
        self.assertEqual(found("Gru\u0308\u00dfe"), {"four"})
        self.assertEqual(found("lighthouse"), {"four"})

        # The editor saves some fields only, and the search follows.
        self.save(first, title="Entry one", content=written("A ship"))
        self.assertEqual(found("ship"), {"one"})
        self.assertEqual(found("zug"), {"two"})

    def test_a_search_reads_all_texts_once(self):
        self.sign_in(Role.EDITOR)
        self.entry(draft__title="Hello", draft__content=written("Tea"))

        with CaptureQueriesContext(connection) as queries:
            self.client.get(reverse("posts", args=["ada"]), {"q": "tea"})
        using = [query["sql"] for query in queries if "search_text" in query["sql"]]
        # The second one reads the entries on the page alone, for their passages.
        self.assertEqual(len(using), 2, using)
        self.assertNotIn("search_text", using[0].partition(" FROM ")[0])
        self.assertIn('"id" IN (', using[1])

    def test_the_search_and_the_status_work_together(self):
        self.sign_in(Role.EDITOR)
        self.entry(draft__title="Tea one")
        self.entry(draft__title="Tea two", status="review")
        self.entry(draft__title="Milk", status="review")

        response = self.client.get(reverse("posts", args=["ada"]), {"q": "tea", "status": "review"})
        self.assertContains(response, "Tea two")
        self.assertNotContains(response, "Tea one")
        self.assertNotContains(response, "Milk")
        self.assertContains(response, "1 result")
        self.assertContains(
            response, '<option value="review" selected>In review</option>', html=True
        )
        self.assertContains(response, 'value="tea"')

    def test_the_filter_for_each_kind(self):
        self.sign_in(Role.EDITOR)
        for kind in Post.Kind:
            self.entry(draft__title=f"My {kind}", kind=kind)

        url = reverse("posts", args=["ada"])
        for kind in Post.Kind:
            with self.subTest(kind):
                response = self.client.get(url, {"kind": kind})
                self.assertContains(response, f"My {kind}")
                self.assertContains(response, 'truncate">My ', count=1)
                self.assertContains(response, f'<option value="{kind}" selected>')
        self.assertContains(self.client.get(url, {"kind": "x"}), 'truncate">My ', count=4)

        # Pages have no kind.
        self.entry(Page, draft__title="My page")
        response = self.client.get(reverse("pages", args=["ada"]), {"kind": "note"})
        self.assertContains(response, "My page")
        self.assertNotContains(response, 'name="kind"')

    def test_the_filter_for_a_year_and_a_month(self):
        self.sign_in(Role.EDITOR)
        Site.objects.filter(pk=self.site.pk).update(time_zone="Europe/Berlin")
        public: dict[str, Any] = {"status": "published", "content": {}}
        # In Berlin the new year has begun.
        dates = {
            "new year": datetime(2025, 12, 31, 23, 30, tzinfo=UTC),
            "december": datetime(2025, 12, 5, tzinfo=UTC),
            "may": datetime(2025, 5, 5, tzinfo=UTC),
        }
        for title, date in dates.items():
            self.entry(draft__title=f"My {title}", slug=slugify(title), published_at=date, **public)
        # A draft counts by its last change.
        draft = self.entry(draft__title="My draft")
        update_draft(draft, updated_at=datetime(2025, 5, 9, tzinfo=UTC))
        self.entry(site=self.other_site, draft__title="Elsewhere")

        url = reverse("posts", args=["ada"])
        for period, titles in {
            "2026": {"new year"},
            "2026-01": {"new year"},
            "2025": {"december", "may", "draft"},
            "2025-12": {"december"},
            "2025-05": {"may", "draft"},
            "2024": set(),
        }.items():
            with self.subTest(period):
                response = self.client.get(url, {"period": period})
                self.assertEqual(self.titles(response), titles)

        for period in ("x", "2025-13", "2025-00", "0", "0000", "9999", "9999-12", "2025-1-1", "²"):
            with self.subTest(period):
                self.assertEqual(self.client.get(url, {"period": period}).status_code, 200)
        self.assertEqual(len(self.titles(self.client.get(url, {"period": "x"}))), 4)

        # The calendar opens at the latest year, and only months with an entry can be chosen.
        response = self.client.get(url)
        self.assertEqual(
            self.calendar(response),
            {"2026": ["2026-01", "2026"], "2025": ["2025-05", "2025-12", "2025"]},
        )
        self.assertContains(response, 'aria-label="2025" hidden')
        self.assertContains(response, "<span data-chosen>Any time</span>", html=True)

        # An address may name a period whose last entry moved on. The calendar still shows it.
        for period, label in (("2024", "2024"), ("2025-11", "November 2025")):
            with self.subTest(period):
                response = self.client.get(url, {"period": period})
                self.assertContains(response, f"<span data-chosen>{label}</span>", html=True)
                self.assertRegex(
                    response.content.decode(), f'data-period="{period}"[^>]*aria-pressed="true"'
                )
                self.assertNotContains(response, f'aria-label="{period[:4]}" hidden')

    def calendar(self, response) -> dict[str, list[str]]:
        """The periods to choose, by year."""

        years = response.content.decode().split("data-year ")[1:]
        choices = r'data-period="([\d-]+)"(?![^>]*disabled)'
        return {year.split('aria-label="')[1][:4]: re.findall(choices, year) for year in years}

    def titles(self, response) -> set[str]:
        return set(re.findall(r">My ([^<]+)<", response.content.decode()))

    def test_the_address_of_a_search_names_only_what_is_set(self):
        self.sign_in(Role.EDITOR)
        url = reverse("posts", args=["ada"])
        for query, address in {
            "?q=tea&status=": f"{url}?q=tea",
            "?q=&status=": url,
            "?q=tea": None,
            "": None,
        }.items():
            with self.subTest(query):
                response = self.client.get(url + query)
                self.assertEqual(response.headers.get("HX-Replace-Url"), address)

        # A link with an empty field would replace the address too, and Back would skip a page.
        for number in range(writing.PER_PAGE + 1):
            self.entry(draft__title=f"Tea {number}")
        response = self.client.get(f"{url}?q=tea&status=")
        self.assertContains(response, 'href="?q=tea&amp;page=2"')

    def test_a_long_list_has_pages(self):
        self.sign_in(Role.EDITOR)
        for number in range(writing.PER_PAGE + 1):
            self.entry(draft__title=f"Post number {number:02}")

        url = reverse("posts", args=["ada"])
        self.assertContains(self.client.get(url), 'truncate">Post number', count=writing.PER_PAGE)
        self.assertContains(self.client.get(url), "?page=2")
        self.assertContains(self.client.get(url), "Page 1 of 2")
        self.assertContains(self.client.get(f"{url}?page=2"), 'truncate">Post number', count=1)
        # A page that vanished, or was never there.
        self.assertEqual(self.client.get(f"{url}?page=x").status_code, 200)

    def test_the_number_of_queries_does_not_grow(self):
        self.sign_in(Role.EDITOR)
        url = reverse("posts", args=["ada"])
        image = baker.make(Image, site=self.site, file="a.jpg", width=4, height=3)
        self.entry(author=baker.make(User), card_image=image)
        # The first request writes the site into the session.
        self.client.get(url)
        with CaptureQueriesContext(connection) as one:
            self.client.get(url)

        for _number in range(5):
            image = baker.make(Image, site=self.site, file="a.jpg", width=4, height=3)
            shown = {"type": "image", "image": image.pk}
            content = {"root": {"type": "root", "children": [shown]}}
            self.entry(author=baker.make(User), draft__content=content)
        with self.assertNumQueries(len(one)):
            self.client.get(url)


class EditorPageTest(WritingCase):
    def test_the_page_brings_what_the_editor_needs(self):
        user = self.sign_in(Role.AUTHOR)
        image, foreign = (
            baker.make(Image, site=site, file="images/x.jpg", width=4, height=3)
            for site in (self.site, self.other_site)
        )
        blocks = [{"type": "image", "image": number} for number in (image.pk, foreign.pk)]
        content = {"root": {"type": "root", "children": blocks}}
        post = self.entry(author=user, draft__content=content, draft__revision=7)

        data = self.data(self.client.get(self.url("edit", post)))
        self.assertEqual((data["content"], data["revision"]), (content, 7))
        self.assertEqual(
            data["images"],
            {
                str(image.pk): {
                    "src": "/media/images/x.jpg",
                    "width": 4,
                    "height": 3,
                    "alt": "",
                    # Somebody else uploaded it.
                    "isFixed": True,
                }
            },
        )
        self.assertEqual(data["urls"]["save"], self.url("save", post))

    def test_the_texts_of_the_editor_are_translated(self):
        post = self.entry(author=self.sign_in(Role.AUTHOR))
        # Whether the catalogue is compiled depends on the machine.
        with mock.patch.object(writing, "_", str.upper):
            data = self.data(self.client.get(self.url("edit", post)))
        self.assertEqual(data["texts"]["Quote"], "QUOTE")

    def test_the_back_button_loads_the_saved_text_anew(self):
        post = self.entry(author=self.sign_in(Role.AUTHOR))
        response = self.client.get(self.url("edit", post))
        self.assertIn("no-store", response["Cache-Control"])


class ImageRightsTest(WritingCase):
    """Whoever knows the address of an image can open it, so the studio names few."""

    def image(self, **fields) -> Image:
        return baker.make(Image, file="images/x.jpg", width=4, height=3, **fields)

    def test_who_may_look_up_an_image(self):
        for role in Role:
            user = self.sign_in(role)
            is_editor = role in {Role.EDITOR, Role.ADMIN}
            images = {
                "own": (self.image(site=self.site, uploaded_by=user), 200),
                "of others": (self.image(site=self.site), 200 if is_editor else 404),
                "elsewhere": (self.image(site=self.other_site, uploaded_by=user), 404),
            }
            for name, (image, status) in images.items():
                with self.subTest(role, image=name):
                    response = self.client.get(reverse("image", args=["ada", image.pk]))
                    self.assertEqual(response.status_code, status)

    def test_a_text_cannot_reveal_the_images_of_others(self):
        user = self.sign_in(Role.CONTRIBUTOR)
        own = self.image(site=self.site, uploaded_by=user)
        foreign, placed = self.image(site=self.site), self.image(site=self.site)

        def showing(*images: Image) -> dict:
            blocks = [{"type": "image", "image": image.pk} for image in images]
            return {"root": {"type": "root", "children": blocks}}

        # An editor put one of the images into the post, and the contributor writes on.
        post = self.entry(author=user, draft__content=showing(placed))
        self.assertEqual(self.save(post, content=showing(placed, own)).status_code, 200)
        response = self.save(post, content=showing(own, foreign), revision=2)
        self.assertEqual(response.status_code, 400)
        self.assertIn("somebody else", response.json()["message"])

        # An image that was deleted meanwhile returns with the browser's undo.
        gone = self.image(site=self.site)
        deleted = showing(gone)
        gone.delete()
        self.assertEqual(self.save(post, content=deleted, revision=2).status_code, 200)

        self.sign_in(Role.EDITOR)
        self.assertEqual(self.save(post, content=showing(foreign), revision=3).status_code, 200)

    def test_an_image_of_an_editor_can_be_cut_and_put_back(self):
        user = self.sign_in(Role.CONTRIBUTOR)
        placed, foreign = self.image(site=self.site), self.image(site=self.site)

        def showing(image: Image) -> dict:
            block = {"type": "image", "image": image.pk}
            return {"root": {"type": "root", "children": [block]}}

        post = self.entry(author=user, draft__content=showing(placed))
        other = self.entry(author=user, draft__content=showing(placed))
        data, others = (self.data(self.client.get(self.url("edit", e))) for e in (post, other))
        self.assertEqual(self.save(post, content={}).status_code, 200)

        def put_back(image: Image, shown: object) -> int:
            state = {"content": showing(image), "revision": 2, "shown": shown}
            return self.save(post, **state).status_code

        for shown in (None, "", 1, "forged", others["shown"]):
            with self.subTest(shown=shown):
                self.assertEqual(put_back(placed, shown), 400)
        self.assertEqual(put_back(foreign, data["shown"]), 400)
        self.assertEqual(put_back(placed, data["shown"]), 200)


class EditorTextsTest(SimpleTestCase):
    def test_python_names_every_text_of_the_editor(self):
        # gettext finds texts in Python only, and the page hands them to the editor.
        used = set()
        for source in Path(settings.BASE_DIR, "assets/js/editor").glob("*.mjs"):
            used.update(re.findall(r'gettext\(\s*"([^"]+)"', source.read_text()))
        self.assertGreater(len(used), 30)
        self.assertEqual(used, set(writing.EDITOR_TEXTS))

    def test_the_page_brings_every_icon_of_the_editor(self):
        used = set()
        for source in Path(settings.BASE_DIR, "assets/js/editor").glob("*.mjs"):
            # A call may choose between two names.
            for call in re.findall(r"""\bicon(?:\(|: )([^,)]*)""", source.read_text()):
                used |= set(re.findall(r'"([a-z0-9-]+)"', call))
        self.assertEqual(used, set(writing.EDITOR_ICONS))
