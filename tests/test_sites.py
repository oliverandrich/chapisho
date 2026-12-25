# SPDX-License-Identifier: AGPL-3.0-or-later
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.utils import translation
from model_bakery import baker

from chapisho.models import Domain, Membership, Site, User


class SiteTest(TestCase):
    def test_two_sites_need_different_slugs(self):
        # The slug names the site in the studio's URLs.
        Site.objects.create(name="One", slug="blog")
        with self.assertRaises(IntegrityError):
            Site.objects.create(name="Two", slug="blog")

    def test_language_and_time_zone_are_known_ones(self):
        site = Site(name="One", slug="one", language="sw", time_zone="Africa/Nairobi")
        site.full_clean()

        for field, value in (("language", "xx"), ("time_zone", "Mars/Olympus")):
            with self.subTest(field), self.assertRaises(ValidationError) as raised:
                wrong = Site(name="Two", slug="two")
                setattr(wrong, field, value)
                wrong.full_clean()
            self.assertEqual(list(raised.exception.message_dict), [field])

    def test_the_languages_have_translated_names(self):
        with translation.override("de"):
            self.assertEqual(Site(language="de").get_language_display(), "Deutsch")

    def test_deleting_a_site_keeps_its_people(self):
        membership = baker.make(Membership)
        baker.make(Domain, site=membership.site, host="one.example")
        membership.site.delete()
        self.assertFalse(Domain.objects.exists() or Membership.objects.exists())
        self.assertTrue(User.objects.filter(pk=membership.user_id).exists())


class DomainTest(TestCase):
    def setUp(self):
        self.site = Site.objects.create(name="One", slug="one")

    def test_a_host_is_stored_as_browsers_send_it(self):
        hosts = {
            " Blog.Example ": "blog.example",
            "blog2.example.": "blog2.example",
            # The full stop of Chinese and Japanese keyboards separates labels as well.
            "blog3.example。": "blog3.example",
            "bücher.example": "xn--bcher-kva.example",
            # idna refuses the hyphens, but such domains exist.
            "ab--cd.example.": "ab--cd.example",
            # Browsers keep the ß; the older standard in Python's codec turns it into ss.
            "straße.example": "xn--strae-oqa.example",
        }

        for typed, stored in hosts.items():
            with self.subTest(typed):
                domain = Domain(site=self.site, host=typed)
                domain.full_clean()
                domain.save()
                domain.refresh_from_db()
                self.assertEqual(domain.host, stored)

    def test_only_a_host_name_is_valid(self):
        wrong = (
            "",
            "example",
            "https://blog.example",
            "blog.example:8000",
            "blog.example/path",
            "a b.example",
            "-a.example",
            "a..example",
            "192.0.2.1",
            "192.0.2.10",
            "blog.123",
            "blog.example..",
        )

        for host in wrong:
            with self.subTest(host), self.assertRaises(ValidationError) as raised:
                Domain(site=self.site, host=host).full_clean()
            self.assertEqual(list(raised.exception.message_dict), ["host"])

    def test_a_lookup_finds_a_host_in_any_spelling(self):
        domain = Domain.objects.create(site=self.site, host="bücher.example")
        self.assertEqual(Domain.objects.get(host="BÜCHER.example."), domain)

    def test_the_studios_host_belongs_to_no_site(self):
        for url in ("https://studio.example", "https://stüdio.example:8443"):
            host = url.removeprefix("https://").removesuffix(":8443").capitalize()
            with self.subTest(host=host), override_settings(SITE_URL=url):
                with self.assertRaises(ValidationError) as raised:
                    Domain(site=self.site, host=host).full_clean()
                self.assertEqual(list(raised.exception.message_dict), ["host"])

    def test_a_host_belongs_to_one_site(self):
        Domain.objects.create(site=self.site, host="blog.example")
        other = Site.objects.create(name="Two", slug="two")
        with self.assertRaises(IntegrityError):
            Domain.objects.create(site=other, host="BLOG.example")

    def test_a_site_has_one_primary_domain_and_any_number_of_others(self):
        Domain.objects.create(site=self.site, host="a.example", is_primary=True)
        for host in ("b.example", "c.example"):
            Domain.objects.create(site=self.site, host=host)

        with self.assertRaises(IntegrityError), transaction.atomic():
            Domain.objects.create(site=self.site, host="d.example", is_primary=True)

        other = Site.objects.create(name="Two", slug="two")
        Domain.objects.create(site=other, host="e.example", is_primary=True)


class MembershipTest(TestCase):
    def test_an_account_has_one_role_per_site(self):
        first, second = (Site.objects.create(name=name, slug=name) for name in ("one", "two"))
        user = baker.make(User)
        Membership.objects.create(user=user, site=first, role=Membership.Role.ADMIN)
        Membership.objects.create(user=user, site=second, role=Membership.Role.AUTHOR)

        with self.assertRaises(IntegrityError):
            Membership.objects.create(user=user, site=first, role=Membership.Role.EDITOR)

    def test_the_roles(self):
        self.assertEqual(Membership.Role.values, ["admin", "editor", "author", "contributor"])
