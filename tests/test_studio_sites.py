# SPDX-License-Identifier: AGPL-3.0-or-later
from datetime import timedelta
from unittest import mock

from django.db import IntegrityError, connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from ithibati.testing import sign_in_confirmed
from model_bakery import baker

from chapisho.models import Domain, Membership, Site, User

NEW = {"name": "Ada's Notes", "host": "Ada.example", "language": "de", "time_zone": "Europe/Berlin"}


class SiteCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.site = Site.objects.create(name="Bob", slug="bob")
        cls.primary = Domain.objects.create(site=cls.site, host="bob.example", is_primary=True)
        cls.other = Domain.objects.create(site=cls.site, host="www.bob.example")

        cls.foreign = Site.objects.create(name="Cleo", slug="cleo")
        cls.foreign_domain = Domain.objects.create(site=cls.foreign, host="cleo.example")

        cls.superadmin = baker.make(User, is_superuser=True)
        cls.members = {role: baker.make(User) for role in Membership.Role.values}
        for role, user in cls.members.items():
            Membership.objects.create(user=user, site=cls.site, role=role)

    def setUp(self):
        sign_in_confirmed(self.client, self.superadmin)


class RightsTest(SiteCase):
    def statuses(self, method: str, url: str) -> dict[str, int]:
        found = {}
        for role, user in {**self.members, "superadmin": self.superadmin}.items():
            sign_in_confirmed(self.client, user)
            found[role] = getattr(self.client, method)(url).status_code
        return found

    def test_site_admins_open_the_settings(self):
        expected = {"admin": 200, "editor": 403, "author": 403, "contributor": 403}
        for page in ("", "look/", "preview-images/", "menus/", "ai-bots/", "domains/"):
            with self.subTest(page=page):
                found = self.statuses("get", f"/studio/sites/bob/settings/{page}")
                self.assertEqual(found, expected | {"superadmin": 200})

    def test_only_superadmins_create_and_delete_sites_and_change_domains(self):
        for method, url in (
            ("get", "/studio/new-site/"),
            ("get", "/studio/sites/bob/delete/"),
            ("post", "/studio/sites/bob/settings/domains/add/"),
            ("post", f"/studio/sites/bob/settings/domains/{self.primary.pk}/primary/"),
            ("post", f"/studio/sites/bob/settings/domains/{self.other.pk}/delete/"),
        ):
            with self.subTest(url=url):
                found = self.statuses(method, url)
                self.assertNotEqual(found.pop("superadmin"), 403)
                self.assertEqual(set(found.values()), {403})

    def test_the_pages_offer_only_what_the_account_may_do(self):
        self.client.force_login(self.members["admin"])
        page = self.client.get("/studio/sites/bob/settings/domains/")
        self.assertContains(page, "www.bob.example")
        self.assertNotContains(page, "/settings/domains/add/")
        self.assertNotContains(page, f"/settings/domains/{self.other.pk}/")
        page = self.client.get("/studio/sites/bob/settings/")
        for path in ("/studio/new-site/", "/studio/sites/bob/delete/"):
            self.assertNotContains(page, path)

        self.client.force_login(self.members["editor"])
        self.assertNotContains(self.client.get("/studio/sites/bob/"), "/studio/sites/bob/settings/")


class NewSiteTest(SiteCase):
    def test_a_site_starts_with_its_primary_domain(self):
        self.assertContains(self.client.get("/studio/sites/bob/"), 'href="/studio/new-site/"')

        response = self.client.post("/studio/new-site/", NEW)
        self.assertRedirects(response, "/studio/sites/adas-notes/")

        site = Site.objects.get(slug="adas-notes")
        self.assertEqual((site.language, site.time_zone), ("de", "Europe/Berlin"))

        domain = site.domains.get()
        self.assertEqual((domain.host, domain.is_primary), ("ada.example", True))

    def test_its_creator_belongs_to_the_team(self):
        self.client.post("/studio/new-site/", NEW)
        membership = Membership.objects.get(site__slug="adas-notes")
        self.assertEqual(membership.user_id, int(self.client.session["_auth_user_id"]))
        self.assertEqual(membership.role, Membership.Role.ADMIN)

    def test_equal_and_foreign_names_get_a_short_name_of_their_own(self):
        for number, (name, slug) in enumerate(
            (("Bob", "bob-2"), ("Bob!", "bob-3"), ("日本", "site"), ("x" * 100, "x" * 40))
        ):
            with self.subTest(name=name):
                data = {**NEW, "name": name, "host": f"n{number}.example"}
                self.assertRedirects(
                    self.client.post("/studio/new-site/", data), f"/studio/sites/{slug}/"
                )

    @override_settings(SITE_URL="https://testserver")
    def test_an_unusable_domain_creates_nothing(self):
        for host, message in (
            ("bob.example", "already belongs"),
            ("not a host", "Enter a valid domain"),
            ("", "This field is required"),
        ):
            with self.subTest(host=host):
                response = self.client.post("/studio/new-site/", {**NEW, "host": host})
                self.assertContains(response, message)

        self.assertEqual(Site.objects.count(), 2)

    @override_settings(SITE_URL="https://studio.example")
    def test_a_blog_may_share_the_domain_of_the_studio(self):
        host = {"host": "studio.example"}
        field = 'value="studio.example"'
        self.assertContains(self.client.get("/studio/new-site/", headers=host), field)
        self.client.post("/studio/new-site/", {**NEW, **host}, headers=host)
        self.assertContains(self.client.get("/", headers=host), "Ada&#39;s Notes")

        # The next blog needs another one.
        self.assertNotContains(self.client.get("/studio/new-site/", headers=host), field)

    @override_settings(SITE_URL="http://localhost:8000")
    def test_a_name_that_no_blog_can_have_is_not_suggested(self):
        response = self.client.get("/studio/new-site/", headers={"host": "localhost:8000"})
        self.assertNotContains(response, 'value="localhost"')

    def test_a_name_or_domain_taken_at_the_same_moment_is_refused(self):
        with mock.patch.object(Domain, "save", side_effect=IntegrityError):
            response = self.client.post("/studio/new-site/", NEW)
        self.assertContains(response, "Please try again")
        self.assertEqual(Site.objects.count(), 2)

    def test_the_first_site_is_created_in_the_studio(self):
        Site.objects.all().delete()
        self.assertContains(self.client.get("/studio/"), 'href="/studio/new-site/"')
        self.assertEqual(self.client.get("/studio/new-site/").status_code, 200)


class SettingsTest(SiteCase):
    def test_a_site_admin_changes_the_name_language_and_time_zone(self):
        self.client.force_login(self.members["admin"])
        data = {"name": "Robert", "language": "fr", "time_zone": "Europe/Paris", "slug": "x"}
        response = self.client.post("/studio/sites/bob/settings/", data, follow=True)
        self.assertRedirects(response, "/studio/sites/bob/settings/")
        self.assertContains(response, "Saved")

        self.site.refresh_from_db()
        self.assertEqual(
            (self.site.name, self.site.language, self.site.time_zone, self.site.slug),
            ("Robert", "fr", "Europe/Paris", "bob"),
        )

    def test_the_submenu_opens_on_every_page_of_the_settings(self):
        link = 'href="/studio/sites/bob/settings/menus/"'
        self.assertNotContains(self.client.get("/studio/sites/bob/posts/"), link)
        for page in ("", "look/", "preview-images/", "menus/", "ai-bots/", "domains/"):
            with self.subTest(page=page):
                response = self.client.get(f"/studio/sites/bob/settings/{page}")
                self.assertContains(response, link)
                self.assertContains(response, 'aria-current="page"', count=1)

    def test_a_refused_name_stays_in_the_form_only(self):
        response = self.client.post("/studio/sites/bob/settings/", {"name": "", "language": "fr"})
        self.assertContains(response, "This field is required")
        # The navigation keeps the stored name.
        self.assertContains(response, 'aria-label="Bob"')


class DomainsTest(SiteCase):
    def hosts(self, site=None) -> list[tuple[str, bool]]:
        return list((site or self.site).domains.values_list("host", "is_primary"))

    def test_a_further_domain_redirects(self):
        self.client.post("/studio/sites/bob/settings/domains/add/", {"host": "blog.bob.example"})
        self.assertIn(("blog.bob.example", False), self.hosts())

    def test_the_first_domain_becomes_the_primary_one(self):
        self.foreign.domains.all().delete()
        self.client.post("/studio/sites/cleo/settings/domains/add/", {"host": "new.example"})
        self.assertEqual(self.hosts(self.foreign), [("new.example", True)])

    def test_a_refused_domain_says_why(self):
        response = self.client.post(
            "/studio/sites/bob/settings/domains/add/", {"host": "cleo.example"}
        )
        self.assertContains(response, "already belongs")
        self.assertContains(response, 'value="cleo.example"')
        # The navigation stays on the page whose form was refused.
        self.assertContains(response, 'aria-current="page"', count=1)

    def test_a_reload_after_a_refused_domain_shows_the_settings(self):
        response = self.client.post(
            "/studio/sites/bob/settings/domains/add/", {"host": "cleo.example"}
        )
        url = "/studio/sites/bob/settings/domains/"
        self.assertEqual(response["HX-Push-Url"], url)
        self.assertRedirects(self.client.get(f"{url}add/"), url)

    def test_a_site_without_a_primary_domain_gets_one(self):
        # Django's admin adds domains that are not primary.
        self.client.post("/studio/sites/cleo/settings/domains/add/", {"host": "new.example"})
        self.assertEqual(self.hosts(self.foreign), [("new.example", True), ("cleo.example", False)])

    def test_simultaneous_changes_wait_for_each_other(self):
        for path in ("add/", f"{self.other.pk}/primary/", f"{self.primary.pk}/delete/"):
            with self.subTest(path=path), CaptureQueriesContext(connection) as queries:
                self.client.post(
                    f"/studio/sites/bob/settings/domains/{path}", {"host": "new.example"}
                )
            self.assertIn("FOR UPDATE", " ".join(query["sql"] for query in queries))

    def test_a_domain_taken_at_the_same_moment_is_refused(self):
        with mock.patch.object(Domain, "save", side_effect=IntegrityError):
            response = self.client.post(
                "/studio/sites/bob/settings/domains/add/", {"host": "new.example"}
            )
        self.assertContains(response, "already belongs")

    def test_another_domain_becomes_the_primary_one(self):
        self.client.post(f"/studio/sites/bob/settings/domains/{self.other.pk}/primary/")
        self.assertEqual(self.hosts(), [("www.bob.example", True), ("bob.example", False)])

    def test_the_primary_domain_goes_last(self):
        # Without it, the site would answer on every remaining domain.
        self.client.post(f"/studio/sites/bob/settings/domains/{self.primary.pk}/delete/")
        self.assertEqual(len(self.hosts()), 2)
        self.client.post(f"/studio/sites/bob/settings/domains/{self.other.pk}/delete/")
        self.client.post(f"/studio/sites/bob/settings/domains/{self.primary.pk}/delete/")
        self.assertEqual(self.hosts(), [])

    def test_the_domain_of_another_site_is_out_of_reach(self):
        for action in ("primary", "delete"):
            url = f"/studio/sites/bob/settings/domains/{self.foreign_domain.pk}/{action}/"
            self.assertEqual(self.client.post(url).status_code, 404)
        self.assertEqual(self.hosts(self.foreign), [("cleo.example", False)])

    def test_changes_need_a_post(self):
        for path in (f"{self.other.pk}/primary/", f"{self.other.pk}/delete/"):
            with self.subTest(path=path):
                response = self.client.get(f"/studio/sites/bob/settings/domains/{path}")
                self.assertEqual(response.status_code, 405)


class DeleteSiteTest(SiteCase):
    url = "/studio/sites/bob/delete/"

    def test_the_name_confirms_the_deletion(self):
        for name in ("", "bob", "Cleo"):
            with self.subTest(name=name):
                self.assertEqual(self.client.post(self.url, {"name": name}).status_code, 200)

        self.assertTrue(Site.objects.filter(slug="bob").exists())

        self.client.get("/studio/sites/bob/")
        response = self.client.post(self.url, {"name": "Bob"}, follow=True)

        self.assertRedirects(response, "/studio/sites/cleo/")
        self.assertFalse(Domain.objects.filter(host="bob.example").exists())
        self.assertFalse(Membership.objects.exists())

    def test_the_last_deletion_is_reported_at_once(self):
        self.foreign.delete()
        response = self.client.post(self.url, {"name": "Bob"}, follow=True)
        self.assertContains(response, "The site “Bob” is deleted.")

    def test_the_name_counts_as_the_page_shows_it(self):
        # HTML shows several spaces as one.
        Site.objects.filter(pk=self.site.pk).update(name="Bob  Notes")
        self.assertRedirects(
            self.client.post(self.url, {"name": "Bob Notes"}), "/studio/", 302, 302
        )

    def test_a_deletion_needs_a_recent_passkey(self):
        later = timezone.now() + timedelta(days=1)
        with mock.patch("django.utils.timezone.now", return_value=later):
            for response in (
                self.client.get(self.url),
                self.client.post(self.url, {"name": "Bob"}),
            ):
                self.assertRedirects(
                    response,
                    f"{reverse('ithibati:confirm')}?next={self.url}",
                    fetch_redirect_response=False,
                )

        self.assertTrue(Site.objects.filter(slug="bob").exists())


class AccountPagesTest(SiteCase):
    def test_they_lead_back_to_the_last_site(self):
        sign_in_confirmed(self.client, self.members["admin"])
        self.client.get("/studio/sites/bob/")

        for name in ("passkeys", "recovery_codes"):
            with self.subTest(name=name):
                page = self.client.get(reverse(f"ithibati:{name}"))
                self.assertContains(page, 'href="/studio/sites/bob/settings/"')
                self.assertContains(page, "<h1", count=1)
                self.assertNotContains(page, "Cleo")

    def test_an_account_without_a_site_opens_them_too(self):
        sign_in_confirmed(self.client, baker.make(User))
        page = self.client.get(reverse("ithibati:passkeys"))
        self.assertContains(page, "Passkeys")
        self.assertNotContains(page, "/studio/sites/")
