# SPDX-License-Identifier: AGPL-3.0-or-later
from django.test import TestCase, override_settings
from django.urls import get_resolver, reverse
from ithibati.testing import sign_in_confirmed
from model_bakery import baker

from chapisho.models import Domain, Membership, Site, User
from tests.utils import site_patterns, OPEN_TO_CONTRIBUTORS, site_urls


class StudioCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.ada, cls.bob, cls.cleo = (
            Site.objects.create(name=name, slug=name.lower()) for name in ("Ada", "Bob", "Cleo")
        )

        cls.member = baker.make(User)
        for site, role in ((cls.ada, "admin"), (cls.bob, "author")):
            baker.make(Membership, user=cls.member, site=site, role=role)

    def setUp(self):
        self.client.force_login(self.member)


class EntryTest(StudioCase):
    def test_a_visitor_signs_in_first(self):
        self.client.logout()
        self.assertRedirects(self.client.get("/studio/"), "/studio/login/?next=/studio/")

    def test_the_start_page_leads_to_the_first_site(self):
        self.assertRedirects(self.client.get("/studio/"), "/studio/sites/ada/")

    def test_the_start_page_leads_back_to_the_last_site(self):
        self.client.get("/studio/sites/bob/")
        self.assertRedirects(self.client.get("/studio/"), "/studio/sites/bob/")
        Membership.objects.filter(user=self.member, site=self.bob).delete()
        self.assertRedirects(self.client.get("/studio/"), "/studio/sites/ada/")

    def test_an_account_without_a_site_gets_an_explanation(self):
        self.client.force_login(baker.make(User))
        self.assertContains(self.client.get("/studio/"), "You have no site yet")
        self.assertNotContains(self.client.get("/studio/"), "/studio/admin/")

    def test_the_first_superadmin_can_create_a_site(self):
        Site.objects.all().delete()
        self.client.force_login(baker.make(User, is_superuser=True, is_staff=True))
        response = self.client.get("/studio/")
        self.assertContains(response, 'href="/studio/new-site/"')
        self.assertNotContains(response, "invite")


class OverviewTest(StudioCase):
    def test_it_shows_the_site(self):
        response = self.client.get("/studio/sites/bob/")
        self.assertContains(response, "<h1", count=1)
        self.assertContains(response, "Bob</h1>")

    def test_the_switcher_lists_the_sites_of_the_account_only(self):
        response = self.client.get("/studio/sites/ada/")
        for path in ("/studio/sites/ada/", "/studio/sites/bob/"):
            self.assertContains(response, f'href="{path}"')
        self.assertNotContains(response, "Cleo")

        self.client.force_login(baker.make(User, is_superuser=True))
        self.assertContains(self.client.get("/studio/sites/ada/"), 'href="/studio/sites/cleo/"')

    def test_it_links_to_the_blog(self):
        Domain.objects.create(site=self.ada, host="www.ada.example")
        Domain.objects.create(site=self.ada, host="ada.example", is_primary=True)

        for origin, address in (
            ("https://studio.example", "https://ada.example/"),
            # In development the blogs share the studio's port.
            ("http://localhost:8000", "http://ada.example:8000/"),
        ):
            host = origin.partition("://")[2]
            with self.subTest(origin=origin), override_settings(SITE_URL=origin):
                response = self.client.get("/studio/sites/ada/", headers={"host": host})
                self.assertContains(response, f'href="{address}"')

    def test_only_staff_sees_the_technical_admin(self):
        self.assertNotContains(self.client.get("/studio/sites/ada/"), reverse("admin:index"))
        self.client.force_login(baker.make(User, is_superuser=True, is_staff=True))
        self.assertContains(self.client.get("/studio/sites/ada/"), reverse("admin:index"))


class EverySiteViewTest(StudioCase):
    def test_every_url_about_a_site_checks_the_rights(self):
        patterns = list(site_patterns(get_resolver()))
        self.assertTrue(patterns)
        for route, pattern in patterns:
            with self.subTest(route=route):
                self.assertTrue(getattr(pattern.callback, "checks_site", False))

    def test_the_site_and_the_role_decide_before_anything_else(self):
        contributor = baker.make(User)
        baker.make(Membership, user=contributor, site=self.ada, role="contributor")
        self.client.force_login(contributor)

        for method in (self.client.get, self.client.post):
            for name, url in site_urls("ada"):
                with self.subTest(method=method.__name__, url=url):
                    # Forbidden and not missing, so the 404 below comes from the site.
                    is_forbidden = method(url).status_code == 403
                    self.assertEqual(is_forbidden, name not in OPEN_TO_CONTRIBUTORS)

            for _name, url in site_urls("bob"):
                with self.subTest(method=method.__name__, url=url):
                    self.assertEqual(method(url).status_code, 404)


class TechnicalAdminTest(TestCase):
    def test_a_superadmin_creates_a_site_and_its_domain(self):
        sign_in_confirmed(self.client, baker.make(User, is_superuser=True, is_staff=True))
        data = {"name": "Ada", "slug": "ada", "language": "en", "time_zone": "UTC"}
        response = self.client.post(reverse("admin:chapisho_site_add"), data)
        self.assertRedirects(response, reverse("admin:chapisho_site_changelist"))

        site = Site.objects.get()
        url = reverse("admin:chapisho_domain_add")
        for host, status in (("ada.example", 302), ("other.example", 200)):
            # A site has one primary domain; the form says so instead of failing.
            with self.subTest(host=host):
                data = {"site": site.pk, "host": host, "is_primary": "on"}
                self.assertEqual(self.client.post(url, data).status_code, status)

        self.assertRedirects(self.client.get("/studio/"), "/studio/sites/ada/")
