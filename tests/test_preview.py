# SPDX-License-Identifier: AGPL-3.0-or-later
from unittest import mock
from urllib.parse import urlsplit

from django.core import signing
from django.utils import timezone
from model_bakery import baker

from chapisho import preview
from chapisho.models import Domain, Image, Membership, Page, User
from tests.test_writing import Role, WritingCase, written


class PreviewTest(WritingCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        for site, host in ((cls.site, "ada.example"), (cls.other_site, "bob.example")):
            Domain.objects.create(site=site, host=host, is_primary=True)

    def read(self, url: str, host: str = "ada.example"):
        # A reader of the blog has no session of the studio.
        return self.client_class().get(urlsplit(url).path, headers={"host": host})

    def link(self, entry) -> str:
        response = self.client.get(self.url("preview", entry))
        self.assertEqual(response.status_code, 302)
        return response["Location"]

    def test_a_preview_offers_nothing_to_share(self):
        self.sign_in(Role.EDITOR)
        entry = self.entry(draft__title="Secret", draft__content=written("Text"))
        response = self.read(self.link(entry))
        self.assertContains(response, "Secret")
        for part in ("og:", 'rel="canonical"'):
            self.assertNotContains(response, part)

    def test_the_link_shows_the_working_copy_without_a_login(self):
        post = self.entry(
            author=self.sign_in(Role.AUTHOR), slug="hello", draft__content=written("former")
        )
        post.publish(timezone.now())
        link = self.link(post)
        self.assertEqual(urlsplit(link).hostname, "ada.example")
        self.save(post, title="<New>", content=written("newer"))

        response = self.read(link)
        self.assertContains(response, "&lt;New&gt;</h1>")
        self.assertContains(response, "newer")
        self.assertNotContains(response, "former")

    def test_nobody_stores_or_indexes_it(self):
        response = self.read(self.link(self.entry(author=self.sign_in(Role.AUTHOR))))
        self.assertIn("no-store", response["Cache-Control"])
        self.assertIn("noindex", response["X-Robots-Tag"])
        self.assertNotIn("Set-Cookie", response)

    def test_the_link_expires(self):
        link = self.link(self.entry(author=self.sign_in(Role.AUTHOR)))
        now = timezone.now().timestamp()
        week = preview.LIFETIME.total_seconds()
        for later, status in ((week - 60, 200), (week + 60, 404)):
            with (
                self.subTest(later=later),
                mock.patch("django.core.signing.time.time", return_value=now + later),
            ):
                self.assertEqual(self.read(link).status_code, status)

    def test_the_link_ends_with_the_rights_of_its_creator(self):
        contributor = self.sign_in(Role.CONTRIBUTOR)
        post = self.entry(author=contributor, slug="hello", draft__content=written("Text"))
        link = self.link(post)
        self.assertEqual(self.read(link).status_code, 200)

        # An editor's changes to the published post are none of the contributor's.
        post.publish(timezone.now())
        self.assertEqual(self.read(link).status_code, 404)

        editor = self.sign_in(Role.EDITOR)
        link = self.link(post)
        self.assertEqual(self.read(link).status_code, 200)
        User.objects.filter(pk=editor.pk).update(is_active=False)
        self.assertEqual(self.read(link).status_code, 404)
        User.objects.filter(pk=editor.pk).update(is_active=True)
        Membership.objects.filter(user=editor).delete()
        self.assertEqual(self.read(link).status_code, 404)

    def test_a_link_opens_nothing_else(self):
        post = self.entry(author=self.sign_in(Role.AUTHOR))
        link = self.link(post)
        self.assertEqual(self.read(link, "bob.example").status_code, 404)
        self.assertEqual(self.read(link[:-3] + "/").status_code, 404)
        # Another signature of this installation.
        other = signing.dumps(["post", post.pk], salt="other")
        self.assertEqual(self.read(f"/preview/{other}/").status_code, 404)

        post.delete()
        self.assertEqual(self.read(link).status_code, 404)

    def test_pages_have_one_too(self):
        self.sign_in(Role.EDITOR)
        page = self.entry(Page, draft__content=written("About"))
        self.assertContains(self.read(self.link(page)), "About")

    def test_images_are_shown(self):
        image = baker.make(Image, site=self.site, file="images/x.jpg", width=4, height=3)
        block = {"type": "image", "image": image.pk}
        content = {"root": {"type": "root", "children": [block]}}
        post = self.entry(author=self.sign_in(Role.AUTHOR), draft__content=content)
        self.assertContains(self.read(self.link(post)), 'src="/media/images/x.jpg"')

    def test_the_page_speaks_the_language_of_the_site(self):
        self.site.language = "de"
        self.site.save()
        response = self.read(self.link(self.entry(author=self.sign_in(Role.AUTHOR))))
        self.assertContains(response, "Vorschau")

    def test_only_those_who_may_edit_create_a_link(self):
        post = self.entry()
        for role, status in ((Role.CONTRIBUTOR, 404), (Role.AUTHOR, 404), (Role.EDITOR, 302)):
            with self.subTest(role):
                self.sign_in(role)
                self.assertEqual(self.client.get(self.url("preview", post)).status_code, status)

        # Contributors may see their published posts, but no longer edit them.
        published = self.entry(author=self.sign_in(Role.CONTRIBUTOR), slug="hello")
        published.publish(timezone.now())
        response = self.client.get(self.url("preview", published))
        self.assertEqual(response.status_code, 403)

    def test_a_site_without_a_domain_has_no_preview(self):
        post = self.entry(author=self.sign_in(Role.AUTHOR))
        self.assertContains(self.client.get(self.url("edit", post)), self.url("preview", post))
        Domain.objects.all().delete()
        self.assertEqual(self.client.get(self.url("preview", post)).status_code, 404)
        self.assertNotContains(self.client.get(self.url("edit", post)), self.url("preview", post))
