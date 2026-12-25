# SPDX-License-Identifier: AGPL-3.0-or-later
from django.conf import settings
from django.test import SimpleTestCase, TestCase, override_settings

from chapisho.models import Domain, Site


class HostCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.site = Site.objects.create(name="Ada's Notes", slug="ada", language="sw")
        Domain.objects.create(site=cls.site, host="ada.example", is_primary=True)
        Domain.objects.create(site=cls.site, host="www.ada.example")

        other = Site.objects.create(name="Grace's Log", slug="grace")
        Domain.objects.create(site=other, host="grace.example", is_primary=True)

    def get(self, path="/", host="ada.example", **kwargs):
        return self.client.get(path, headers={"host": host}, **kwargs)


@override_settings(SITE_URL="https://studio.example")
class HostRoutingTest(HostCase):
    def test_each_primary_domain_serves_its_blog(self):
        self.assertContains(self.get(), "Ada&#x27;s Notes")
        self.assertContains(self.get(), 'lang="sw"')
        self.assertContains(self.get(host="grace.example"), "Grace&#x27;s Log")

    def test_the_spelling_and_the_port_of_the_host_do_not_matter(self):
        for host in ("ADA.example", "ada.example.", "ada.example:8000"):
            with self.subTest(host=host):
                self.assertContains(self.get(host=host), "Ada&#x27;s Notes")

    def test_the_studio_answers_on_its_own_domain_only(self):
        self.assertEqual(self.get("/login/", host="studio.example").status_code, 200)
        for path in ("/login/", "/admin/", "/invite/", "/account/passkeys/", "/events/"):
            with self.subTest(path=path):
                self.assertEqual(self.get(path).status_code, 404)

    def test_a_blogs_template_sees_plain_values_only(self):
        # Uploaded themes render these pages. A request or a model would open the database to them.
        # The first context is the page's own; tags such as tailwind_css add theirs.
        context = self.get().context[0].flatten()
        self.assertEqual(context["site"], {"name": "Ada's Notes", "language": "sw"})
        self.assertLessEqual(set(context), {"site", "True", "False", "None"})

    def test_development_leads_from_the_loopback_to_the_studio(self):
        # runserver may print its address as 127.0.0.1, where no passkey works.
        with self.settings(DEBUG=True, SITE_URL="http://localhost:8000"):
            for host in ("127.0.0.1:8000", "[::1]:8000"):
                with self.subTest(host=host):
                    response = self.get("/login/?next=/", host=host)
                    self.assertEqual(response.status_code, 302)
                    self.assertEqual(response["Location"], "http://localhost:8000/login/?next=/")

    def test_a_blog_sets_no_cookies(self):
        self.assertFalse(self.get().cookies)

    def test_an_unknown_host_gets_nothing(self):
        for host in ("unknown.example", "studio.example.evil.example", "127.0.0.1:8000"):
            for path in ("/", "/login/", "/admin/"):
                with self.subTest(host=host, path=path):
                    self.assertEqual(self.get(path, host=host).status_code, 404)

    def test_a_malformed_host_is_refused(self):
        self.assertEqual(self.get(host="ada.example/evil").status_code, 400)

    def test_a_new_domain_works_at_once(self):
        self.assertEqual(self.get(host="new.example").status_code, 404)
        Domain.objects.create(site=self.site, host="new.example")
        self.assertEqual(self.get(host="new.example").status_code, 308)

    def test_the_studio_needs_no_query_for_its_host(self):
        with self.assertNumQueries(0):
            self.get("/login/", host="studio.example")

    @override_settings(SECURE_SSL_REDIRECT=True)
    def test_an_unknown_host_is_no_target_of_the_https_redirect(self):
        self.assertEqual(self.get(host="evil.example").status_code, 404)
        response = self.get("/post/?a=1")
        self.assertRedirects(
            response, "https://ada.example/post/?a=1", 301, fetch_redirect_response=False
        )


@override_settings(SITE_URL="https://studio.example")
class PrimaryDomainTest(HostCase):
    def test_other_domains_redirect_to_the_primary_one(self):
        response = self.get("/post/?a=1", host="www.ada.example:8000")
        # 308 keeps the method, which a webmention sent to an old address needs.
        self.assertEqual(response.status_code, 308)
        self.assertEqual(response["Location"], "http://ada.example:8000/post/?a=1")

    def test_browsers_forget_the_redirect_soon(self):
        # A permanently cached one would loop once the two domains trade places.
        self.assertEqual(self.get(host="www.ada.example")["Cache-Control"], "max-age=3600")

    def test_a_path_cannot_change_the_target(self):
        response = self.get("//evil.example/", host="www.ada.example")
        self.assertTrue(response["Location"].startswith("http://ada.example/"))

    @override_settings(SECURE_SSL_REDIRECT=True)
    def test_one_redirect_leads_to_https(self):
        response = self.get(host="www.ada.example")
        self.assertEqual(response["Location"], "https://ada.example/")

    def test_a_site_without_a_primary_domain_answers_on_each(self):
        Domain.objects.update(is_primary=False)
        self.assertEqual(self.get(host="www.ada.example").status_code, 200)


@override_settings(SITE_URL="https://studio.example")
class CertificateTest(HostCase):
    """Caddy asks before it requests a certificate, under its own name for the app's container."""

    def ask(self, domain: str, **kwargs):
        return self.get(f"/tls/ask?domain={domain}", host="web:8000", **kwargs)

    def test_known_domains_get_a_certificate(self):
        for domain in ("studio.example", "ada.example", "www.ada.example", "ADA.example"):
            with self.subTest(domain=domain):
                self.assertEqual(self.ask(domain).status_code, 200)

    def test_other_domains_get_none(self):
        for domain in ("evil.example", "x.ada.example", "", "%00", "192.0.2.10"):
            with self.subTest(domain=domain):
                self.assertEqual(self.ask(domain).status_code, 404)
        self.assertEqual(self.get("/tls/ask", host="web:8000").status_code, 404)

    @override_settings(SECURE_SSL_REDIRECT=True)
    def test_caddy_asks_over_plain_http(self):
        response = self.ask("ada.example")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Cache-Control"], "no-store")


class MiddlewareOrderTest(SimpleTestCase):
    def test_only_the_health_paths_precede_the_host_check(self):
        # ALLOWED_HOSTS admits every host, so nothing else may trust one before this check.
        self.assertEqual(settings.ALLOWED_HOSTS[0], "*")
        self.assertEqual(
            settings.MIDDLEWARE[:2],
            ["chapisho.health.HealthMiddleware", "chapisho.middleware.HostMiddleware"],
        )
