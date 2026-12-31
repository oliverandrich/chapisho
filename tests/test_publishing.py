# SPDX-License-Identifier: AGPL-3.0-or-later
from datetime import UTC, datetime, timedelta
from itertools import product
from typing import cast

from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone
from django.utils.html import escape
from model_bakery import baker

from tests.entries import update_draft
from chapisho.models import Domain, Entry, Image, Page, Post, Tag, User
from tests.test_writing import Role, WritingCase, written

Status = Entry.Status


class PublishingCase(WritingCase):
    def draft(self, author: User | None = None, **fields) -> Post | Page:
        return self.entry(author=author, draft__content=written("Text"), **fields)

    def act(self, entry: Post | Page, action: str, **fields):
        if action == "save":
            return self.save_details(entry, **fields)

        # What the page of the editor shows now.
        shown = type(entry).objects.get(pk=entry.pk)
        data = {
            "action": action,
            "revision": shown.draft.revision,
        }
        data |= fields
        return self.client.post(self.url("change", entry), data)

    def published(self, author: User | None = None, **fields) -> Post | Page:
        entry = self.draft(author, slug="hello", **fields)
        entry.publish(timezone.now())
        return entry


class PublishTest(PublishingCase):
    def test_publishing_shows_the_working_copy_to_readers(self):
        post = self.draft(self.sign_in(Role.AUTHOR))
        response = self.act(post, "publish", tags="Sea, sea ,Travel")
        self.assertRedirects(response, self.url("edit", post))

        post = Post.objects.all().public().get()
        self.assertEqual((post.title, post.content), ("Hello", written("Text")))
        self.assertEqual(post.slug, "hello")
        self.assertEqual({tag.name for tag in post.tags.all()}, {"Sea", "Travel"})

    def test_an_update_keeps_the_date_and_shows_the_changes(self):
        date = timezone.now() - timedelta(days=9)
        post = self.draft(self.sign_in(Role.AUTHOR), slug="hello")
        post.publish(date)
        self.save(post, title="Changed", content=written("More"))
        post.refresh_from_db()
        self.assertTrue(post.has_changes)

        self.act(post, "publish", slug="hello")
        post.refresh_from_db()
        self.assertFalse(post.has_changes)
        self.assertEqual((post.title, post.published_at), ("Changed", date))

    def test_the_date_of_the_form_keeps_its_seconds(self):
        date = datetime(2026, 1, 2, 3, 4, 5, 678, tzinfo=UTC)
        post = self.draft(self.sign_in(Role.AUTHOR), slug="hello")
        post.publish(date)

        # The field shows minutes only.
        self.act(post, "publish", slug="hello", published_at="2026-01-02T03:04")
        post.refresh_from_db()
        self.assertEqual(post.published_at, date)

    def test_a_refused_update_shows_the_stored_state(self):
        post = self.published(self.sign_in(Role.AUTHOR))
        self.save(post, title="", content={})
        post.refresh_from_db()

        response = self.act(post, "publish", slug="hello", published_at="2090-01-02T09:30")
        self.assertContains(response, "nothing to publish")
        self.assertContains(response, "Unpublish")
        self.assertNotContains(response, "Cancel the publication")

    def test_a_later_date_plans_the_publication(self):
        self.site.time_zone = "Asia/Tokyo"
        self.site.save()
        post = self.draft(self.sign_in(Role.AUTHOR))
        self.act(post, "publish", published_at="2090-01-02T09:30")

        post.refresh_from_db()
        # The form means the time of the site, nine hours before UTC.
        self.assertEqual(post.published_at, datetime(2090, 1, 2, 0, 30, tzinfo=UTC))
        self.assertTrue(post.is_scheduled)
        self.assertFalse(Post.objects.all().public().exists())
        self.assertContains(self.client.get(self.url("edit", post)), "2090-01-02T09:30")

        # An empty date publishes a planned post now.
        self.act(post, "publish", published_at="", slug=post.slug)
        self.assertTrue(Post.objects.all().public().exists())

    def test_nothing_to_publish(self):
        user = self.sign_in(Role.AUTHOR)
        empty_heading = {"type": "heading", "tag": "h2", "children": []}
        divider = {"type": "horizontalrule"}
        contents = [
            {},
            written(" \u00a0"),
            {"root": {"type": "root", "children": [empty_heading, divider]}},
        ]
        for content, title in product(contents, ("", "A title says too little")):
            with self.subTest(content, title=title):
                post = self.entry(author=user, draft__title=title, draft__content=content)
                response = self.act(post, "publish")
                self.assertContains(response, "nothing to publish")
                post.refresh_from_db()
                self.assertEqual(post.status, Status.DRAFT)

    def test_a_video_or_an_image_is_enough(self):
        user = self.sign_in(Role.AUTHOR)
        image = baker.make(Image, site=self.site, uploaded_by=user, file="images/x.jpg", alt="Sea")
        video = {"type": "embed", "url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"}
        for block in (video, {"type": "image", "image": image.pk}):
            with self.subTest(block["type"]):
                content = {"root": {"type": "root", "children": [block]}}
                post = self.entry(author=user, draft__title="", draft__content=content)
                self.assertEqual(self.act(post, "publish").status_code, 302)

    def test_outdated_details_change_nothing(self):
        post = cast(Post, self.draft(self.sign_in(Role.CONTRIBUTOR)))
        opened = post.draft.revision
        self.act(post, "save", slug="summer", tags="Sea")

        response = self.act(post, "submit", revision=opened)
        self.assertRedirects(response, self.url("edit", post), fetch_redirect_response=False)
        post.refresh_from_db()
        self.assertEqual((post.status, post.draft.slug), (Status.DRAFT, "summer"))
        self.assertEqual(post.draft.new_tags, ["Sea"])

    def test_the_address_of_the_form_leads_to_the_editor(self):
        # A login returns with GET.
        post = self.draft(self.sign_in(Role.AUTHOR))
        self.assertRedirects(self.client.get(self.url("change", post)), self.url("edit", post))

    def test_a_date_in_the_repeated_hour_can_be_sent_back(self):
        self.site.time_zone = "Europe/Berlin"
        self.site.save()
        date = datetime(2026, 10, 25, 1, 30, tzinfo=UTC)
        post = self.draft(self.sign_in(Role.AUTHOR), slug="hello")
        post.publish(date)

        response = self.act(post, "publish", slug="hello", published_at="2026-10-25T02:30")
        self.assertEqual(response.status_code, 302)
        post.refresh_from_db()
        self.assertEqual(post.published_at, date)

    def test_a_date_beyond_the_calendar_is_refused(self):
        self.site.time_zone = "America/New_York"
        self.site.save()
        post = self.draft(self.sign_in(Role.AUTHOR))
        for date in ("9999-12-31T23:59", "0001-01-01T00:00"):
            with self.subTest(date):
                response = self.act(post, "save", published_at=date)
                self.assertContains(response, "between 1900 and 2999")

    def test_a_tag_has_no_comma(self):
        # The field of the studio separates tags with commas.
        with self.assertRaises(ValidationError):
            Tag(site=self.site, name="Rock, Pop", slug="rock").full_clean()

    def test_a_refused_address_changes_nothing(self):
        author = self.sign_in(Role.EDITOR)
        self.entry(Page, slug="taken-aaa2")
        post = self.draft(author, code="aaa2")
        for slug, reason in (("taken", "Another post or page"), ("no blanks", "valid")):
            with self.subTest(slug):
                response = self.act(post, "publish", slug=slug, tags="New")
                self.assertContains(response, reason)
                # What somebody typed stays in the form.
                self.assertContains(response, f'value="{slug}"')
                # That of the stored details, so the next attempt is no conflict.
                revision = f'name="revision" value="{post.draft.revision}"'
                self.assertContains(response, revision)

        post.refresh_from_db()
        self.assertEqual((post.status, post.slug), (Status.DRAFT, ""))
        self.assertFalse(Tag.objects.exists())

    def test_a_text_changed_elsewhere_is_not_published(self):
        post = self.draft(self.sign_in(Role.AUTHOR))
        for revision in (0, 2, "", "x"):
            with self.subTest(revision):
                response = self.act(post, "publish", revision=revision)
                # Reloading the answer to a form would send the outdated revision again.
                self.assertRedirects(
                    response, self.url("edit", post), fetch_redirect_response=False
                )
                self.assertContains(self.client.get(response.url), "newer version")
        post.refresh_from_db()
        self.assertEqual(post.status, Status.DRAFT)

    def test_details_are_saved_without_publishing(self):
        post = cast(Post, self.draft(self.sign_in(Role.CONTRIBUTOR)))
        self.act(post, "save", slug="mine", tags="Sea")
        post.refresh_from_db()
        self.assertEqual((post.status, post.draft.slug), (Status.DRAFT, "mine"))
        self.assertEqual(post.draft.new_tags, ["Sea"])
        # Neither the address nor the tag exists before the publication.
        self.assertEqual(post.slug, "")
        self.assertFalse(Tag.objects.exists())

        # A draft without an address gets one with its publication.
        self.act(post, "save", slug="", tags="")
        post.refresh_from_db()
        self.assertEqual((post.draft.slug, post.draft.new_tags), ("", []))

    def test_a_tag_has_a_limit(self):
        post = self.draft(self.sign_in(Role.AUTHOR))
        self.assertContains(self.act(post, "save", tags="x" * 61), "60")

    def test_pages_have_no_tags(self):
        self.sign_in(Role.EDITOR)
        page = self.entry(Page, draft__content=written("Text"))
        self.assertNotContains(self.client.get(self.url("edit", page)), 'name="tags"')
        self.act(page, "publish")
        self.assertTrue(Page.objects.all().public().exists())

    def test_the_editor_shows_the_address_on_the_blog(self):
        author = self.sign_in(Role.AUTHOR)
        draft = self.client.get(self.url("edit", self.draft(author, code="aaa2")))
        self.assertContains(draft, ">-</span><span data-ending>aaa2")
        self.assertNotContains(draft, "Open on the blog")

        post = self.published(author)
        # A site without a domain has no blog.
        self.assertNotContains(self.client.get(self.url("edit", post)), "Open on the blog")
        Domain.objects.create(site=self.site, host="ada.example", is_primary=True)
        page = self.client.get(self.url("edit", post))
        self.assertContains(page, f'ada.example/hello-{post.address[-4:]}/"')

        post.publish(timezone.now() + timedelta(days=1))
        self.assertNotContains(self.client.get(self.url("edit", post)), "Open on the blog")

    def test_a_note_is_published_without_a_title(self):
        note = self.draft(self.sign_in(Role.AUTHOR), draft__title="", kind="note")
        self.act(note, "publish")
        note = Post.objects.all().public().get()
        self.assertEqual((note.slug, note.address), ("", note.code))


class FiltersTest(PublishingCase):
    """The address of the editor carries the filters of the list that led there."""

    QUERY = "q=a%26b+%C3%A4&status=draft&page=2"

    def setUp(self):
        super().setUp()
        self.sign_in(Role.EDITOR)
        self.post = self.draft(draft__title="a&b ä")
        self.list_url = f"{reverse('posts', args=['ada'])}?{self.QUERY}"

    def url(self, name: str, entry: Entry) -> str:
        return f"{super().url(name, entry)}?{self.QUERY}"

    def test_the_way_there_and_back(self):
        edit_url, change_url = self.url("edit", self.post), self.url("change", self.post)
        self.assertContains(self.client.get(self.list_url), f'href="{escape(edit_url)}"')

        response = self.client.get(edit_url)
        self.assertContains(response, f'href="{escape(self.list_url)}"')
        self.assertContains(response, f'action="{escape(change_url)}"')

    def test_without_filters_the_addresses_stay_plain(self):
        list_url, edit_url = reverse("posts", args=["ada"]), super().url("edit", self.post)

        self.assertContains(self.client.get(list_url), f'href="{edit_url}"')
        self.assertContains(self.client.get(edit_url), f'href="{list_url}"')

    def test_a_change_keeps_them(self):
        edit_url = self.url("edit", self.post)

        self.assertRedirects(self.act(self.post, "draft"), edit_url)
        self.assertRedirects(self.act(self.post, "draft", revision=0), edit_url)
        self.assertRedirects(self.client.get(self.url("change", self.post)), edit_url)
        refused = self.act(self.post, "draft", slug="?")
        self.assertContains(refused, f'href="{escape(self.list_url)}"')
        self.assertRedirects(self.act(self.post, "trash"), self.list_url)


class ReferenceTest(PublishingCase):
    """A post may answer, like or share a page of another site."""

    URL = "https://eve.example/walk/"

    def setUp(self):
        self.post = cast(Post, self.draft(self.sign_in(Role.AUTHOR)))

    def test_the_details_keep_the_address_and_the_kind(self):
        self.act(self.post, "save", reference=f" {self.URL} ", reference_kind="repost")
        self.post.refresh_from_db()
        draft = self.post.draft
        self.assertEqual((draft.reference, draft.reference_kind), (self.URL, "repost"))
        response = self.client.get(self.url("edit", self.post))
        self.assertContains(response, f'value="{self.URL}"')
        self.assertContains(response, '<option value="repost" selected>Share</option>', html=True)

        # A page without a scheme is one with TLS, and an answer unless something else is chosen.
        self.act(self.post, "save", reference="eve.example/a")
        self.post.refresh_from_db()
        self.assertEqual(
            (self.post.draft.reference, self.post.draft.reference_kind),
            ("https://eve.example/a", Post.Reference.REPLY),
        )
        self.act(self.post, "save")
        self.post.refresh_from_db()
        self.assertEqual(self.post.draft.reference, "")

    def test_what_is_no_address_of_a_page(self):
        for value in ("no address", "javascript:alert(1)", "ftp://eve.example/", "x" * 1001):
            with self.subTest(value[:30]):
                answer = self.act(self.post, "save", reference=value).json()
                self.assertEqual(set(answer["details"]["errors"]), {"reference"})
                refused = self.act(self.post, "publish", reference=value)
                self.assertContains(refused, 'id="id_reference_error"')

    def test_a_reference_replaces_no_text(self):
        for kind in Post.Reference:
            with self.subTest(kind):
                post = self.entry(author=self.people[Role.AUTHOR], draft__title="")
                response = self.act(post, "publish", reference=self.URL, reference_kind=kind)
                post.refresh_from_db()
                self.assertEqual(post.status, Status.DRAFT)
                self.assertContains(response, "nothing to publish")

    def test_the_lists_name_what_a_wordless_post_refers_to(self):
        self.entry(
            author=self.people[Role.AUTHOR],
            draft__title="",
            reference=self.URL,
            reference_kind="like",
        )
        self.assertContains(self.client.get(reverse("posts", args=["ada"])), "Like: eve.example")

    def test_a_change_elsewhere_makes_the_details_outdated(self):
        before = self.post.draft.revision
        self.act(self.post, "save", reference=self.URL)
        self.act(self.post, "save", reference="", revision=before)
        self.post.refresh_from_db()
        self.assertEqual(self.post.draft.reference, self.URL)

    def test_pages_refer_to_nothing(self):
        self.sign_in(Role.EDITOR)
        page = self.draft(model=Page)
        self.assertNotContains(self.client.get(self.url("edit", page)), "id_reference")


class ChangeDateTest(PublishingCase):
    def test_a_moved_date_is_a_change_that_readers_see(self):
        self.sign_in(Role.EDITOR)
        now = timezone.now()
        post = self.draft(slug="hello")
        post.publish(now + timedelta(days=7))

        # Further into the future, and then into the past.
        for days in (14, -1):
            date = (now + timedelta(days=days)).replace(second=0, microsecond=0)
            with self.subTest(days=days):
                former = post.published_at
                details = {"slug": "hello", "published_at": f"{date:%Y-%m-%dT%H:%M}"}
                self.act(post, "save", **details)
                post.refresh_from_db()
                self.assertEqual((post.draft.published_at, post.published_at), (date, former))

                self.act(post, "publish", **details)
                post.refresh_from_db()
                self.assertEqual(post.published_at, date)
                expected = max(date, now)
                updated = cast(datetime, post.updated_at)
                self.assertLess(abs(updated - expected), timedelta(minutes=1))

        before = post.updated_at
        self.act(post, "save", slug="hello", published_at=f"{date:%Y-%m-%dT%H:%M}")
        post.refresh_from_db()
        self.assertEqual(post.updated_at, before)


class ReviewTest(PublishingCase):
    def test_the_way_of_a_contributors_post(self):
        contributor = self.sign_in(Role.CONTRIBUTOR)
        post = self.draft(contributor)

        def state() -> str:
            post.refresh_from_db()
            return post.status

        self.act(post, "submit")
        self.assertEqual(state(), Status.REVIEW)
        # The contributor writes on, and may take the post back.
        self.assertEqual(self.save(post).status_code, 200)
        post.refresh_from_db()
        self.act(post, "draft")
        self.assertEqual(state(), Status.DRAFT)
        self.act(post, "submit")

        self.sign_in(Role.EDITOR)
        self.assertContains(
            self.client.get(f"{reverse('posts', args=['ada'])}?status=review"), "New"
        )
        self.act(post, "draft")
        self.assertEqual(state(), Status.DRAFT)

        self.sign_in(Role.CONTRIBUTOR)
        self.act(post, "submit")
        self.sign_in(Role.EDITOR)
        post.refresh_from_db()
        self.act(post, "publish")
        self.assertEqual(state(), Status.PUBLISHED)
        self.assertEqual(post.author, contributor)

    def test_an_empty_post_is_not_submitted(self):
        post = self.entry(
            author=self.sign_in(Role.CONTRIBUTOR),
            draft__title="",
            draft__content={},
            draft__revision=0,
        )
        self.assertContains(self.act(post, "submit"), "nothing to publish")
        post.refresh_from_db()
        self.assertEqual(post.status, Status.DRAFT)

    def test_an_entry_with_saved_details_is_in_the_list(self):
        post = self.entry(
            author=self.sign_in(Role.AUTHOR), draft__title="", draft__content={}, draft__revision=0
        )
        self.act(post, "save", slug="mine")
        self.assertTrue(Post.objects.all().written().filter(pk=post.pk).exists())

    def test_who_may_do_what(self):
        everything = {"submit", "draft", "publish", "trash"}
        writing = {"submit", "trash"}
        cases = {
            (Role.CONTRIBUTOR, "own", Status.DRAFT): writing,
            (Role.CONTRIBUTOR, "own", Status.PUBLISHED): set(),
            (Role.CONTRIBUTOR, "other", Status.DRAFT): set(),
            (Role.AUTHOR, "own", Status.DRAFT): everything,
            (Role.AUTHOR, "own", Status.PUBLISHED): everything - {"submit"},
            (Role.AUTHOR, "other", Status.PUBLISHED): set(),
            (Role.EDITOR, "other", Status.PUBLISHED): everything - {"submit"},
            (Role.ADMIN, "other", Status.DRAFT): everything,
        }
        for (role, owner, status), allowed in cases.items():
            user = self.sign_in(role)
            author = user if owner == "own" else None
            for action in everything:
                with self.subTest(role, owner=owner, status=status, action=action):
                    Post.objects.all().delete()
                    post = self.published(author) if status == "published" else self.draft(author)
                    response = self.act(post, action, slug=post.slug)
                    self.assertEqual(response.status_code == 302, action in allowed)

    def test_the_editor_offers_only_what_is_possible(self):
        def actions(entry) -> set[str]:
            page = self.client.get(self.url("edit", entry)).content.decode()
            names = ("submit", "draft", "publish", "trash")
            return {name for name in names if f'name="action" value="{name}"' in page}

        contributor = self.sign_in(Role.CONTRIBUTOR)
        self.assertEqual(actions(self.draft(contributor)), {"submit", "trash"})
        in_review = self.draft(contributor, status="review")
        self.assertEqual(actions(in_review), {"draft", "trash"})

        author = self.sign_in(Role.AUTHOR)
        self.assertEqual(actions(self.draft(author)), {"publish", "trash"})
        self.assertEqual(actions(self.published(author)), {"draft", "publish", "trash"})
        self.sign_in(Role.EDITOR)
        self.assertEqual(actions(in_review), {"draft", "publish", "trash"})

    def test_an_unknown_action_is_refused(self):
        post = self.draft(self.sign_in(Role.AUTHOR))
        self.assertEqual(self.act(post, "explode").status_code, 400)


class WithdrawTest(PublishingCase):
    def test_a_post_taken_back_is_gone_for_readers_and_keeps_its_address(self):
        post = self.published(self.sign_in(Role.AUTHOR))
        self.act(post, "draft")
        post.refresh_from_db()
        self.assertEqual((post.status, post.slug), (Status.DRAFT, "hello"))
        self.assertFalse(Post.objects.all().public().exists())

    def test_deleting(self):
        post = self.published(self.sign_in(Role.AUTHOR))
        response = self.act(post, "trash")
        self.assertRedirects(response, reverse("posts", args=["ada"]))
        self.assertFalse(Post.objects.exists())

    def test_the_list_filters_by_status(self):
        self.sign_in(Role.EDITOR)
        self.draft(draft__title="Raw")
        self.draft(draft__title="Waiting", status="review")
        self.published(draft__title="Live")
        url = reverse("posts", args=["ada"])
        for status, title in (("draft", "Raw"), ("review", "Waiting"), ("published", "Live")):
            with self.subTest(status):
                response = self.client.get(f"{url}?status={status}")
                shown = {name for name in ("Raw", "Waiting", "Live") if name in response.text}
                self.assertEqual(shown, {title})
        self.assertContains(self.client.get(f"{url}?status=x"), "Live")

    def test_times_are_those_of_the_site(self):
        self.site.time_zone = "Asia/Tokyo"
        self.site.save()
        self.sign_in(Role.EDITOR)
        post = self.draft()
        moment = datetime(2026, 1, 1, 20, tzinfo=UTC)
        update_draft(post, updated_at=moment)
        response = self.client.get(reverse("posts", args=["ada"]))
        self.assertContains(response, "01/02/2026 5 a.m.")
