# SPDX-License-Identifier: AGPL-3.0-or-later
from unittest import mock

from django.conf import settings
from django.core import mail
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from ithibati.models import Invitation
from ithibati.signals import invitation_accepted
from model_bakery import baker

from chapisho.invitations import invite
from chapisho.models import Membership, Site, SiteInvitation, User
from chapisho.rights import RIGHTS

Role = Membership.Role


def addressed():
    """Accounts named by their email address, as ACCOUNT_IDENTITY=email makes them."""

    return mock.patch.object(User, "USERNAME_FIELD", "email")


def named():
    return mock.patch.object(User, "USERNAME_FIELD", "username")


class TeamCase(TestCase):
    url = "/studio/sites/ada/team/"

    @classmethod
    def setUpTestData(cls):
        cls.ada, cls.bob = (
            Site.objects.create(name=name, slug=name.lower()) for name in ("Ada", "Bob")
        )
        cls.admin, cls.author, cls.stranger = (
            baker.make(User, username=name, email=f"{name}@example.org")
            for name in ("grace", "linus", "mallory")
        )
        cls.own = Membership.objects.create(user=cls.admin, site=cls.ada, role=Role.ADMIN)
        cls.writing = Membership.objects.create(user=cls.author, site=cls.ada, role=Role.AUTHOR)
        cls.foreign = Membership.objects.create(user=cls.stranger, site=cls.bob, role=Role.ADMIN)

    def setUp(self):
        self.enterContext(named())
        self.client.force_login(self.admin)

    def invite(self, site=None, invited_by=None, role=Role.EDITOR, note="Joan", identifier=""):
        return invite(
            site=site or self.ada,
            role=role,
            invited_by=invited_by or self.admin,
            note=note,
            identifier=identifier,
        )


class TeamPageTest(TeamCase):
    def test_it_shows_the_people_and_invitations_of_this_site_only(self):
        self.invite(note="Joan")
        self.invite(site=self.bob, invited_by=self.stranger, note="Ken Thompson")

        response = self.client.get(self.url)

        for text in ("grace", "linus", "Joan"):
            self.assertContains(response, text)
        for text in ("mallory", "Ken Thompson"):
            self.assertNotContains(response, text)

    def test_the_navigation_leads_there_for_admins_only(self):
        self.assertContains(self.client.get("/studio/sites/ada/"), 'href="/studio/sites/ada/team/"')
        self.client.force_login(self.author)
        self.assertNotContains(self.client.get("/studio/sites/ada/"), "/team/")

    def test_every_team_url_is_closed_to_others(self):
        invitation, _ = self.invite()
        urls = (
            reverse("team", args=["ada"]),
            reverse("withdraw_invitation", args=["ada", invitation.pk]),
            reverse("change_role", args=["ada", self.own.pk]),
            reverse("remove_member", args=["ada", self.own.pk]),
        )

        for user, status in ((self.author, 403), (self.stranger, 404)):
            self.client.force_login(user)
            for url in urls:
                with self.subTest(user=str(user), url=url):
                    self.assertEqual(self.client.post(url).status_code, status)


class RoleTest(TeamCase):
    def test_an_admin_changes_a_role(self):
        url = reverse("change_role", args=["ada", self.writing.pk])
        self.assertRedirects(self.client.post(url, {"role": "editor"}), "/studio/sites/ada/team/")
        self.writing.refresh_from_db()
        self.assertEqual(self.writing.role, Role.EDITOR)

    def test_an_unknown_role_changes_nothing(self):
        url = reverse("change_role", args=["ada", self.writing.pk])
        self.assertEqual(self.client.post(url, {"role": "owner"}).status_code, 400)
        self.writing.refresh_from_db()
        self.assertEqual(self.writing.role, Role.AUTHOR)

    def test_a_role_change_does_not_bring_a_removed_member_back(self):
        url = reverse("change_role", args=["ada", self.writing.pk])
        with CaptureQueriesContext(connection) as queries:
            self.client.post(url, {"role": "editor"})

        # The lock makes a removal wait, so the row cannot vanish before the save.
        locked = [q["sql"] for q in queries if "FOR UPDATE" in q["sql"]]
        self.assertEqual(len(locked), 1)
        self.assertIn("chapisho_membership", locked[0])

    def test_an_admin_removes_a_member_but_not_the_account(self):
        self.client.post(reverse("remove_member", args=["ada", self.writing.pk]))
        self.assertFalse(Membership.objects.filter(pk=self.writing.pk).exists())
        self.assertTrue(User.objects.filter(pk=self.author.pk).exists())

    def test_neither_oneself_nor_a_member_of_another_site(self):
        for membership in (self.own, self.foreign):
            for name in ("change_role", "remove_member"):
                with self.subTest(name=name, membership=str(membership)):
                    url = reverse(name, args=["ada", membership.pk])
                    response = self.client.post(url, {"role": "author"})
                    self.assertEqual(response.status_code, 404)
                    membership.refresh_from_db()
                    self.assertEqual(membership.role, Role.ADMIN)


class InviteTest(TeamCase):
    def test_the_form_describes_every_role(self):
        response = self.client.get(self.url)
        self.assertContains(response, 'aria-describedby="id_role_helptext"', count=1)
        for role in Role:
            with self.subTest(role):
                self.assertContains(response, f"{role.label}</strong>", count=1)

    def test_the_link_is_shown_once_and_never_stored(self):
        response = self.client.post(self.url, {"note": "Joan", "role": "editor"})

        self.assertContains(response, "/studio/invite/#")
        self.assertIn("no-store", response["Cache-Control"])
        self.assertNotContains(self.client.get(self.url), "/studio/invite/#")

        planned = SiteInvitation.objects.get()
        self.assertEqual((planned.site, planned.role), (self.ada, Role.EDITOR))
        self.assertEqual(planned.invitation.invited_by, self.admin)

    def test_a_named_account_needs_a_note(self):
        response = self.client.post(self.url, {"role": "editor"})
        self.assertContains(response, "This field is required.")
        self.assertFalse(Invitation.objects.exists())

    def test_the_daily_limit_applies(self):
        with override_settings(ITHIBATI=settings.ITHIBATI | {"INVITATIONS_PER_DAY": 1}):
            for _attempt in range(2):
                response = self.client.post(self.url, {"note": "Joan", "role": "editor"})
        self.assertContains(response, "1 invitations in 24 hours")
        self.assertEqual(Invitation.objects.count(), 1)

    def test_only_an_open_invitation_of_the_site_is_withdrawn(self):
        own, token = self.invite()
        foreign, foreign_token = self.invite(site=self.bob, invited_by=self.stranger)

        self.client.post(reverse("withdraw_invitation", args=["ada", own.pk]))
        response = self.client.post(reverse("withdraw_invitation", args=["ada", foreign.pk]))

        self.assertIsNone(Invitation.find(token))
        self.assertEqual(response.status_code, 404)
        self.assertIsNotNone(Invitation.find(foreign_token))


class AddressedInviteTest(TeamCase):
    def setUp(self):
        super().setUp()
        self.enterContext(addressed())

    def test_the_invitation_goes_out_by_mail(self):
        data = {"identifier": " Joan@Example.org ", "role": "author"}
        response = self.client.post(self.url, data, follow=True)

        self.assertContains(response, "joan@example.org")
        self.assertNotContains(response, "/studio/invite/#")
        [message] = mail.outbox
        self.assertEqual(message.to, ["joan@example.org"])
        self.assertIn("Ada", message.subject)
        self.assertIn("/studio/invite/#", message.body)

    def test_the_link_is_shown_when_the_mail_fails(self):
        with mock.patch("ithibati.mail.EmailMultiAlternatives.send", side_effect=OSError):
            with self.assertLogs("ithibati.mail", "ERROR"):
                response = self.client.post(
                    self.url, {"identifier": "joan@example.org", "role": "author"}
                )
        self.assertContains(response, "/studio/invite/#")

    def test_an_account_of_another_site_looks_like_a_new_one(self):
        for address in ("mallory@example.org", "nobody0@example.org"):
            data = {"identifier": address, "role": "author"}
            response = self.client.post(self.url, data, follow=True)
            self.assertContains(response, f"The invitation went to {address}.")
        self.assertEqual(Invitation.objects.count(), 2)

    def test_a_member_or_an_invited_person_is_not_invited_again(self):
        self.invite(identifier="joan@example.org", note="")
        for address in ("linus@example.org", "joan@example.org"):
            with self.subTest(address=address):
                response = self.client.post(self.url, {"identifier": address, "role": "author"})
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "error-message")
        self.assertEqual(Invitation.objects.count(), 1)

    def test_an_open_invitation_of_another_site_stays_unmentioned(self):
        self.invite(site=self.bob, identifier="joan@example.org", note="")
        self.client.post(self.url, {"identifier": "joan@example.org", "role": "author"})
        self.assertEqual(SiteInvitation.objects.filter(site=self.ada).count(), 1)


class LostRightTest(TeamCase):
    def setUp(self):
        super().setUp()
        self.second = Membership.objects.create(
            user=baker.make(User), site=self.ada, role=Role.ADMIN
        )

    def token_of_second(self, site=None) -> str:
        return self.invite(site=site or self.ada, invited_by=self.second.user)[1]

    def test_open_invitations_end_with_the_admin_role(self):
        for name, data in (("change_role", {"role": "editor"}), ("remove_member", {})):
            with self.subTest(name=name):
                token, elsewhere = self.token_of_second(), self.token_of_second(self.bob)
                _, of_another = self.invite()

                self.client.post(reverse(name, args=["ada", self.second.pk]), data)

                self.assertIsNone(Invitation.find(token))
                self.assertIsNotNone(Invitation.find(elsewhere))
                self.assertIsNotNone(Invitation.find(of_another))

    def test_a_removed_member_keeps_no_invitation_to_their_address(self):
        self.enterContext(addressed())
        _, token = self.invite(identifier="linus@example.org", note="", role=Role.ADMIN)
        _, elsewhere = self.invite(
            identifier="linus@example.org", note="", site=self.bob, invited_by=self.stranger
        )

        self.client.post(reverse("remove_member", args=["ada", self.writing.pk]))

        self.assertIsNone(Invitation.find(token))
        self.assertIsNotNone(Invitation.find(elsewhere))

    def test_they_end_with_the_account(self):
        token = self.token_of_second()
        self.second.user.delete()
        self.assertIsNone(Invitation.find(token))

    def test_a_superadmin_keeps_them(self):
        User.objects.filter(pk=self.second.user_id).update(is_superuser=True)
        self.second = Membership.objects.get(pk=self.second.pk)
        token = self.token_of_second()
        self.second.delete()
        self.assertIsNotNone(Invitation.find(token))

    def test_they_end_with_the_site(self):
        # The link would otherwise create an account without any site.
        token = self.token_of_second()
        self.ada.delete()
        self.assertIsNone(Invitation.find(token))


class InviterTest(TeamCase):
    """A link counts only while the person who sent it may still invite to the site."""

    def setUp(self):
        super().setUp()
        self.inviter = baker.make(User)
        self.role = Membership.objects.create(user=self.inviter, site=self.ada, role=Role.ADMIN)
        self.planned, self.token = self.invite(invited_by=self.inviter)

    def assert_refused(self):
        self.assertNotContains(self.client.get(self.url), "Joan")
        self.client.force_login(self.stranger)
        self.assertRedirects(
            self.client.post("/studio/join/", {"token": self.token}), "/studio/invite/"
        )
        self.assertFalse(Membership.objects.filter(user=self.stranger, site=self.ada).exists())

        with self.assertRaises(PermissionDenied):
            invitation_accepted.send(
                sender=None, user=baker.make(User), invitation=self.planned.invitation
            )

    def test_a_deactivated_account(self):
        User.objects.filter(pk=self.inviter.pk).update(is_active=False)
        self.assert_refused()

    def test_a_role_moved_to_another_site(self):
        self.role.site = self.bob
        self.role.save()
        self.assert_refused()

    def test_a_right_lost_while_the_invitation_was_written(self):
        # No receiver runs here, as for an invitation stored right after the removal.
        Membership.objects.filter(pk=self.role.pk).update(role=Role.EDITOR)
        self.assert_refused()

    def test_the_right_decides_and_not_the_role(self):
        Membership.objects.filter(pk=self.role.pk).update(role=Role.EDITOR)
        with mock.patch.dict(RIGHTS, {Role.EDITOR: RIGHTS[Role.ADMIN]}):
            self.assertContains(self.client.get(self.url), "Joan")

    def test_a_former_superadmin(self):
        self.role.delete()
        User.objects.filter(pk=self.inviter.pk).update(is_superuser=True)
        self.planned, self.token = self.invite(invited_by=self.inviter)
        self.assertContains(self.client.get(self.url), "Joan")

        self.inviter.delete()
        self.planned.invitation.refresh_from_db()
        self.assert_refused()


class NewAccountTest(TeamCase):
    def test_the_account_gets_the_role_on_the_site(self):
        planned, _ = self.invite()
        user = baker.make(User)
        invitation_accepted.send(sender=None, user=user, invitation=planned.invitation)
        membership = Membership.objects.get(user=user)
        self.assertEqual((membership.site, membership.role), (self.ada, Role.EDITOR))

    def test_the_first_account_needs_no_site(self):
        invitation, _ = Invitation.issue(note="claim", grants_admin=True)
        user = baker.make(User)
        invitation_accepted.send(sender=None, user=user, invitation=invitation)
        self.assertFalse(Membership.objects.filter(user=user).exists())

    def test_any_other_link_needs_a_site(self):
        invitation, _ = Invitation.issue(note="Joan", invited_by=self.admin)
        with self.assertRaises(PermissionDenied):
            invitation_accepted.send(sender=None, user=baker.make(User), invitation=invitation)


class JoinTest(TeamCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.stranger)

    def join(self, token: str):
        return self.client.post("/studio/join/", {"token": token})

    def test_an_existing_account_joins_once(self):
        planned, token = self.invite()

        self.assertRedirects(self.join(token), "/studio/sites/ada/")
        membership = Membership.objects.get(user=self.stranger, site=self.ada)
        self.assertEqual(membership.role, Role.EDITOR)
        planned.invitation.refresh_from_db()
        self.assertIsNotNone(planned.invitation.accepted_at)

        self.client.force_login(baker.make(User))
        self.assertRedirects(self.join(token), "/studio/invite/")
        self.assertFalse(Membership.objects.filter(site=self.ada, role=Role.EDITOR)[1:].exists())

    def test_a_member_keeps_role_and_link(self):
        self.client.force_login(self.author)
        _, token = self.invite(role=Role.ADMIN)

        self.assertRedirects(self.join(token), "/studio/sites/ada/")

        self.writing.refresh_from_db()
        self.assertEqual(self.writing.role, Role.AUTHOR)
        self.assertIsNotNone(Invitation.find(token))

    def test_an_address_binds_the_invitation(self):
        self.enterContext(addressed())
        _, token = self.invite(identifier="joan@example.org", note="")

        response = self.client.post("/studio/join/", {"token": token}, follow=True)

        self.assertContains(response, "belongs to another address")
        self.assertFalse(Membership.objects.filter(user=self.stranger, site=self.ada).exists())
        self.assertIsNotNone(Invitation.find(token))

    def test_an_invitation_without_a_site_is_unknown(self):
        # Such as the one from claim, which makes the account a superadmin.
        _, token = Invitation.issue(note="claim", grants_admin=True)
        for unknown in (token, "", "nonsense"):
            with self.subTest(token=unknown):
                response = self.client.post("/studio/join/", {"token": unknown}, follow=True)
                self.assertContains(response, "unknown, expired or already used")
        self.assertIsNotNone(Invitation.find(token))

    def test_a_visitor_signs_in_and_returns_to_the_invitation(self):
        self.client.logout()
        self.assertContains(
            self.client.get("/studio/invite/"), "/studio/login/?next=/studio/invite/"
        )
        self.assertRedirects(self.join("x"), "/studio/login/?next=/studio/join/")
        self.client.force_login(self.stranger)
        self.assertRedirects(self.client.get("/studio/join/"), "/studio/invite/")


class ClosedPagesTest(TeamCase):
    def test_ithibatis_own_invitations_are_closed(self):
        # Any account could create one there, without a site or a role.
        planned, token = self.invite()
        self.client.force_login(baker.make(User, is_superuser=True))
        for url in (
            "/studio/invitations/",
            f"/studio/invitations/{planned.invitation_id}/withdraw/",
        ):
            for method in (self.client.get, self.client.post):
                with self.subTest(url=url, method=method.__name__):
                    self.assertEqual(method(url, {"note": "x"}).status_code, 404)
        self.assertIsNotNone(Invitation.find(token))
