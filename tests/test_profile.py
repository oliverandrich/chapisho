# SPDX-License-Identifier: AGPL-3.0-or-later
"""The profile of a person, which belongs to the account and not to a site."""

import re

from django.test import TestCase
from django.urls import reverse
from model_bakery import baker

from tests.entries import make_entry
from chapisho.models import AuthorAddress, Domain, Membership, Post, ProfileLink, Site, User

PROFILE = "/studio/profile/"


class ProfileTest(TestCase):
    def setUp(self):
        self.user = baker.make(User)
        self.client.force_login(self.user)

    def add(self, url: str, service: str = ""):
        return self.client.post(reverse("add_profile_link"), {"url": url, "service": service})

    def links(self) -> list[str]:
        return [link.url for link in ProfileLink.objects.filter(user=self.user)]

    def test_name_and_sentence(self):
        about = {"name": "  Ada \n Lovelace ", "bio": "Writes about\nmachines."}
        self.assertRedirects(self.client.post(PROFILE, about), PROFILE)
        self.user.refresh_from_db()
        self.assertEqual(
            (self.user.name, self.user.bio), ("Ada Lovelace", "Writes about machines.")
        )
        self.assertContains(self.client.get(PROFILE), 'value="Ada Lovelace"')

        # Both are voluntary.
        self.client.post(PROFILE, {"name": "", "bio": ""})
        self.user.refresh_from_db()
        self.assertEqual((self.user.name, self.user.bio), ("", ""))

    def about(self, **fields):
        response = self.client.post(PROFILE, {"name": "", "slug": "", "bio": ""} | fields)
        self.user.refresh_from_db()
        return response

    def former(self) -> list[str]:
        found = AuthorAddress.objects.filter(user=self.user)
        return list(found.order_by("slug").values_list("slug", flat=True))

    def test_the_address_of_the_page(self):
        # Nobody has a page without a name. The username is the login.
        self.about()
        self.assertIsNone(self.user.slug)

        baker.make(User, slug="ada")
        self.about(name="Ada")
        self.assertEqual(self.user.slug, "ada-2")
        self.assertContains(self.client.get(PROFILE), 'value="ada-2"')
        self.about(name="Ada Lovelace", slug="ada-2")
        self.assertEqual(self.user.slug, "ada-2")

        self.about(name="Ada Lovelace", slug="Countess")
        self.assertEqual((self.user.slug, self.former()), ("countess", ["ada-2"]))
        # Empty makes a new one from the name.
        self.about(name="Ada Lovelace")
        self.assertEqual((self.user.slug, self.former()), ("ada-lovelace", ["ada-2", "countess"]))
        # Somebody may take back an address of their own.
        self.about(name="Ada Lovelace", slug="ada-2")
        self.assertEqual((self.user.slug, self.former()), ("ada-2", ["ada-lovelace", "countess"]))

        # The address outlasts the name, which may come back.
        self.about(slug="ada-2")
        self.assertEqual((self.user.name, self.user.slug), ("", "ada-2"))

    def test_an_address_belongs_to_one_person(self):
        bob = baker.make(User, slug="bob")
        AuthorAddress.objects.create(user=bob, slug="robert")
        for slug in ("bob", "Bob", "robert"):
            with self.subTest(slug):
                self.assertContains(self.about(name="Ada", slug=slug), "has this address")
                self.assertIsNone(self.user.slug)
        self.about(name="Robert")
        self.assertEqual(self.user.slug, "robert-2")
        self.assertContains(self.about(name="Ada", slug="a b"), "valid “slug”")

    def test_a_text_that_is_too_long(self):
        response = self.client.post(PROFILE, {"name": "a" * 81, "bio": "b" * 201})
        self.assertContains(response, "at most 80 characters")
        self.assertContains(response, "at most 200 characters")
        self.user.refresh_from_db()
        self.assertEqual(self.user.name, "")

    def test_what_mastodon_needs_to_credit_somebody(self):
        site = baker.make(Site, name="Ada", slug="ada", shows_authors=True)
        Domain.objects.create(site=site, host="ada.example", is_primary=True)
        other = baker.make(Site, name="Bob", slug="bob", shows_authors=False)
        Domain.objects.create(site=other, host="bob.example", is_primary=True)
        for each in (site, other):
            baker.make(Membership, user=self.user, site=each, role="author")
        # The sidebar links to a blog too, but not as text.
        self.assertNotContains(self.client.get(PROFILE), ">ada.example<")

        self.add("@ada@chaos.social")
        response = self.client.get(PROFILE)
        self.assertContains(response, "https://chaos.social/settings/verification")
        self.assertContains(response, ">ada.example<")
        # This blog names nobody.
        self.assertNotContains(response, ">bob.example<")

        # Superadmins see every site, but write for some only.
        User.objects.filter(pk=self.user.pk).update(is_superuser=True)
        for slug in ("cleo", "dora"):
            each = baker.make(Site, name=slug, slug=slug, shows_authors=True)
            Domain.objects.create(site=each, host=f"{slug}.example", is_primary=True)
        make_entry(Post, site=each, author=self.user, slug="fog")
        response = self.client.get(PROFILE)
        self.assertContains(response, ">dora.example<")
        self.assertContains(response, ">ada.example<", 1)
        self.assertNotContains(response, ">cleo.example<")

        Site.objects.update(shows_authors=False)
        self.assertNotContains(self.client.get(PROFILE), "settings/verification")

    def test_what_mastodon_can_verify(self):
        User.objects.filter(pk=self.user.pk).update(name="Ada", slug="ada")
        self.add("@ada@chaos.social")
        sites = {}
        for slug, fields in {
            "ada": {},
            "bob": {"verifies_authors": False},
            "cleo": {"shows_authors": False},
            "dora": {"password": "x"},
            "eve": {},
        }.items():
            sites[slug] = site = Site.objects.create(
                name=slug, slug=slug, **{"shows_authors": True} | fields
            )
            Domain.objects.create(site=site, host=f"{slug}.example", is_primary=True)
            Membership.objects.create(user=self.user, site=site, role="author")
            if slug != "eve":
                post = make_entry(Post, site=site, author=self.user, draft__title="Fog", slug="fog")
                post.publish()

        text = self.client.get(PROFILE).text
        found = re.findall(r"<li>https?://([^<]*)</li>", text)
        self.assertEqual(
            found, ["ada.example/author/ada/", "ada.example/", "bob.example/author/ada/"]
        )
        self.assertIn("https://chaos.social/settings/profile", text)

        Post.objects.all().delete()
        self.assertNotIn("settings/profile", self.client.get(PROFILE).text)

    def test_the_address_tells_the_service(self):
        self.assertRedirects(self.add("@ada@chaos.social"), PROFILE)
        self.add("github.com/ada")
        found = [(str(link), link.url) for link in ProfileLink.objects.all()]
        expected = [
            ("Mastodon", "https://chaos.social/@ada"),
            ("GitHub", "https://github.com/ada"),
        ]
        self.assertEqual(found, expected)
        self.assertContains(self.client.get(PROFILE), "Move GitHub up")

    def test_an_unusable_address_says_why(self):
        for url in ("", "javascript:alert(1)", "ada"):
            with self.subTest(url=url):
                self.assertEqual(self.add(url).status_code, 200)
        self.assertContains(self.add("javascript:alert(1)"), "This is no address of a page.")
        self.assertEqual(self.links(), [])

    def test_order_and_removal(self):
        for name in ("a", "b", "c"):
            self.add(f"https://{name}.example")
        first, _second, third = ProfileLink.objects.all()
        self.client.post(reverse("move_profile_link", args=[third.pk]), {"direction": "up"})
        self.assertEqual(self.links(), [f"https://{name}.example" for name in "acb"])
        self.client.post(reverse("move_profile_link", args=[first.pk]), {"direction": "down"})
        self.assertEqual(self.links(), [f"https://{name}.example" for name in "cab"])

        self.client.post(reverse("delete_profile_link", args=[first.pk]))
        self.assertEqual(self.links(), [f"https://{name}.example" for name in "cb"])

    def test_the_links_of_somebody_else(self):
        other = ProfileLink.objects.create(
            user=baker.make(User), url="https://bob.example", service="website"
        )
        self.assertNotContains(self.client.get(PROFILE), "bob.example")
        for name in ("move_profile_link", "delete_profile_link"):
            with self.subTest(name):
                response = self.client.post(reverse(name, args=[other.pk]))
                self.assertEqual(response.status_code, 404)
        self.assertTrue(ProfileLink.objects.filter(pk=other.pk).exists())

    def test_a_visitor_signs_in_first(self):
        self.client.logout()
        self.assertRedirects(
            self.client.get(PROFILE),
            f"/studio/login/?next={PROFILE}",
            fetch_redirect_response=False,
        )

    def test_changes_need_a_post(self):
        link = ProfileLink.objects.create(user=self.user, url="https://a.example")
        for url in (
            reverse("move_profile_link", args=[link.pk]),
            reverse("delete_profile_link", args=[link.pk]),
        ):
            self.assertEqual(self.client.get(url).status_code, 405)
        # The address bar after a refused form, and the return from a login.
        for name in ("add_profile_link", "photo"):
            self.assertRedirects(self.client.get(reverse(name)), PROFILE)
