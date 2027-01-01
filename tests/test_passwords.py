# SPDX-License-Identifier: AGPL-3.0-or-later
"""Posts that ask for a password."""

from datetime import timedelta
from importlib import import_module
from unittest import mock

from django.apps import apps
from django.contrib.auth.hashers import check_password, make_password
from django.test import Client, SimpleTestCase, TestCase
from django.utils import timezone

from chapisho import passwords
from chapisho.forms import AccessForm, DetailsForm
from chapisho.models import HourlyCount, Page, Post, Site
from tests.entries import make_entry, save_both
from tests.test_blog import BlogCase
from tests.test_publishing import PublishingCase
from tests.test_writing import Role
from tests.utils import SHIPPED_THEMES


PASSWORD = "fög & sea"


class ReadingTest(BlogCase):
    def setUp(self):
        self.post = self.published(
            draft__title="Fog", text="words for friends", draft__excerpt="In short"
        )
        self.post.set_unlisted(is_unlisted=True)
        self.set_password(self.post, PASSWORD)
        self.path = f"/{self.post.address}/"

    def set_password(self, post: Post, password: str) -> None:
        post.password = make_password(password)
        post.save()

    def enter(self, password: str, client: Client | None = None):
        client = client or self.client
        return client.post(self.path, {"password": password}, headers={"host": "ada.example"})

    def test_the_page_shows_the_form_alone(self):
        for theme in SHIPPED_THEMES:
            Site.objects.filter(pk=self.site.pk).update(theme=theme)
            with self.subTest(theme):
                response = self.get(self.path)
                self.assertContains(response, 'type="password"')
                for text in ("Fog", "words for friends", "In short", "og:", "canonical"):
                    self.assertNotContains(response, text)
                self.assertEqual(response["X-Robots-Tag"], "noindex, nofollow")
                self.assertIn("no-store", response["Cache-Control"])
                # The default theme would step in for a faulty one.
                self.assertEqual(Site.objects.get(pk=self.site.pk).theme_error, "")

    def test_the_password_opens_the_post_for_thirty_days(self):
        # Without a token of the page, since the form changes nothing on the server.
        client = Client(enforce_csrf_checks=True)
        self.assertRedirects(
            self.enter(" fög & sea ", client), self.path, fetch_redirect_response=False
        )
        (cookie,) = client.cookies.values()
        self.assertTrue(cookie["httponly"])
        self.assertNotIn("sea", cookie.value)

        response = client.get(self.path, headers={"host": "ada.example"})
        self.assertContains(response, "words for friends")
        # Neither a proxy nor the browser may keep the text for somebody else.
        self.assertIn("no-store", response["Cache-Control"])
        # The image would show the title to everybody.
        self.assertNotContains(response, "og:image")

        later = timezone.now() + timedelta(days=31)
        with mock.patch("time.time", return_value=later.timestamp()):
            self.assertNotContains(
                client.get(self.path, headers={"host": "ada.example"}), "words for friends"
            )

    def test_a_wrong_password_says_so(self):
        response = self.enter("sea")
        self.assertContains(response, 'role="alert"', status_code=403)
        self.assertNotContains(self.get(self.path), "words for friends")
        self.assertFalse(self.client.cookies)

    def test_a_new_password_closes_the_post_again(self):
        self.enter(PASSWORD)
        self.set_password(self.post, "new")
        self.assertNotContains(self.get(self.path), "words for friends")

    def test_the_cookie_of_one_post_opens_no_other(self):
        self.enter(PASSWORD)
        other = self.published(draft__title="Rain", text="other words", slug="rain")
        other.set_unlisted(is_unlisted=True)
        self.set_password(other, PASSWORD)
        for post, name in ((self.post, "words for friends"), (other, "Password")):
            with self.subTest(name):
                self.assertContains(self.get(f"/{post.address}/"), name)

        # Its value under the name of the other one.
        value = self.client.cookies[passwords.cookie_name(self.post)].value
        self.client.cookies[passwords.cookie_name(other)] = value
        self.assertNotContains(self.get(f"/{other.address}/"), "other words")

    def test_wrong_passwords_lock_out_the_address_they_come_from(self):
        for _ in range(5):
            self.assertEqual(self.enter("sea").status_code, 403)
        # Not even the right one, which would tell a program that it found it.
        self.assertContains(self.enter(PASSWORD), 'role="alert"', status_code=429)

        neighbour = Client(REMOTE_ADDR="192.0.2.7")
        self.assertEqual(self.enter(PASSWORD, neighbour).status_code, 302)

        HourlyCount.objects.update(hour=timezone.now() - timedelta(hours=2))
        self.assertEqual(self.enter(PASSWORD).status_code, 302)

    def test_a_household_with_ipv6_counts_as_one_address(self):
        # It has a whole network, so a program could take a new address for each attempt.
        for number in range(5):
            self.enter("sea", Client(REMOTE_ADDR=f"2001:db8:1:2::{number}"))
        for address, status in (("2001:db8:1:2:3::9", 429), ("2001:db8:1:3::1", 403)):
            with self.subTest(address):
                response = self.enter("sea", Client(REMOTE_ADDR=address))
                self.assertEqual(response.status_code, status)

    def test_an_ipv4_address_in_the_form_of_ipv6_counts_alone(self):
        for _ in range(6):
            self.enter("sea", Client(REMOTE_ADDR="::ffff:192.0.2.7"))
        for address, status in (("192.0.2.7", 429), ("::ffff:192.0.2.8", 403)):
            with self.subTest(address):
                response = self.enter("sea", Client(REMOTE_ADDR=address))
                self.assertEqual(response.status_code, status)

    def test_the_right_password_does_not_count(self):
        # Many people may share an address, such as in an office.
        for _ in range(6):
            self.assertEqual(self.enter(PASSWORD, Client()).status_code, 302)
        self.assertEqual(self.enter("sea").status_code, 403)

    def test_the_address_is_not_stored(self):
        self.enter("sea", Client(REMOTE_ADDR="192.0.2.7"))
        self.assertNotIn("192.0.2.7", HourlyCount.objects.get().key)

    def test_a_server_on_a_socket_knows_no_address(self):
        self.assertEqual(self.enter("sea", Client(REMOTE_ADDR="")).status_code, 403)

    def test_no_card_shows_the_title(self):
        with mock.patch("chapisho.sharing.card_response") as drawn:
            path = f"/card/entry/{self.post.address}/x.jpg"
            self.assertEqual(self.get(path).status_code, 404)
        drawn.assert_not_called()

    def test_an_open_form_leads_to_the_post_once_it_needs_no_password(self):
        self.post.password = ""
        self.post.save()
        for ai_bots in ("ignore", "support"):
            Site.objects.filter(pk=self.site.pk).update(ai_bots=ai_bots)
            with self.subTest(ai_bots):
                response = self.enter("sea")
                self.assertRedirects(response, self.path, fetch_redirect_response=False)


class StudioTest(PublishingCase):
    def stored(self, post: Post | Page) -> Post:
        return Post.objects.get(pk=post.pk)

    def protected(self, role: Role = Role.AUTHOR) -> Post:
        post = self.stored(self.draft(self.sign_in(role)))
        post.set_unlisted(is_unlisted=True)
        post.password = make_password("sea of fog")
        save_both(post)
        return post

    def test_the_details_set_a_password_that_nobody_can_read(self):
        post = self.draft(self.sign_in(Role.AUTHOR))
        self.act(post, "publish", visibility="unlisted", password=" fog ")
        stored = self.stored(post).password
        self.assertNotIn("fog", stored)
        self.assertTrue(check_password("fog", stored))

        page = self.client.get(self.url("edit", post))
        self.assertContains(page, "A password is set.")
        self.assertContains(page, "Only with a password")
        self.assertContains(page, "Only people with the link and the password can read it.")
        self.assertNotContains(page, stored)

    def test_an_empty_field_keeps_the_password(self):
        post = self.protected()
        self.act(post, "publish", visibility="unlisted", password="")
        self.assertEqual(self.stored(post).password, post.password)

    def test_a_new_one_replaces_it(self):
        post = self.protected()
        # Somebody who types a password wants one, whatever the box says.
        self.act(post, "publish", visibility="unlisted", password="new", removes_password="on")
        self.assertTrue(check_password("new", self.stored(post).password))

    def test_the_box_removes_it(self):
        post = self.protected()
        self.assertContains(self.client.get(self.url("edit", post)), 'name="removes_password"')
        self.act(post, "publish", visibility="unlisted", removes_password="on")
        self.assertEqual(self.stored(post).password, "")
        page = self.client.get(self.url("edit", post))
        # page.mjs shows both once there is one again.
        for tag in ("p", "label"):
            self.assertContains(page, f"<{tag} data-password-set hidden")

    def test_a_public_post_has_none(self):
        post = self.protected()
        self.act(post, "publish", slug="hello", visibility="public", password="fog")
        self.assertEqual(self.stored(post).password, "")

    def test_a_refused_form_keeps_what_somebody_typed(self):
        post = self.draft(self.sign_in(Role.AUTHOR))
        response = self.act(
            post, "publish", visibility="unlisted", password="fog", slug="not a slug"
        )
        self.assertContains(response, 'value="fog"')

    def test_only_those_who_may_publish_get_the_field(self):
        post = self.protected(Role.CONTRIBUTOR)
        self.assertNotContains(self.client.get(self.url("edit", post)), 'name="password"')


class PasswordManagerTest(SimpleTestCase):
    def test_no_manager_fills_in_a_password_for_readers(self):
        expected = {
            "autocomplete": "new-password",
            "data-1p-ignore": True,
            "data-bwignore": True,
            "data-form-type": "other",
            "data-lpignore": "true",
        }
        for form in (DetailsForm, AccessForm):
            with self.subTest(form.__name__):
                attrs = form.base_fields["password"].widget.attrs
                self.assertEqual({name: attrs.get(name) for name in expected}, expected)


class MigrationTest(TestCase):
    def test_a_stored_password_becomes_a_hash(self):
        site = Site.objects.create(name="ada", slug="ada")
        post = make_entry(Post, site=site)
        post.set_unlisted(is_unlisted=True)
        post.password = "sea of fog"
        post.save()
        without = make_entry(Post, site=site)
        migration = import_module("chapisho.migrations.0048_hash_post_passwords")
        migration.hash_passwords(apps, None)
        for each in (post, without):
            each.refresh_from_db()
        self.assertTrue(check_password("sea of fog", post.password))
        self.assertEqual(without.password, "")
