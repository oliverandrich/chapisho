# SPDX-License-Identifier: AGPL-3.0-or-later
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponse
from django.test import RequestFactory, SimpleTestCase, TestCase
from django.utils import timezone
from model_bakery import baker

from tests.entries import make_entry
from chapisho.models import Membership, Page, Post, Site, User
from chapisho.rights import Access, Right, site_view

Role = Membership.Role


class RoleTest(SimpleTestCase):
    def test_what_each_role_may_do(self):
        # The table of docs/scope.md, written out so a change of it shows up here.
        expected = {
            Role.CONTRIBUTOR: {"write"},
            Role.AUTHOR: {"write", "publish"},
            Role.EDITOR: {"write", "publish", "edit_others", "write_code"},
            Role.ADMIN: {
                *("write", "publish", "edit_others", "write_code", "change_site", "manage_team"),
            },
        }

        self.assertEqual(set(expected), set(Role))
        for role, rights in expected.items():
            with self.subTest(role=role):
                self.assertEqual(Access(site=Site(), user_id=1, role=role).rights, rights)

    def test_domains_and_deletion_are_left_to_superadmins(self):
        superadmin = Access(site=Site(), user_id=1, role=None, is_superadmin=True)

        self.assertEqual(superadmin.rights, set(Right))
        for role in Role:
            with self.subTest(role=role):
                access = Access(site=Site(), user_id=1, role=role)
                self.assertFalse(access.may(Right.CHANGE_DOMAINS) or access.may(Right.DELETE_SITE))


class SiteCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.first, cls.second = (Site.objects.create(name=n, slug=n) for n in ("one", "two"))
        cls.member = baker.make(User)
        baker.make(Membership, user=cls.member, site=cls.first, role=Role.AUTHOR)
        # Another member of the same site must not multiply the rows.
        baker.make(Membership, site=cls.first, role=Role.ADMIN)
        cls.superadmin = baker.make(User, is_superuser=True)


class VisibleSitesTest(SiteCase):
    def test_a_member_sees_only_their_sites(self):
        self.assertEqual(list(Site.objects.all().visible_to(self.member)), [self.first])

    def test_a_superadmin_sees_every_site(self):
        sites = Site.objects.all().visible_to(self.superadmin)
        self.assertEqual(list(sites), [self.first, self.second])

    def test_nobody_else_sees_any(self):
        inactive = baker.make(User, is_superuser=True, is_active=False)
        for user in (AnonymousUser(), baker.make(User), inactive):
            with self.subTest(user=str(user)):
                self.assertFalse(Site.objects.all().visible_to(user).exists())


class SiteViewTest(SiteCase):
    def call(self, user, slug, right=None):
        @site_view(right)
        def view(request, access):
            return HttpResponse(f"{access.site.slug} {access.role}")

        request = RequestFactory().get("/")
        request.user = user
        return view(request, site=slug)

    def test_the_view_receives_the_site_and_the_role(self):
        self.assertEqual(self.call(self.member, "one").content, b"one author")

    def test_a_visitor_is_sent_to_the_sign_in(self):
        response = self.call(AnonymousUser(), "one")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/studio/login/", response["Location"])

    def test_a_foreign_site_looks_like_a_missing_one(self):
        messages = set()
        for slug in ("two", "missing"):
            with self.subTest(slug=slug), self.assertRaises(Http404) as raised:
                self.call(self.member, slug)
            messages.add(str(raised.exception))

        self.assertEqual(len(messages), 1)

    def test_a_missing_right_is_refused(self):
        self.assertEqual(self.call(self.member, "one", Right.PUBLISH).status_code, 200)
        with self.assertRaises(PermissionDenied):
            self.call(self.member, "one", Right.MANAGE_TEAM)

    def test_a_superadmin_may_do_everything_without_a_membership(self):
        for right in Right:
            with self.subTest(right=right):
                self.assertEqual(self.call(self.superadmin, "two", right).status_code, 200)

    def test_a_superadmins_own_role_takes_no_rights_away(self):
        baker.make(Membership, user=self.superadmin, site=self.first, role=Role.CONTRIBUTOR)
        self.assertEqual(self.call(self.superadmin, "one", Right.DELETE_SITE).status_code, 200)


class ShownEntriesTest(SiteCase):
    """What the studio lists for each role, with and without the trash."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.entries = {}
        for site in (cls.first, cls.second):
            for author in (cls.member, cls.superadmin):
                for model in (Post, Page):
                    for trashed_at in (None, timezone.now()):
                        entry = make_entry(model, site=site, author=author, trashed_at=trashed_at)
                        cls.entries[entry] = (site, author, model, trashed_at is not None)

    def expected(self, model, *, is_trashed: bool, own_only: bool) -> set:
        return {
            entry
            for entry, (site, author, kind, trashed) in self.entries.items()
            if site == self.first and kind is model and trashed == is_trashed
            if not own_only or author == self.member
        }

    def access(self, role) -> Access:
        return Access(site=self.first, user_id=self.member.pk, role=role)

    def test_editors_see_every_entry_of_their_site_alone(self):
        for role in (Role.EDITOR, Role.ADMIN):
            access = self.access(role)
            with self.subTest(role=role):
                posts, pages = (
                    self.expected(model, is_trashed=False, own_only=False) for model in (Post, Page)
                )
                self.assertEqual(set(access.posts()), posts)
                self.assertEqual(set(access.pages()), pages)
                for model in (Post, Page):
                    trashed = self.expected(model, is_trashed=True, own_only=False)
                    self.assertEqual(set(access.trashed(model)), trashed)

    def test_authors_see_their_own_posts_and_no_pages(self):
        for role in (Role.CONTRIBUTOR, Role.AUTHOR):
            access = self.access(role)
            with self.subTest(role=role):
                own = self.expected(Post, is_trashed=False, own_only=True)
                self.assertEqual(set(access.posts()), own)
                own = self.expected(Post, is_trashed=True, own_only=True)
                self.assertEqual(set(access.trashed(Post)), own)
                self.assertFalse(access.pages().exists() or access.trashed(Page).exists())
