# SPDX-License-Identifier: AGPL-3.0-or-later
from datetime import timedelta
from unittest import mock

from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.test import TestCase
from django.utils import timezone
from model_bakery import baker

from tests.entries import make_entry
from chapisho.models import Membership, Page, Post, Site, Tag, User, make_code
from chapisho.rights import find_access

Role = Membership.Role
Status = Post.Status
TEXT = {"root": {"type": "root", "children": []}}


def published(**fields) -> dict:
    """The fields of a published entry."""

    return {
        "status": Status.PUBLISHED,
        "slug": "hello",
        "published_at": timezone.now(),
        "content": TEXT,
        **fields,
    }


class EntryTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.site, cls.other = (Site.objects.create(name=n, slug=n) for n in ("one", "two"))

    def test_a_new_post_is_an_empty_draft(self):
        post = make_entry(Post, site=self.site)

        self.assertEqual((post.status, post.kind), (Status.DRAFT, Post.Kind.ARTICLE))
        self.assertEqual((post.draft.content, post.draft.revision), ({}, 0))
        self.assertFalse(post.is_scheduled or post.has_changes)

    def test_the_address_of_a_page_is_unique_on_its_site(self):
        make_entry(Page, site=self.site, slug="hello")
        make_entry(Page, site=self.other, slug="hello")
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_entry(Page, site=self.site, slug="hello")

    def test_a_post_gets_a_code_that_stays(self):
        first, second = (make_entry(Post, site=self.site, slug="hello") for _ in range(2))
        self.assertRegex(first.code, r"^(?=.*[2-9])[a-hj-kmnp-z2-9i]{4}$")
        self.assertNotEqual(first.code, second.code)
        self.assertEqual(first.address, f"hello-{first.code}")

        code = first.code
        first.slug = ""
        first.save()
        first.refresh_from_db()
        self.assertEqual((first.code, first.address), (code, code))

    def test_a_code_is_taken_once_per_site(self):
        make_entry(Post, site=self.site, code="aaa2")
        make_entry(Page, site=self.site, slug="aaa3")
        codes = ["aaa2", "aaa3", "aaa4"]
        with mock.patch("chapisho.models.make_code", side_effect=codes):
            self.assertEqual(make_entry(Post, site=self.site).code, "aaa4")
        with mock.patch("chapisho.models.make_code", side_effect=codes):
            self.assertEqual(make_entry(Post, site=self.other).code, "aaa2")
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_entry(Post, site=self.site, code="aaa2")

    def test_a_code_holds_a_digit(self):
        # Four letters could be a word or the name of a page.
        with mock.patch("chapisho.models.secrets.choice", side_effect="teamab2c"):
            self.assertEqual(make_code(), "ab2c")

    def test_drafts_need_no_address(self):
        make_entry(Post, site=self.site)
        make_entry(Post, site=self.site)
        self.assertEqual(Post.objects.filter(slug="").count(), 2)

    def test_a_published_entry_has_an_address_a_date_and_content(self):
        missing: list[tuple[type[Post | Page], str, object]] = [
            (model, field, None) for model in (Post, Page) for field in ("published_at", "content")
        ]
        for model, field, value in [*missing, (Page, "slug", "")]:
            with self.subTest(field, model=model.__name__):
                with self.assertRaises(IntegrityError), transaction.atomic():
                    make_entry(model, site=self.site, **published(**{field: value}))

        # The code of a post is an address already.
        make_entry(Post, site=self.site, **published(slug=""))

    def test_only_a_published_entry_with_a_reached_date_is_public(self):
        now = timezone.now()
        public = make_entry(Post, site=self.site, **published())
        future = published(slug="later", published_at=now + timedelta(hours=1))
        scheduled = make_entry(Post, site=self.site, **future)
        make_entry(Post, site=self.site, slug="draft", published_at=now)
        make_entry(Post, site=self.site, status=Status.REVIEW)

        self.assertEqual(list(Post.objects.all().public()), [public])
        self.assertTrue(scheduled.is_scheduled)
        self.assertFalse(public.is_scheduled)

    def test_a_published_entry_with_a_newer_working_copy_has_changes(self):
        fields = published(draft__title="Old", title="Old", draft__content=TEXT)
        post = make_entry(Post, site=self.site, **fields)
        self.assertFalse(post.has_changes)

        for field, value in (("title", "New"), ("content", {"root": {"children": [1]}})):
            with self.subTest(field):
                changed = Post.objects.get()
                setattr(changed.draft, field, value)
                self.assertTrue(changed.has_changes)

    def test_deleting_an_account_keeps_its_posts(self):
        post = make_entry(Post, site=self.site, author=baker.make(User))
        assert post.author is not None
        post.author.delete()

        post.refresh_from_db()
        self.assertIsNone(post.author)

    def test_an_address_is_made_from_the_title(self):
        make_entry(Page, site=self.site, slug="hello")
        make_entry(Page, site=self.site, slug="hello-2")
        make_entry(Page, site=self.other, slug="new")

        for title, page_slug, post_slug in (
            ("Hello", "hello-3", "hello"),
            ("New", "new", "new"),
            ("Über die Straße", "uber-die-strasse", "uber-die-strasse"),
            ("Static", "static-2", "static"),
            ("", "page", ""),
            ("日本", "page", ""),
        ):
            with self.subTest(title):
                self.assertEqual(
                    make_entry(Page, site=self.site, draft__title=title).free_slug(), page_slug
                )
                self.assertEqual(
                    make_entry(Post, site=self.site, draft__title=title).free_slug(), post_slug
                )

    def test_a_german_site_spells_umlauts_out(self):
        old = make_entry(Post, site=self.site, draft__title="Old")
        old.set_tags(["Bücher"])
        self.site.language = "de"
        self.site.save()

        # The second one holds a u and a combining mark, as macOS writes file names.
        for title, slug in (
            ("Über Öl, Äpfel & Maß", "ueber-oel-aepfel-mass"),
            ("U\u0308bung für Zoë", "uebung-fuer-zoe"),
        ):
            with self.subTest(title):
                self.assertEqual(
                    make_entry(Page, site=self.site, draft__title=title).free_slug(), slug
                )
                self.assertEqual(
                    make_entry(Post, site=self.site, draft__title=title).free_slug(), slug
                )

        # A tag that exists keeps its address.
        old.set_tags(["Bücher", "Gemüse"])
        slugs = set(old.tags.values_list("slug", flat=True))
        self.assertEqual(slugs, {"bucher", "gemuese"})

    def test_an_entry_keeps_its_own_address(self):
        page = make_entry(Page, site=self.site, draft__title="Hello", slug="hello")
        self.assertEqual(page.free_slug(), "hello")

    def test_an_address_belongs_to_one_post_or_page(self):
        make_entry(Page, site=self.site, slug="about")
        make_entry(Page, site=self.site, slug="hello-aaa2")
        make_entry(Post, site=self.site, code="bbb2")
        make_entry(Post, site=self.site, slug="hello", code="ccc2")
        page = make_entry(Page, site=self.site)
        post = make_entry(Post, site=self.site, code="aaa2")

        for entry, slugs in (
            (page, ("about", "bbb2", "hello-ccc2", "static", "media")),
            (post, ("hello",)),
        ):
            for slug in slugs:
                with self.subTest(slug), self.assertRaises(ValidationError) as raised:
                    entry.take_address(slug)
                self.assertEqual(list(raised.exception.message_dict), ["slug"])

        for entry, slug in ((page, "about-us"), (post, "about")):
            entry.take_address(slug)
            entry.refresh_from_db()
            self.assertEqual(entry.slug, slug)
            # Taking its own address again is no conflict.
            entry.take_address(slug)

    def test_an_entry_without_a_chosen_address_takes_a_free_one(self):
        make_entry(Page, site=self.site, slug="about")
        page = make_entry(Page, site=self.site, draft__title="About")
        page.take_address("")
        page.refresh_from_db()
        self.assertEqual(page.slug, "about-2")

    def test_an_address_holds_only_letters_digits_and_hyphens(self):
        post = make_entry(Post, site=self.site)
        for slug in ("a/b", "a b", "ü", "x" * 101):
            with self.subTest(slug), self.assertRaises(ValidationError):
                post.take_address(slug)


class PostTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.site = Site.objects.create(name="one", slug="one")

    def test_a_list_for_readers_can_use_an_index(self):
        found = self.site.posts.public().order_by("-published_at", "-pk")[:10]
        with connection.cursor() as cursor:
            cursor.execute("SET LOCAL enable_seqscan = off")
            cursor.execute("SET LOCAL enable_sort = off")
        self.assertIn("post_in_lists", found.explain())

    def test_only_an_unlisted_post_has_a_password(self):
        with self.assertRaises(IntegrityError) as caught, transaction.atomic():
            make_entry(Post, site=self.site, password="hash")  # noqa: S106
        self.assertIn("post_password_is_unlisted", str(caught.exception))

        post = make_entry(Post, site=self.site)
        post.set_unlisted(is_unlisted=True)
        post.password = "hash"  # noqa: S105
        post.save()

    def test_an_unlisted_post_has_a_secret(self):
        with self.assertRaises(IntegrityError) as caught, transaction.atomic():
            make_entry(Post, site=self.site, is_unlisted=True)
        self.assertIn("post_unlisted_has_secret", str(caught.exception))


class TagTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.site, cls.other = (Site.objects.create(name=n, slug=n) for n in ("one", "two"))

    def test_tags_are_created_once_per_site_whatever_their_case(self):
        foreign = Tag.objects.create(site=self.other, name="Travel", slug="travel")
        post = make_entry(Post, site=self.site)
        post.set_tags(["Travel", " travel ", "", "North Sea"])
        second = make_entry(Post, site=self.site)
        second.set_tags(["TRAVEL"])

        self.assertEqual([tag.name for tag in post.tags.all()], ["North Sea", "Travel"])
        self.assertEqual(second.tags.get(), post.tags.get(name="Travel"))
        self.assertFalse(Post.objects.filter(tags=foreign).exists())

    def test_tags_with_the_same_address_stay_apart(self):
        post = make_entry(Post, site=self.site)
        post.set_tags(["C", "C++", "日本"])
        self.assertEqual({tag.slug for tag in post.tags.all()}, {"c", "c-2", "tag"})

    def test_setting_tags_replaces_the_old_ones(self):
        post = make_entry(Post, site=self.site)
        post.set_tags(["Old"])
        post.set_tags(["New"])
        self.assertEqual([tag.name for tag in post.tags.all()], ["New"])

    def test_a_name_that_is_too_long_is_refused(self):
        post = make_entry(Post, site=self.site)
        post.set_tags(["Old"])
        with self.assertRaises(ValidationError):
            post.set_tags(["New", "x" * 61])
        self.assertEqual([tag.name for tag in post.tags.all()], ["Old"])
        self.assertFalse(Tag.objects.filter(name="New").exists())

    def test_the_database_decides_which_names_are_the_same(self):
        # Python and PostgreSQL turn the final sigma into different lower-case letters.
        post = make_entry(Post, site=self.site)
        post.set_tags(["ασ"])
        post.set_tags(["ΑΣ"])
        self.assertEqual(post.tags.get().name, "ασ")


class EntryRightsTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.site, cls.other = (Site.objects.create(name=n, slug=n) for n in ("one", "two"))
        cls.users = {role: baker.make(User) for role in Role}
        for role, user in cls.users.items():
            baker.make(Membership, user=user, site=cls.site, role=role)
        cls.stranger = baker.make(User)

    def access(self, role):
        access = find_access(self.users[role], "one")
        assert access is not None
        return access

    def post(self, author, status):
        fields = published() if status == Status.PUBLISHED else {"status": status}
        return make_entry(Post, site=self.site, author=author, **fields)

    def test_who_edits_and_publishes_their_own_post(self):
        # Role: the statuses in which they may edit, and whether they may publish.
        before, always = {Status.DRAFT, Status.REVIEW}, set(Status)
        expected = {
            Role.CONTRIBUTOR: (before, False),
            Role.AUTHOR: (always, True),
            Role.EDITOR: (always, True),
            Role.ADMIN: (always, True),
        }

        for role, (editable, publishes) in expected.items():
            access = self.access(role)
            for status in Status:
                with self.subTest(role=role, status=status):
                    post = self.post(self.users[role], status)
                    self.assertEqual(access.may_edit(post), status in editable)
                    self.assertEqual(access.may_publish(post), publishes)

    def test_only_editors_and_admins_touch_the_posts_of_others(self):
        for role in Role:
            for author in (self.stranger, None):
                for status in Status:
                    with self.subTest(role=role, author=author, status=status):
                        access, post = self.access(role), self.post(author, status)
                        allowed = role in {Role.EDITOR, Role.ADMIN}
                        self.assertEqual(access.may_edit(post), allowed)
                        self.assertEqual(access.may_publish(post), allowed)

    def test_only_editors_and_admins_touch_pages(self):
        for role in Role:
            with self.subTest(role=role):
                access = self.access(role)
                page = make_entry(Page, site=self.site, author=self.users[role])
                allowed = role in {Role.EDITOR, Role.ADMIN}
                self.assertEqual(access.may_edit(page), allowed)
                self.assertEqual(access.may_publish(page), allowed)

    def test_no_role_reaches_into_another_site(self):
        for role in Role:
            with self.subTest(role=role):
                post = make_entry(Post, site=self.other, author=self.users[role])
                self.assertFalse(self.access(role).may_edit(post))
                self.assertFalse(self.access(role).may_publish(post))

    def test_the_studio_lists_the_posts_an_account_may_work_on(self):
        own = {role: make_entry(Post, site=self.site, author=u) for role, u in self.users.items()}
        make_entry(Post, site=self.other, author=self.users[Role.EDITOR])

        for role in Role:
            with self.subTest(role=role):
                everything = role in {Role.EDITOR, Role.ADMIN}
                expected = set(own.values()) if everything else {own[role]}
                self.assertEqual(set(self.access(role).posts()), expected)
