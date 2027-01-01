# SPDX-License-Identifier: AGPL-3.0-or-later
"""Finished pages of a blog, kept for a minute, and dropped with each change that readers see."""

from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest import mock

from django.core.cache import cache
from django.db import connection
from django.test import SimpleTestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from model_bakery import baker

from chapisho import images, page_cache
from chapisho.models import (
    Domain,
    Link,
    MastodonAccount,
    Membership,
    Mention,
    Page,
    Post,
    ProfileLink,
    Series,
    Site,
    Tag,
    User,
)
from tests.test_media import showing
from tests.test_writing import Role, WritingCase, written
from tests.utils import image_file, stored_image

HOST = "ada.example"
READER = "Mozilla/5.0 (X11; Linux x86_64) Firefox/140.0"


@override_settings(PAGE_CACHE_SECONDS=60)
class PageCacheCase(WritingCase):
    def setUp(self):
        cache.clear()
        Domain.objects.create(site=self.site, host=HOST, is_primary=True)
        self.post = self.published(slug="fog", author=self.people[Role.ADMIN])
        self.sign_in(Role.ADMIN)

    def published(self, model: Any = Post, **fields: Any) -> Any:
        entry = self.entry(model, **{"draft__content": written("Tea")} | fields)
        entry.publish(timezone.now())
        return entry

    def get(self, path: str, **headers: str):
        # A client of its own, since the studio's session does not exist on the blog.
        headers = {"host": HOST, "user-agent": READER} | headers
        return self.client_class().get(path, headers=headers)

    def is_cached(self, path: str, **headers: str) -> bool:
        """Whether nothing but the site and the page is read from the database."""

        with CaptureQueriesContext(connection) as queries:
            response = self.get(path, **headers)
        return response.status_code == 200 and len(queries) == 2

    def studio(self, view: str, *args: Any, **data: Any):
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(reverse(view, args=["ada", *args]), data)
        self.assertEqual(response.status_code, 302, response.content.decode()[:2000])
        return response


class KeptTest(PageCacheCase):
    def test_a_second_reader_gets_the_same_page(self):
        Site.objects.filter(pk=self.site.pk).update(ai_bots=Site.AIBots.SUPPORT)
        address = self.post.address
        for path in (
            "/",
            f"/{address}/",
            f"/{address}.md",
            "/feed.json",
            "/feed.xml",
            "/sitemap.xml",
        ):
            with self.subTest(path=path):
                first = self.get(path)
                self.assertEqual(first.status_code, 200)
                self.assertTrue(self.is_cached(path))
                # Links often carry a query, which no page of a blog reads.
                self.assertTrue(self.is_cached(f"{path}?utm_source=a"))
                second = self.get(path)
                self.assertEqual(second.content, first.content)
                self.assertEqual(second.headers, first.headers)

    def test_a_browser_asks_each_time_and_loads_nothing_twice(self):
        for seconds in (60, 0):
            with self.subTest(seconds), self.settings(PAGE_CACHE_SECONDS=seconds):
                page = self.get("/")
                self.assertEqual(page["Cache-Control"], "no-cache")
                again = self.get("/", **{"if-none-match": page["ETag"]})
                self.assertEqual((again.status_code, again.content), (304, b""))
                self.assertEqual(self.get("/").status_code, 200)

    def test_what_is_never_kept(self):
        hidden = self.published(slug="hidden", is_unlisted=True, secret="k" * 16, password="x")
        draft = self.entry(slug="draft", draft__content=written("a"))
        paths = {
            f"/{hidden.address}/": 200,
            "/nothing/": 404,
            "/page/1/": 301,
            self.client.get(self.url("preview", draft))["Location"].partition(HOST)[2]: 200,
        }
        for path, status in paths.items():
            with self.subTest(path=path):
                found = self.get(path)
                self.assertEqual(found.status_code, status)
                self.assertFalse(self.is_cached(path))

        self.assertEqual(self.get("/").status_code, 200)
        Site.objects.filter(pk=self.site.pk).update(password="x")
        self.assertNotContains(self.get("/"), "Tea")

    def test_no_reader_gets_the_page_of_another_address(self):
        self.get("/", host=f"{HOST}:81")
        self.assertNotContains(self.get("/"), ":81")

        self.get("/")
        with self.settings(SECURE_SSL_REDIRECT=True):
            secure = self.client_class().get("/", headers={"host": HOST}, secure=True)
            self.assertContains(secure, f"https://{HOST}/")

    def test_ai_bots_get_what_the_site_chose(self):
        path = f"/{self.post.address}/"
        bot = {"user-agent": "GPTBot/1.2"}
        for choice, status, kind in (
            (Site.AIBots.IGNORE, 200, "text/html"),
            (Site.AIBots.BLOCK, 403, "text/plain"),
            (Site.AIBots.SUPPORT, 200, "text/markdown"),
        ):
            Site.objects.filter(pk=self.site.pk).update(ai_bots=choice)
            cache.clear()
            # Each of them may come first.
            for _attempt in range(2):
                with self.subTest(choice):
                    self.assertTrue(self.get(path)["Content-Type"].startswith("text/html"))
                    found = self.get(path, **bot)
                    self.assertEqual(found.status_code, status)
                    self.assertTrue(found["Content-Type"].startswith(kind))

    def test_a_planned_post_appears_after_a_minute(self):
        now = timezone.now()
        planned = self.entry(draft__title="Later", slug="later", draft__content=written("a"))
        planned.publish(now + timedelta(seconds=30))
        self.assertNotContains(self.get("/"), "Later")
        later = now + timedelta(seconds=61)
        with (
            mock.patch("django.utils.timezone.now", return_value=later),
            mock.patch("django.core.cache.backends.db.tz_now", return_value=later),
        ):
            self.assertContains(self.get("/"), "Later")

    def test_a_new_release_shows_its_own_pages(self):
        self.get("/")
        self.assertTrue(self.is_cached("/"))
        with mock.patch("chapisho.page_cache.release", return_value="2"):
            self.assertFalse(self.is_cached("/"))


class DroppedTest(PageCacheCase):
    def assert_dropped(self, *paths: str) -> None:
        for path in paths:
            self.assertFalse(self.is_cached(path), path)

    def fill(self, *paths: str) -> None:
        for path in paths:
            self.get(path)
            self.assertTrue(self.is_cached(path), path)

    def test_a_post_drops_its_own_page_and_all_lists(self):
        Site.objects.filter(pk=self.site.pk).update(ai_bots=Site.AIBots.SUPPORT)
        other = self.published(draft__title="Other", slug="other")
        self.post.set_tags(["Sea"])
        lists = ["/", "/archive/", "/tag/sea/", "/feed.json", "/sitemap.xml", "/llms.txt"]
        own = [f"/{self.post.address}/", f"/{self.post.address}.md"]
        kept = [f"/{other.address}/", f"/{other.address}.md"]
        self.fill(*lists, *own, *kept)
        with self.captureOnCommitCallbacks(execute=True):
            self.post.draft.title = "Rain"
            self.post.draft.save()
            self.post.publish()
        for path in kept:
            self.assertTrue(self.is_cached(path), path)
        self.assert_dropped(*lists, *own)

    def test_a_new_address_drops_the_page_at_the_old_one(self):
        old = f"/{self.post.address}/"
        self.fill(old)
        with self.captureOnCommitCallbacks(execute=True):
            self.post.take_address("rain")
            self.post.save()
        self.assertRedirects(
            self.get(old), f"/{self.post.address}/", 301, fetch_redirect_response=False
        )

        new = f"/{self.post.address}/"
        self.fill(new)
        with self.captureOnCommitCallbacks(execute=True):
            self.post.set_unlisted(is_unlisted=True)
            self.post.save()
        self.assertEqual(self.get(new).status_code, 404)

    def test_a_page_drops_the_whole_site(self):
        # Its title may stand in the menu of every page.
        url = f"/{self.post.address}/"
        page = self.published(Page, draft__title="About", slug="about")
        self.fill("/", url)
        page.save()
        self.assert_dropped("/", url)

    def test_new_details_in_the_draft_drop_nothing(self):
        paths = ["/", f"/{self.post.address}/"]
        self.fill(*paths)
        with self.captureOnCommitCallbacks(execute=True):
            self.change(self.post, "save", tags="Sea", share_title="x", visibility="unlisted")
        self.post.refresh_from_db()
        self.assertEqual(self.post.draft.share_title, "x")
        self.assertTrue(self.post.secret)
        for path in paths:
            self.assertTrue(self.is_cached(path), path)

    def test_what_readers_never_saw_drops_nothing(self):
        series = Series.objects.create(site=self.site, name="Trip", slug="trip")
        Post.objects.filter(pk=self.post.pk).update(series=series)
        draft = self.entry(slug="", series=series)
        page = self.entry(Page, slug="")
        author = self.people[Role.ADMIN]
        steps: list[Any] = [
            lambda: self.client.post(reverse("new_page", args=["ada"])),
            lambda: self.change(draft, "save", tags="Sea", series=series.pk),
            lambda: self.change(draft, "save", series="new", new_series="Other trip"),
            lambda: self.change(page, "submit"),
            lambda: stored_image(self.site, author, image_file()),
            lambda: self.studio("change_pages", action="trash", selected=[page.pk]),
            lambda: self.studio("change_trash", action="restore", selected=[f"page-{page.pk}"]),
            lambda: self.change(page, "trash"),
            lambda: self.studio("change_trash", action="delete", selected=[f"page-{page.pk}"]),
            lambda: self.studio("change_posts", action="trash", selected=[draft.pk]),
        ]
        paths = ["/", f"/{self.post.address}/", "/series/trip/"]
        for number, step in enumerate(steps):
            with self.subTest(number):
                self.fill(*paths)
                with self.captureOnCommitCallbacks(execute=True):
                    step()
                for path in paths:
                    self.assertTrue(self.is_cached(path), path)
        # Nobody has published the new one.
        self.assertEqual(Series.objects.count(), 1)

    def test_what_readers_saw_once_drops_the_lists(self):
        for action, status in (("draft", 404), ("publish", 200)):
            with self.subTest(action):
                self.fill("/")
                self.change(self.post, action)
                self.assert_dropped("/")
                self.assertEqual(self.get(f"/{self.post.address}/").status_code, status)

    def test_a_part_that_leaves_its_series_drops_the_others(self):
        series = Series.objects.create(site=self.site, name="Trip", slug="trip")
        other = self.published(draft__title="Other", slug="other", series=series)
        Post.objects.filter(pk=self.post.pk).update(series=series)
        url = f"/{other.address}/"
        self.fill(url)
        self.change(self.post, "publish", series="")
        self.assert_dropped(url)

    def test_a_mention_of_the_start_page(self):
        page = self.published(Page, draft__title="About", slug="about")
        Site.objects.filter(pk=self.site.pk).update(start_page=page)
        source = "https://eve.example/a/"
        found = Mention.objects.create(
            site=self.site,
            page=page,
            source=source,
            url=source,
            host="eve.example",
            text="Ahoy",
            status="waiting",
        )
        self.fill("/", "/blog/")
        self.studio("change_mention", found.pk, action="show")
        self.assertContains(self.get("/"), "Ahoy")
        self.assertTrue(self.is_cached("/blog/"))

    def test_the_buttons_of_the_editor(self):
        url = f"/{self.post.address}/"
        self.fill("/", url)
        self.save(self.post, title="Rain", content=written("New"))
        # Readers do not see the draft.
        self.assertTrue(self.is_cached("/"))

        self.change(self.post, "publish", tags="Sea")
        self.assertContains(self.get("/"), "Rain")
        self.assertContains(self.get(url), "New")
        self.assertContains(self.get("/"), "Sea")

    def change(self, entry: Any, action: str, **details: Any) -> None:
        """Press a button in the panel of the editor."""

        entry.refresh_from_db()
        data = {"slug": entry.slug, "revision": entry.draft.revision, "action": action}
        data |= details
        if action == "save":
            with self.captureOnCommitCallbacks(execute=True):
                response = self.save_details(entry, slug=entry.slug, **details)
            self.assertEqual(response.status_code, 200)
            entry.refresh_from_db()
            return

        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(self.url("change", entry), data)
        self.assertEqual(response.status_code, 302, response.content.decode()[-3000:])

        entry.refresh_from_db()

    def test_the_trash(self):
        pk = self.post.pk
        steps = [
            ("change_posts", "trash", pk, 404),
            ("change_trash", "restore", f"post-{pk}", 200),
        ]
        for view, action, key, status in steps:
            with self.subTest(action):
                self.get("/")
                self.studio(view, action=action, selected=[key])
                self.assertEqual("Hello" in self.get("/").text, status == 200)
                self.assertEqual(self.get(f"/{self.post.address}/").status_code, status)

    def test_what_every_page_shows(self):
        page = self.published(Page, draft__title="About", slug="about")
        settings_of_site = {"name": "Boats", "language": "en", "time_zone": "UTC"}
        first, second = (
            Link.objects.create(site=self.site, place="menu", title=t, url=f"/{t}", position=n)
            for n, t in enumerate("ab")
        )
        steps = [
            lambda: self.studio("site_settings", **settings_of_site),
            lambda: self.studio("change_theme_settings", "default", **{"theme-accent": "#0f766e"}),
            lambda: self.studio("choose_theme", "plain"),
            lambda: self.studio("change_authors", shows_authors="on"),
            lambda: self.studio("change_start_page", start_page=page.pk),
            lambda: self.studio("add_link", "menu", **{"menu-page": page.pk}),
            lambda: self.studio("move_link", first.pk, direction="down"),
            lambda: self.studio("delete_link", second.pk),
            lambda: self.studio("change_icon", icon=image_file((200, 200))),
            lambda: self.studio("remove_icon"),
            lambda: MastodonAccount.objects.create(site=self.site, server="a.example"),
            lambda: MastodonAccount.objects.get(site=self.site).delete(),
        ]
        for number, step in enumerate(steps):
            with self.subTest(number):
                self.fill("/")
                step()
                self.assert_dropped("/")

    def test_who_belongs_to_the_team(self):
        person = baker.make(User, name="Bob")
        for step in (
            lambda: Membership.objects.create(site=self.site, user=person, role="author"),
            lambda: Membership.objects.get(user=person).delete(),
            lambda: self.close(person),
        ):
            Post.objects.filter(pk=self.post.pk).update(author=person)
            self.fill("/")
            step()
            self.assert_dropped("/")

    def close(self, person: User) -> None:
        person.is_active = False
        person.save(update_fields=["is_active"])

    def test_what_the_worker_notes_about_an_account(self):
        account = MastodonAccount.objects.create(site=self.site, server="a.example")
        self.fill("/")
        account.shares_by_default = False
        account.save(update_fields=["shares_by_default"])
        self.assertTrue(self.is_cached("/"))

    def test_people_tags_and_images(self):
        author = self.people[Role.ADMIN]
        tag = Tag.objects.create(site=self.site, name="Sea", slug="sea")
        image = stored_image(self.site, author, image_file())
        self.post.draft.content = showing({"type": "image", "image": image.pk, "alt": ""})
        self.post.draft.save()
        self.post.publish()
        steps: list[Any] = [
            lambda: self.client.post("/studio/profile/", {"name": "Ada L.", "bio": "Boats"}),
            lambda: ProfileLink.objects.create(
                user=author, url="https://a.example/", service="web"
            ),
            lambda: tag.delete(),
            lambda: self.client.post(
                reverse("edit_image", args=["ada", image.pk]), {"name": "a", "alt": "Fog"}
            ),
            lambda: images.mark_processed(None, file_name=str(image.file.name), new=[()]),
        ]
        for number, step in enumerate(steps):
            with self.subTest(number):
                self.fill("/")
                step()
                self.assert_dropped("/")

    def test_an_image_drops_the_pages_that_show_it(self):
        author = self.people[Role.ADMIN]
        image = stored_image(self.site, author, image_file())
        node = {"type": "image", "image": image.pk}
        own = f"/{self.post.address}/"
        other = f"/{self.published(draft__title='Other', slug='other').address}/"
        self.entry(slug="", draft__content=showing(node))
        url = reverse("edit_image", args=["ada", image.pk])
        steps: list[Any] = [
            lambda alt: images.mark_processed(None, file_name=str(image.file.name), new=[()]),
            lambda alt: self.client.post(url, {"name": "a", "alt": alt}),
        ]

        def is_kept(step: Any, alt: str) -> list[bool]:
            self.fill("/", own, other)
            with self.captureOnCommitCallbacks(execute=True):
                step(alt)
            return [self.is_cached(path) for path in ("/", own, other)]

        for number, step in enumerate(steps):
            with self.subTest("a draft shows it", number=number):
                self.assertEqual(is_kept(step, "Fog"), [True, True, True])

        self.post.draft.content = showing(node)
        self.post.draft.save()
        self.post.publish()
        for number, step in enumerate(steps):
            with self.subTest("a post shows it", number=number):
                self.assertEqual(is_kept(step, "Sea"), [False, False, True])

        Site.objects.filter(pk=self.site.pk).update(theme_settings={"default": {"x": image.pk}})
        for number, step in enumerate(steps):
            with self.subTest("the theme shows it", number=number):
                self.assertEqual(is_kept(step, "Rain"), [False, False, False])

    def test_a_webmention_drops_the_page_of_its_post_alone(self):
        url = f"/{self.post.address}/"
        source = "https://eve.example/a/"
        for action, is_shown in (
            ("show", True),
            ("hide", False),
            ("show", True),
            ("delete", False),
        ):
            found, _created = Mention.objects.get_or_create(
                site=self.site,
                post=self.post,
                source=source,
                defaults={
                    "url": source,
                    "host": "eve.example",
                    "text": "Ahoy",
                    "status": "waiting",
                },
            )
            for is_list in (False, True):
                with self.subTest(action=action, is_list=is_list):
                    self.fill("/", url)
                    if is_list:
                        self.studio("change_mentions", action=action, selected=[found.pk])
                    elif action == "delete":
                        continue
                    else:
                        self.studio("change_mention", found.pk, action=action)
                    self.assertEqual("Ahoy" in self.get(url).text, is_shown)
                    self.assertTrue(self.is_cached("/"))

    def test_blocking_a_host_drops_the_pages_with_its_mentions(self):
        url = f"/{self.post.address}/"
        source = "https://eve.example/a/"
        found = Mention.objects.create(
            site=self.site, post=self.post, source=source, url=source, host="eve.example",
            text="Ahoy", status="shown",
        )  # fmt: skip
        self.assertContains(self.get(url), "Ahoy")
        self.studio("change_mention", found.pk, action="block")
        self.assertNotContains(self.get(url), "Ahoy")

    def test_another_blog_keeps_its_pages(self):
        Domain.objects.create(site=self.other_site, host="bob.example", is_primary=True)
        self.get("/", host="bob.example")
        self.site.save()
        self.assertTrue(self.is_cached("/", host="bob.example"))


class ReleaseTest(SimpleTestCase):
    def setUp(self):
        # A process computes it once.
        plain = page_cache.fingerprint.__wrapped__
        self.enterContext(mock.patch.object(page_cache, "fingerprint", plain))

    def test_a_changed_template(self):
        with TemporaryDirectory() as folder:
            template = Path(folder) / "themes/default/entry.liquid"
            template.parent.mkdir(parents=True)
            template.write_text("one")
            before = page_cache.fingerprint(Path(folder))
            self.assertEqual(page_cache.fingerprint(Path(folder)), before)

            # Python writes it while the app runs.
            (Path(folder) / "__pycache__").mkdir()
            (Path(folder) / "__pycache__/blog.pyc").write_text("compiled")
            self.assertEqual(page_cache.fingerprint(Path(folder)), before)

            template.write_text("two")
            self.assertNotEqual(page_cache.fingerprint(Path(folder)), before)

    def test_an_update_of_a_package(self):
        with TemporaryDirectory() as folder:
            before = page_cache.fingerprint(Path(folder))
            packages = [mock.Mock(version="2.0", **{"metadata": {"Name": "django-bots"}})]
            with mock.patch.object(page_cache, "distributions", return_value=packages):
                self.assertNotEqual(page_cache.fingerprint(Path(folder)), before)
