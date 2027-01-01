# SPDX-License-Identifier: AGPL-3.0-or-later
"""Each site has a theme of its own. A theme that fails does not take the blog down."""

import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock
from urllib.parse import urlsplit

from django.urls import reverse
from model_bakery import baker

from chapisho import theme
from chapisho.models import Membership, Page, User
from chapisho.page_files import list_paths
from tests.test_blog import BlogCase

SETTINGS = "/studio/sites/ada/settings/look/"


class SiteThemeCase(BlogCase):
    def setUp(self):
        self.admin = baker.make(User)
        self.membership = baker.make(Membership, user=self.admin, site=self.site, role="admin")
        self.client.force_login(self.admin)

    def choose(self, name: str):
        return self.client.post(reverse("choose_theme", args=["ada", name]))

    def preview(self, name: str) -> str:
        response = self.client.get(reverse("preview_theme", args=["ada", name]))
        self.assertEqual(response.status_code, 302)
        return urlsplit(response["Location"]).path

    def broken(self, source: str = "{{ 1 | divided_by: 0 }}") -> Path:
        """Installs the theme "broken", whose timeline holds `source`."""

        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        themes = Path(directory.name)
        for name in ("default", "broken"):
            shutil.copytree(theme.THEMES / "default", themes / name)
        (themes / "broken/templates/timeline.liquid").write_text(source)

        patch = mock.patch.object(theme, "THEMES", themes)
        patch.start()
        self.addCleanup(patch.stop)
        return themes / "broken"


class PostsPerPageTest(SiteThemeCase):
    """A theme may declare how many posts a page of the timeline shows."""

    def declare(self, declared: str) -> None:
        folder = self.broken("{{ posts.size }} on this page")
        (folder / "theme.json").write_text(declared)
        for number in range(5):
            self.published(draft__title=f"Post {number}").set_tags(["Sea"])
        self.choose("broken")

    def test_every_timeline_has_this_number(self):
        self.declare('{"posts_per_page": 3}')

        for path in ("/", "/tag/sea/"):
            with self.subTest(path):
                self.assertContains(self.get(path), "3 on this page")
                self.assertContains(self.get(f"{path}page/2/"), "2 on this page")
                self.assertEqual(self.get(f"{path}page/3/").status_code, 404)

    def test_the_finished_pages_have_the_same_number(self):
        self.declare('{"posts_per_page": 3}')
        self.site.refresh_from_db()

        paths = list_paths(self.site, 5, 0, has_start_page=False)

        self.assertIn("/page/2/", paths)
        self.assertIn("/tag/sea/page/2/", paths)
        self.assertNotIn("/page/3/", paths)

    def test_a_preview_has_it_too(self):
        self.declare('{"posts_per_page": 3}')
        self.choose("default")

        self.assertContains(self.get(self.preview("broken")), "3 on this page")

    def test_a_theme_without_it_shows_ten(self):
        self.declare("{}")

        self.assertContains(self.get(), "5 on this page")

    def test_a_faulty_number_does_not_take_the_blog_down(self):
        for number in ("0", "51", "true", '"3"', "2.5"):
            with self.subTest(number), self.assertLogs("chapisho", "ERROR"):
                self.declare(f'{{"posts_per_page": {number}}}')
                self.assertContains(self.get(), "/themes/default/tailwind")


class ChoiceTest(SiteThemeCase):
    def test_an_admin_chooses_a_theme_for_one_site(self):
        self.assertContains(self.get(), "/themes/default/tailwind")
        self.assertRedirects(self.choose("plain"), SETTINGS)
        self.assertContains(self.get(), "/themes/plain/theme")
        self.assertContains(self.get(host="bob.example"), "/themes/default/tailwind")

    def test_only_an_installed_theme(self):
        self.assertEqual(self.choose("nothing").status_code, 404)
        self.site.refresh_from_db()
        self.assertEqual(self.site.theme, "default")

    def test_others_may_not(self):
        self.membership.role = "editor"
        self.membership.save()
        self.assertEqual(self.choose("plain").status_code, 403)
        response = self.client.get(reverse("preview_theme", args=["ada", "plain"]))
        self.assertEqual(response.status_code, 403)

    def test_every_theme_shows_every_page(self):
        post = self.published()
        post.set_tags(["Sea"])
        self.published(Page, draft__title="About", slug="about")
        self.published(draft__title="", slug="", kind="note", text="A note")
        paths = {
            "/": "A note",
            f"/{post.address}/": "Sea",
            "/about/": "About",
            "/archive/": "Hello",
            "/photos/": "Nothing here yet.",
            "/search/?q=hello": "Hello",
            "/tag/sea/": "Hello",
            "/nothing/": "not found",
        }
        for name in theme.names():
            self.choose(name)
            for path, text in paths.items():
                with self.subTest(theme=name, path=path):
                    response = self.get(path)
                    self.assertContains(response, text, status_code=response.status_code)
                    self.assertContains(
                        response, f"/themes/{name}/", status_code=response.status_code
                    )
                    self.assertContains(response, "/feed.xml", status_code=response.status_code)
        self.site.refresh_from_db()
        self.assertEqual(self.site.theme_error, "")


class PreviewTest(SiteThemeCase):
    def test_a_theme_can_be_seen_before_it_is_chosen(self):
        self.published(draft__title="Beach")
        path = self.preview("plain")
        # The blog's domain knows no session of the studio.
        self.client.logout()
        response = self.get(path)
        for text in ("Beach", "/themes/plain/theme", "Preview"):
            self.assertContains(response, text)
        self.assertNotContains(response, "og:")
        self.assertEqual(response["X-Robots-Tag"], "noindex, nofollow")
        self.assertIn("no-store", response["Cache-Control"])
        self.assertContains(self.get(), "/themes/default/tailwind")

    def test_the_link_ends_with_the_rights_of_its_creator(self):
        path = self.preview("plain")
        self.assertEqual(self.get(path, host="bob.example").status_code, 404)
        self.assertEqual(self.get(path[:-2] + "/").status_code, 404)
        self.membership.role = "editor"
        self.membership.save()
        self.assertEqual(self.get(path).status_code, 404)

    def test_an_unknown_theme_has_no_preview(self):
        response = self.client.get(reverse("preview_theme", args=["ada", "nothing"]))
        self.assertEqual(response.status_code, 404)

    def test_a_faulty_theme_says_so_and_changes_nothing(self):
        self.broken()
        path = self.preview("broken")
        with self.assertLogs("chapisho.blog", "ERROR"):
            response = self.get(path)
        self.assertContains(response, "This theme does not work")
        self.site.refresh_from_db()
        self.assertEqual((self.site.theme, self.site.theme_error), ("default", ""))


class FailureTest(SiteThemeCase):
    def test_the_default_theme_takes_over(self):
        self.published(draft__title="Beach")
        for source in (
            "{% nonsense %}",
            "{% non\x00sense %}",
            "{% render 'missing' %}",
            "{{ 1 | divided_by: 0 }}",
            "{{ 'minutes' | t: count: 'many' }}",
            "{% for a in (1..9999999) %}x{% endfor %}",
        ):
            with self.subTest(source=source):
                self.broken(source)
                self.choose("broken")
                with self.assertLogs("chapisho.blog", "ERROR"):
                    response = self.get()
                self.assertContains(response, "Beach")
                self.assertContains(response, "/themes/default/tailwind")
                self.site.refresh_from_db()
                self.assertTrue(self.site.theme_error.startswith("timeline: "))

    def test_the_admin_sees_the_error_until_the_theme_is_chosen_again(self):
        # It fails while it runs, so its template is already parsed.
        folder = self.broken("{% render 'nonsense' %}")
        self.choose("broken")
        self.assertNotContains(self.client.get(SETTINGS), "nonsense")
        with self.assertLogs("chapisho.blog", "ERROR"):
            self.get()
        self.assertContains(self.client.get(SETTINGS), "nonsense")

        (folder / "templates/timeline.liquid").write_text("fixed")
        self.choose("broken")
        self.assertNotContains(self.client.get(SETTINGS), "nonsense")
        self.assertContains(self.get(), "fixed")

    def test_a_theme_that_is_gone_or_unreadable(self):
        folder = self.broken()
        self.choose("broken")
        for damage in (
            lambda: (folder / "locales/en.json").write_text("{"),
            lambda: shutil.rmtree(folder),
        ):
            damage()
            with self.assertLogs("chapisho.blog", "ERROR"):
                self.assertEqual(self.get().status_code, 200)
            self.assertEqual(self.client.get(SETTINGS).status_code, 200)

    def test_a_folder_that_no_address_can_name_is_no_theme(self):
        folder = self.broken()
        for name in ("minimal-1.0", "plain copy", "größe", "x" * 51):
            shutil.copytree(folder, folder.parent / name)
        self.assertEqual(theme.names(), ["default", "broken"])
        self.assertEqual(self.client.get(SETTINGS).status_code, 200)

    def test_a_failure_of_the_default_theme_is_not_hidden(self):
        with mock.patch.object(theme.Theme, "render", side_effect=ValueError):
            with self.assertRaises(ValueError):
                self.get()
