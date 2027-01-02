# SPDX-License-Identifier: AGPL-3.0-or-later
"""The finished pages of a blog as files, which Caddy serves without Django."""

import fcntl
import os
import re
import shutil
import tempfile
import time
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest import mock

import brotli
from django.conf import settings
from django.core.management import call_command
from django.db import transaction
from django.tasks import default_task_backend
from django.test import SimpleTestCase, override_settings
from django.urls import get_urlconf, reverse
from django.utils import timezone, translation
from django_bots.ai import ai_bot_category, ai_bot_names
from structlog.contextvars import bind_contextvars, clear_contextvars, get_contextvars
from model_bakery import baker

from chapisho import bots, page_files, tasks
from chapisho.models import Domain, Mention, Page, Post, ProfileLink, Series, Site, User
from chapisho.passwords import make_password
from tests.test_page_cache import HOST, PageCacheCase


class PolicyTest(SimpleTestCase):
    def test_the_policy_stands_before_everything_it_covers(self):
        meta = '<meta http-equiv="Content-Security-Policy" content="default-src &#x27;self&#x27;">'
        policy = "default-src 'self'; frame-ancestors 'none'"
        cases = {
            '<!DOCTYPE html>\n<html lang="de">\n<head>': "<title>",
            "<!DOCTYPE html>": "<!-- <head> --><head><script>",
            # A browser ends the value at the first bracket.
            '<!DOCTYPE html><html lang="de">': '<head a=b"c><script></script><i x="">',
            "": "<p>",
        }
        for start, rest in cases.items():
            with self.subTest(start + rest):
                self.assertEqual(page_files.with_policy(start + rest, policy), start + meta + rest)


def caddy_patterns() -> re.Pattern[str]:
    """The paths of all labels that let Caddy answer with a file of a blog."""

    labels = (settings.BASE_DIR / "docker/compose-complete.yaml").read_text()
    found = []
    for name in ("page", "markdown", "feed", "card", "text"):
        # An expression holds the name of the regular expression first, as `path_regexp` does.
        expression = rf"caddy_1\.@{name}\.expression: .*path_regexp\('\w+', '(.+?)'\)"
        inside = re.findall(expression, labels)
        if inside:
            found.append(inside[0].replace("$$", "$"))
            continue

        [(kind, value)] = re.findall(rf"caddy_1\.@{name}\.(path|path_regexp): (.+)", labels)
        if kind == "path_regexp":
            # The name of the expression comes first. Compose needs a second dollar sign.
            found.append(value.split(" ", 1)[1].replace("$$", "$"))
        else:
            found += map(glob, value.strip('"').split())
    return re.compile("|".join(f"(?:{each})" for each in found))


def rules_of_labels(labels: dict[str, str]) -> set[str]:
    """Each rule of the blogs in one line with the blocks around it, as in the Caddyfile."""

    def words(key: str) -> str:
        parts = key.split(".")
        found = []
        for end, part in enumerate(parts, 1):
            # The numbers keep the order or tell equal names apart.
            found.append(re.sub(r"^\d+_|_\d+$", "", part))
            found.append(labels.get(".".join(parts[:end]), ""))
        return " ".join(filter(None, found))

    ends = [key for key in labels if not any(other.startswith(f"{key}.") for other in labels)]
    found = {plain(words(key)).removeprefix("caddy https:// ") for key in ends}
    places = {
        "chapisho-web:8000": "127.0.0.1:8000",
        "/var/log/chapisho/access.log": "/var/log/caddy/chapisho.log",
        " /chapisho": " {$CHAPISHO_FOLDER:/srv/chapisho}",
    }
    for name, other in places.items():
        found = {rule.replace(name, other) for rule in found}
    return found


def rules_of_caddyfile(text: str) -> set[str]:
    found = set()
    blocks = []
    for line in map(str.strip, text.splitlines()):
        if line == "}":
            blocks.pop()
        elif line.endswith(" {"):
            blocks.append(line.removesuffix(" {"))
        elif line and not line.startswith("#"):
            found.add(plain(" ".join([*blocks[1:], line])))
    return found


def plain(rule: str) -> str:
    """Without quotes, which YAML and Caddy need in different places."""

    return " ".join(re.sub(r"[\"'`\\]", "", rule).replace("$$", "$").split())


def glob(pattern: str) -> str:
    """A path as Caddy reads it. A star matches a slash only at the start or at the end."""

    parts = [re.escape(part) for part in pattern.split("*")]
    is_wide = len(parts) == 2 and "" in parts
    return (".*" if is_wide else "[^/]*").join(parts)


def requested(name: str) -> str:
    """The path that a reader asks for to get this file."""

    if name.endswith("/index.md"):
        return f"/{name.removesuffix('/index.md')}.md"
    return "/" + name.removesuffix("index.html")


class LabelsTest(SimpleTestCase):
    """docker/compose-complete.yaml names the bots, since Caddy cannot ask django-bots."""

    def pattern(self, names: list[str]) -> str:
        # As in django-bots: the longest name first, and whole words.
        found = sorted({name.lower() for name in names}, key=lambda name: (-len(name), name))
        words = "|".join(re.escape(name).replace(r"\ ", " ").replace(r"\-", "-") for name in found)
        return rf"(?i)\b(?:{words})\b"

    def test_caddy_knows_the_same_bots(self):
        labels = (settings.BASE_DIR / "docker/compose-complete.yaml").read_text()
        agents = [name for name in ai_bot_names() if ai_bot_category(name) == "agent"]
        for label, names in (("@bot", bots.refused_names()), ("@bot.not", agents)):
            line = f"caddy_1.{label}.header_regexp: 'User-Agent `{self.pattern(names)}`'"
            self.assertTrue(line in labels, f"compose-complete.yaml needs this line:\n{line}")

    def test_a_file_named_by_a_regular_expression_is_sought_after_it(self):
        """Caddy runs the matchers of a set in any order, and keeps the one of its start."""

        labels = (settings.BASE_DIR / "docker/compose-complete.yaml").read_text()
        separate = re.findall(r"caddy_1\.(@\w+)\.file\S*: .*\{re\.", labels)
        self.assertEqual(separate, [], "These need a single expression, such as that of @static.")

    def test_rewrites_load_in_older_versions_of_caddy(self):
        """Caddy 2.7 and older, as in Debian, take a lone path for a matcher and do not start."""

        caddyfile = (settings.BASE_DIR / "docker/Caddyfile").read_text()
        rewrites = re.findall(r"^ +rewrite (.+)$", caddyfile, re.MULTILINE)

        self.assertTrue(rewrites)
        self.assertEqual([each for each in rewrites if not each.startswith("* ")], [])

    def test_chapisho_writes_into_the_folder_that_caddy_reads(self):
        compose = (settings.BASE_DIR / "docker/compose-own-proxy.yaml").read_text()
        self.assertIn("device: ${CHAPISHO_FOLDER:-/srv/chapisho}", compose)

    def test_caddy_writes_the_access_log_into_its_volume(self):
        labels = (settings.BASE_DIR / "docker/compose-complete.yaml").read_text()
        guide = (settings.BASE_DIR / "docs/install/recommended.md").read_text()

        self.assertIn("log.output: file /var/log/chapisho/access.log", labels)
        self.assertIn("- access-log:/var/log/chapisho:ro", labels)
        self.assertIn("- chapisho_access-log:/var/log/chapisho\n", guide)

    def test_the_access_log_holds_no_private_address(self):
        """The links to previews open a draft, and those of the studio an invitation."""

        labels = (settings.BASE_DIR / "docker/compose-complete.yaml").read_text()
        [paths] = re.findall(r"caddy_1\.@unlogged\.path: (.+)", labels)
        unlogged = re.compile("|".join(map(glob, paths.split())))

        token = "x" * 20
        for name in ("preview", "theme_preview"):
            address = reverse(name, args=[token], urlconf="chapisho.blog_urls")
            self.assertTrue(unlogged.fullmatch(address), address)
        self.assertTrue(unlogged.fullmatch("/studio/accounts/"))
        self.assertFalse(unlogged.fullmatch("/a-walk-x7k2/"))

        # A link in a preview sends its address as the referrer.
        [private] = re.findall(r"headers>Referer: 'regexp \"(.+)\" \"\"'", labels)
        for address, logged in (
            ("https://ada.example/preview/theme/x7k2/", "https://ada.example"),
            ("https://ada.example/studio/accounts/", "https://ada.example"),
            ("https://ada.example/search/?q=word", "https://ada.example/search/"),
            ("https://bob.example/a-walk/", "https://bob.example/a-walk/"),
        ):
            self.assertEqual(re.sub(private, "", address), logged)

    def test_the_caddyfile_has_the_same_rules(self):
        text = (settings.BASE_DIR / "docker/compose-complete.yaml").read_text()
        labels = dict(re.findall(r"^ +(caddy_1\S*): (.+)$", text, re.MULTILINE))
        caddyfile = (settings.BASE_DIR / "docker/Caddyfile").read_text()

        # It knows no variable of Compose. Its Caddy adds the header in the Caddyfile around it.
        # An older Caddy does not start with roll_at, so a size takes its place.
        def shared(rules: set[str]) -> set[str]:
            return {each for each in rules if not re.search("Strict-Transport| roll_", each)}

        self.assertEqual(shared(rules_of_caddyfile(caddyfile)), shared(rules_of_labels(labels)))
        self.assertNotRegex(caddyfile, r"(?m)^ +roll_at")

        # The first block that fits answers.
        blocks = re.findall(r"caddy_1\.(\d+)_handle: \"?(@\w+)", text)
        order = [name for _number, name in sorted(blocks, key=lambda block: int(block[0]))]
        self.assertEqual(re.findall(r"^    handle (@\w+)", caddyfile, re.MULTILINE), order)


class PageFilesCase(PageCacheCase):
    def setUp(self):
        super().setUp()
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        self.enterContext(override_settings(PAGES_ROOT=self.root))

    def update(self) -> None:
        page_files.update(self.site.pk)

    def without_worker(self):
        """The task waits in the queue, as it does while the worker has other work."""

        backend = "django.tasks.backends.dummy.DummyBackend"
        return override_settings(TASKS={"default": {"BACKEND": backend}})

    def names(self) -> set[str]:
        folder = self.root / HOST
        found = {str(path.relative_to(folder)) for path in folder.rglob("*") if path.is_file()}
        names = {name for name in found if not name.endswith(".br")} - {page_files.MANIFEST}
        # No copy is missing, and none stays behind without its page.
        texts = {name for name in names if not name.endswith((".jpg", page_files.REFUSES_BOTS))}
        self.assertEqual(found - names - {page_files.MANIFEST}, {f"{name}.br" for name in texts})
        return names

    def text(self, name: str) -> str:
        return (self.root / HOST / name).read_text()


class WrittenTest(PageFilesCase):
    def test_a_whole_blog(self):
        for number in range(10):
            self.published(draft__title=f"Post {number}", slug=f"p{number}")
        self.post.set_tags(["Sea"])
        self.published(Page, draft__title="About", slug="about")
        Site.objects.filter(pk=self.site.pk).update(shows_authors=True)
        ada = baker.make(User, name="Ada", slug="ada")
        Post.objects.filter(site=self.site).update(author=ada)
        self.site.refresh_from_db()
        self.update()

        names = self.names()
        expected = {
            *("index.html", "page/2/index.html", "archive/index.html", "about/index.html"),
            *("tag/sea/index.html", "tag/sea/feed.xml", "feed.xml", "feed.json", "feed/notes.xml"),
            *("author/ada/index.html", "author/ada/page/2/index.html", "author/ada/feed.json"),
            *("sitemap.xml", "robots.txt", f"{self.post.address}/index.html"),
        }
        self.assertLessEqual(expected, names)
        self.assertNotIn("page/3/index.html", names)
        self.assertFalse([name for name in names if name.endswith((".md", "llms.txt"))])
        self.assertIn("Tea", self.text(f"{self.post.address}/index.html"))

    def test_caddy_finds_every_file(self):
        Site.objects.filter(pk=self.site.pk).update(shows_authors=True, ai_bots=Site.AIBots.SUPPORT)
        ada = baker.make(User, name="Ada", slug="ada")
        series = Series.objects.create(site=self.site, name="Trip", slug="trip")
        Post.objects.filter(pk=self.post.pk).update(author=ada, series=series)
        self.post.set_tags(["Sea"])
        self.published(Page, draft__title="About", slug="about")
        self.update()

        names = self.names()
        # One of each kind, or the test would say nothing about it.
        for start in ("card/entry/", "card/tag/", "card/author/", "card/series/", "about/"):
            self.assertTrue([name for name in names if name.startswith(start)], start)
        self.assertTrue([name for name in names if re.fullmatch(r"card/[\w-]+\.jpg", name)])

        patterns = caddy_patterns()
        missing = {name for name in names if not patterns.fullmatch(requested(name))}
        self.assertEqual(
            missing, set(), "docker/compose-complete.yaml needs a label for these files."
        )

    def test_the_start_page_follows_the_authors(self):
        ada = baker.make(User, name="Ada", slug="ada", is_superuser=True)
        ProfileLink.objects.create(user=ada, url="https://a.example/@ada", service="mastodon")
        page = self.published(Page, draft__title="About", slug="about")
        Site.objects.filter(pk=self.site.pk).update(start_page=page, shows_authors=True)
        self.site.refresh_from_db()
        self.update()
        self.assertNotIn("https://a.example/@ada", self.text("index.html"))
        # A post changes the lists, and a start page is none.
        self.published(draft__title="Rain", slug="rain", author=ada)
        self.update()
        self.assertIn("https://a.example/@ada", self.text("index.html"))

    def test_the_compressed_copy_holds_the_same(self):
        self.update()
        for name in ("index.html", "feed.xml", f"{self.post.address}/index.html"):
            copy = (self.root / HOST / f"{name}.br").read_bytes()
            self.assertEqual(brotli.decompress(copy).decode(), self.text(name))
            self.assertLess(len(copy), len(self.text(name)))

    def test_the_file_holds_the_page_and_its_policy(self):
        self.update()
        path = f"/{self.post.address}/"
        page = self.get(path).text
        with override_settings(SECURE_CSP={"default-src": ["'self'"]}):
            self.post.save()
            self.update()
        text = self.text(f"{self.post.address}/index.html")
        [meta] = re.findall(r'<meta http-equiv="Content-Security-Policy" content="[^"]*">', text)
        self.assertIn('content="default-src &#x27;self&#x27;; script-src http', meta)
        self.assertEqual(text.replace(meta, ""), page)

    def test_markdown_for_blogs_that_support_bots(self):
        Site.objects.filter(pk=self.site.pk).update(ai_bots=Site.AIBots.SUPPORT)
        self.site.refresh_from_db()
        page = self.published(Page, draft__title="About", slug="about")
        Site.objects.filter(pk=self.site.pk).update(start_page=page)
        self.update()
        names = {"llms.txt", f"{self.post.address}/index.md", "about/index.md", "index.md"}
        self.assertLessEqual(names, self.names())
        self.assertIn("blog/index.html", self.names())
        self.assertNotIn("about/index.html", self.names())

    def test_what_only_django_may_answer(self):
        draft = self.entry(Post, draft__title="Draft", slug="draft")
        later = self.published(draft__title="Later", slug="later")
        Post.objects.filter(pk=later.pk).update(published_at=timezone.now() + timedelta(days=1))
        locked = self.published(draft__title="Locked", slug="locked")
        locked.set_unlisted(is_unlisted=True)
        locked.password = make_password("tea")
        locked.save()
        self.update()
        for entry in (draft, later, locked):
            self.assertNotIn(f"{entry.address}/index.html", self.names())

    def test_search_engines_leave_out_an_unlisted_post(self):
        self.post.set_unlisted(is_unlisted=True)
        self.post.save()
        self.update()
        meta = '<meta name="robots" content="noindex, nofollow">'
        self.assertIn(meta, self.text(f"{self.post.address}/index.html"))
        self.assertNotIn(meta, self.text("index.html"))

    def test_a_build_that_fails(self):
        self.update()
        self.post.draft.title = "Rain"
        self.post.draft.save()
        self.post.publish()
        with mock.patch.object(page_files, "fetch", side_effect=ValueError):
            with self.assertRaises(ValueError):
                self.update()
        folders = self.root / page_files.VERSIONS / str(self.site.pk)
        self.assertEqual(len(list(folders.glob("*/"))), 1)
        self.assertIn("index.html", self.names())

    def test_a_start_page_without_markdown(self):
        page = self.published(Page, draft__title="About", slug="about")
        fields = {"start_page": page, "ai_bots": Site.AIBots.SUPPORT}
        Site.objects.filter(pk=self.site.pk).update(**fields)
        real = page_files.fetch

        def missing(site, path):
            return mock.Mock(status_code=404) if path == "/about.md" else real(site, path)

        with mock.patch.object(page_files, "fetch", side_effect=missing):
            self.update()
        self.assertIn("index.html", self.names())
        self.assertNotIn("index.md", self.names())

    def test_a_blog_that_fails_does_not_stop_the_others(self):
        other = Site.objects.create(name="Carl", slug="carl")
        Domain.objects.create(site=other, host="carl.example", is_primary=True)
        real = page_files.build

        def broken(site, *args):
            if site == self.site:
                raise ValueError
            real(site, *args)

        with mock.patch.object(page_files, "build", side_effect=broken):
            with self.assertLogs("chapisho.page_files", "ERROR"):
                tasks.update_pages.func()
        self.assertTrue((self.root / "carl.example/index.html").exists())

        # Somebody deletes it meanwhile.
        other_pk = other.pk
        other.delete()
        page_files.update(other_pk)

    def test_the_static_files(self):
        with TemporaryDirectory() as folder:
            source = Path(folder)
            (source / "a").mkdir()
            (source / "a/new.1.css").write_text("whole")
            target = self.root / page_files.STATIC
            for name, days in (("a/new.1.css", 40), ("a/old.1.css", 40), ("a/former.1.css", 1)):
                (target / name).parent.mkdir(parents=True, exist_ok=True)
                # Such as after a full disk.
                (target / name).write_text("who")
                then = time.time() - days * 24 * 3600
                os.utime(target / name, (then, then))

            with override_settings(STATIC_ROOT=source):
                call_command("copy_static")
                self.assertEqual((target / "a/new.1.css").read_text(), "whole")
                # Pages may name it until the worker has built them anew.
                self.assertTrue((target / "a/old.1.css").exists())

                tasks.prune_static_files.func()
        left = {path.name for path in target.rglob("*.css")}
        self.assertEqual(left, {"new.1.css", "former.1.css"})

    def test_a_locked_blog_has_no_files(self):
        self.update()
        Site.objects.filter(pk=self.site.pk).update(password=make_password("tea"))
        self.update()
        self.assertFalse((self.root / HOST).exists())
        self.assertEqual(list((self.root / page_files.VERSIONS / str(self.site.pk)).glob("*/")), [])

    def test_a_task_goes_on_with_its_own_addresses_and_language(self):
        Site.objects.filter(pk=self.site.pk).update(language="de")
        bind_contextvars(task_id="7")
        self.addCleanup(clear_contextvars)
        with translation.override("fr"):
            self.update()
            self.assertEqual(translation.get_language(), "fr")
        self.assertIsNone(get_urlconf())
        self.assertEqual(get_contextvars().get("task_id"), "7")

    def test_nothing_happens_without_a_folder(self):
        with override_settings(PAGES_ROOT=None), mock.patch.object(page_files, "build") as build:
            tasks.update_pages.func()
        build.assert_not_called()


class UpdatedTest(PageFilesCase):
    def setUp(self):
        super().setUp()
        self.other = self.published(draft__title="Other", slug="other")
        self.update()

    def fetched(self, change: Callable[[], Any] | None = None) -> set[str]:
        """The pages that an update builds. All others stay the same files."""

        with mock.patch.object(page_files, "fetch", wraps=page_files.fetch) as fetch:
            (change or self.update)()
        paths = {call.args[1] for call in fetch.call_args_list}
        return {path for path in paths if not path.startswith("/card/")}

    def test_nothing_is_built_without_a_change(self):
        before = (self.root / HOST).resolve()
        self.assertEqual(self.fetched(), set())
        self.assertEqual((self.root / HOST).resolve(), before)

    def test_a_second_worker_does_not_wait_for_the_first(self):
        self.post.draft.title = "Rain"
        self.post.draft.save()
        self.post.publish()
        folder = self.root / page_files.VERSIONS / str(self.site.pk)
        with (folder / ".lock").open("w") as file:
            fcntl.flock(file, fcntl.LOCK_EX)
            self.assertEqual(self.fetched(), set())
        self.assertIn("/", self.fetched())

    def test_a_change_during_a_build_is_built_too(self):
        self.post.draft.title = "Rain"
        self.post.draft.save()
        self.post.publish()
        real = page_files.build

        def interrupted(*args):
            real(*args)
            # The task of this change finds the lock taken and leaves.
            if not Post.objects.filter(pk=self.other.pk, title="Snow").exists():
                self.other.draft.title = "Snow"
                self.other.draft.save()
                self.other.publish()

        with mock.patch.object(page_files, "build", side_effect=interrupted) as build:
            self.update()
        self.assertEqual(build.call_count, 2)
        self.assertIn("Snow", self.text("index.html"))

    def test_each_outdated_blog_is_a_task_of_its_own(self):
        carl, dora = (Site.objects.create(name=name, slug=name) for name in ("carl", "dora"))
        for site in (carl, dora):
            Domain.objects.create(site=site, host=f"{site.slug}.example", is_primary=True)
        page_files.update(dora.pk)

        with self.without_worker():
            tasks.update_pages.func()
            [result] = default_task_backend.results  # ty: ignore[missing-attribute]
        self.assertEqual(result.args, [carl.pk])
        self.assertLess(result.task.priority, page_files.update_pages_of.priority)
        self.assertFalse((self.root / "carl.example").exists())

    def test_a_missing_image_is_reason_for_a_task(self):
        [name, *_others] = [name for name in self.names() if name.startswith("card/")]
        (self.root / HOST / name).unlink()
        tasks.update_pages.func()
        self.assertIn(name, self.names())

    def test_a_changed_post(self):
        self.post.draft.title = "Rain"
        self.post.draft.save()
        self.post.publish()
        paths = self.fetched()
        self.assertLessEqual({f"/{self.post.address}/", "/", "/archive/", "/feed.xml"}, paths)
        self.assertNotIn(f"/{self.other.address}/", paths)
        self.assertIn("Rain", self.text("index.html"))
        self.assertIn("Tea", self.text(f"{self.other.address}/index.html"))
        # The former version is gone.
        folders = self.root / page_files.VERSIONS / str(self.site.pk)
        self.assertEqual(len(list(folders.glob("*/"))), 1)

    def test_a_webmention_changes_the_page_of_its_post_alone(self):
        source = "https://eve.example/a/"
        found = Mention.objects.create(
            site=self.site,
            post=self.post,
            source=source,
            url=source,
            host="eve.example",
            text="Ahoy",
            status="waiting",
        )
        paths = self.fetched(lambda: self.studio("change_mention", found.pk, action="show"))
        self.assertEqual(paths, {f"/{self.post.address}/"})
        self.assertIn("Ahoy", self.text(f"{self.post.address}/index.html"))

    def test_a_page_changes_the_whole_blog(self):
        self.published(Page, draft__title="About", slug="about")
        self.assertIn(f"/{self.other.address}/", self.fetched())

    def test_a_post_that_is_due_and_one_that_is_gone(self):
        soon = timezone.now() + timedelta(hours=1)
        later = self.published(draft__title="Later", slug="later", published_at=soon)
        Post.objects.filter(pk=later.pk).update(published_at=soon)
        self.update()
        self.assertNotIn("Later", self.text("index.html"))

        with mock.patch.object(timezone, "now", return_value=soon + timedelta(minutes=1)):
            paths = self.fetched()
        self.assertIn("/", paths)
        self.assertNotIn(f"/{self.other.address}/", paths)
        self.assertIn("Later", self.text("index.html"))
        self.assertIn(f"{later.address}/index.html", self.names())

        self.other.delete()
        self.update()
        self.assertNotIn(f"{self.other.address}/index.html", self.names())

    def test_a_new_domain(self):
        Domain.objects.filter(site=self.site).update(host="new.example")
        tasks.update_pages.func()
        self.assertIn(
            "https://new.example/" if settings.SECURE_SSL_REDIRECT else "new.example",
            (self.root / "new.example/feed.xml").read_text(),
        )
        self.assertFalse((self.root / HOST).is_symlink())

    def test_a_page_that_fails_leaves_the_others(self):
        self.post.draft.title = "Rain"
        self.post.draft.save()
        self.post.publish()
        real = page_files.fetch

        def broken(site, path):
            if path == f"/{self.post.address}/":
                return mock.Mock(status_code=500)
            return real(site, path)

        with mock.patch.object(page_files, "fetch", side_effect=broken):
            self.update()
        self.assertIn("Rain", self.text("index.html"))
        self.assertNotIn(f"{self.post.address}/index.html", self.names())
        # The next run tries it again.
        self.assertEqual(self.fetched(), {f"/{self.post.address}/"})


class CardsTest(PageFilesCase):
    def setUp(self):
        super().setUp()
        self.enterContext(override_settings(MEDIA_ROOT=self.enterContext(TemporaryDirectory())))
        self.update()

    def card(self, path: str) -> str:
        html = self.text(page_files.file_name(path))
        found = re.search(r'property="og:image" content="https?://[^/]+/([^"]+)"', html)
        assert found
        return found[1]

    def test_the_images_of_shared_links(self):
        page = f"/{self.post.address}/"
        for path in (page, "/"):
            name = self.card(path)
            data = (self.root / HOST / name).read_bytes()
            self.assertEqual(data, self.get(f"/{name}").content)

        # Nothing on the image has changed, so nobody draws it again.
        before = (self.root / HOST / self.card(page)).stat().st_ino
        self.published(Page, draft__title="About", slug="about")
        with mock.patch.object(page_files, "fetch", wraps=page_files.fetch) as fetch:
            self.update()
        drawn = [call.args[1] for call in fetch.call_args_list if "/card/" in call.args[1]]
        self.assertEqual(drawn, [f"/{self.card('/about/')}"])
        self.assertEqual((self.root / HOST / self.card(page)).stat().st_ino, before)

    def test_a_new_title(self):
        former = self.card(f"/{self.post.address}/")
        self.post.draft.title = "Rain"
        self.post.draft.save()
        self.post.publish()
        self.update()
        name = self.card(f"/{self.post.address}/")
        self.assertNotEqual(name, former)
        self.assertIn(name, self.names())
        # Django leads to the new one.
        self.assertNotIn(former, self.names())

    def test_the_image_of_a_withdrawn_post_is_gone_at_once(self):
        name = self.card(f"/{self.post.address}/")
        self.assertIn(name, self.names())
        Post.objects.filter(pk=self.post.pk).trash()
        page_files.withdraw(self.site.pk)
        self.assertNotIn(name, self.names())

    def test_the_pages_do_not_wait_for_many_images(self):
        for number in range(3):
            self.published(draft__title=f"Post {number}", slug=f"p{number}")
        with (
            mock.patch.object(page_files, "DRAWING_SECONDS", 0),
            mock.patch.object(page_files, "enqueue") as enqueue,
        ):
            self.update()
        enqueue.assert_called_once_with(self.site.pk, in_background=True)
        drawn = [name for name in self.names() if name.startswith("card/entry/p")]
        posts = [name for name in self.names() if re.match(r"p\d", name)]
        self.assertEqual(len(posts), 3)
        self.assertLess(len(drawn), 3)

        # The next run goes on, without a new version.
        version = (self.root / HOST).resolve()
        self.update()
        self.assertEqual((self.root / HOST).resolve(), version)
        drawn = [name for name in self.names() if name.startswith("card/entry/")]
        self.assertEqual(len(drawn), 4)

    def test_the_files_of_a_deleted_blog(self):
        folder = self.root / page_files.VERSIONS / str(self.site.pk)
        site_pk = self.site.pk
        self.assertTrue(folder.exists())
        self.site.delete()
        page_files.update_pages_of.func(site_pk)
        self.assertFalse(folder.exists())

        # Such as after a lost task.
        folder.mkdir()
        tasks.update_pages.func()
        self.assertFalse(folder.exists())

    def test_a_version_of_an_earlier_release(self):
        file = self.root / HOST / page_files.MANIFEST
        file.write_text('{"wanted": {}}')
        self.update()
        self.assertIn(self.card("/"), self.names())

    def test_an_image_that_has_changed_meanwhile(self):
        Post.objects.filter(pk=self.post.pk).update(title="Rain")
        name = self.card(f"/{self.post.address}/")
        (self.root / HOST / name).unlink()
        # The build after the change draws the new one.
        with self.assertNoLogs("chapisho.page_files", "ERROR"):
            page_files.draw_cards(self.site, (self.root / HOST).resolve())
        self.assertNotIn(name, self.names())

    def test_an_image_that_fails_does_not_stop_the_others(self):
        self.published(draft__title="Later", slug="zz")
        real = page_files.fetch

        def broken(site, path):
            if path.startswith(f"/card/entry/{self.post.address}"):
                return mock.Mock(status_code=500)
            return real(site, path)

        self.post.draft.title = "Rain"
        self.post.draft.save()
        self.post.publish()
        with mock.patch.object(page_files, "fetch", side_effect=broken):
            self.update()
        self.assertTrue([name for name in self.names() if name.startswith("card/entry/zz")])


class AtOnceTest(PageFilesCase):
    """What follows a change in the studio, before and after the worker runs."""

    def setUp(self):
        super().setUp()
        self.other = self.published(draft__title="Other", slug="other")
        self.update()
        self.post_pk = self.post.pk

    def change(self, entry: Any, **fields: Any) -> None:
        with self.captureOnCommitCallbacks(execute=True):
            for name, value in fields.items():
                setattr(entry, name, value)
            entry.save()

    def test_a_change_appears_without_the_schedule(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.post.draft.title = "Rain"
            self.post.draft.save()
            self.post.publish()
        self.assertIn("Rain", self.text("index.html"))

    def test_a_change_keeps_the_former_files_until_the_new_ones_exist(self):
        before = self.names()
        with self.without_worker(), self.captureOnCommitCallbacks(execute=True):
            self.post.draft.title = "Rain"
            self.post.draft.save()
            self.post.publish()
        self.assertEqual(self.names(), before)
        self.assertNotIn("Rain", self.text("index.html"))

    def test_what_is_withdrawn_is_gone_at_once(self):
        def trash():
            url = reverse("change_post", args=["ada", self.post.pk])
            self.assertEqual(self.client.post(url, {"action": "trash"}).status_code, 302)

        def lock():
            self.post.set_unlisted(is_unlisted=True)
            self.post.password = make_password("tea")
            self.post.save()

        def draft():
            self.post.status = Post.Status.DRAFT
            self.post.save()

        name = f"{self.post.address}/index.html"
        for withdraw in (trash, lock, draft, lambda: self.post.delete()):
            with self.subTest(withdraw):
                sid = transaction.savepoint_create()
                self.assertIn(name, self.names())
                with self.without_worker(), self.captureOnCommitCallbacks(execute=True):
                    withdraw()
                self.assertNotIn(name, self.names())
                # The lists still named it.
                self.assertFalse({"index.html", "feed.xml", "sitemap.xml"} & self.names())
                self.assertIn(f"{self.other.address}/index.html", self.names())

                self.update()
                self.assertIn("index.html", self.names())
                transaction.savepoint_rollback(sid)
                self.post = Post.objects.get(pk=self.post.pk or self.post_pk)
                self.update()

    def test_a_blog_that_gets_a_password_or_disappears(self):
        cases = (
            lambda: self.change(self.site, password=make_password("tea")),
            lambda: self.change(Domain.objects.get(site=self.site), is_primary=False),
            lambda: Site.objects.get(pk=self.site.pk).delete(),
        )
        for withdraw in cases:
            with self.subTest(withdraw):
                sid = transaction.savepoint_create()
                self.assertTrue((self.root / HOST).exists())
                with self.without_worker(), self.captureOnCommitCallbacks(execute=True):
                    withdraw()
                self.assertFalse((self.root / HOST).is_symlink())
                transaction.savepoint_rollback(sid)
                self.site = Site.objects.get(pk=self.site.pk)
                self.update()

    def test_a_blog_that_refuses_bots_is_marked_at_once(self):
        self.assertFalse((self.root / HOST / page_files.REFUSES_BOTS).exists())
        with self.without_worker():
            self.change(self.site, ai_bots=Site.AIBots.BLOCK)
        self.assertTrue((self.root / HOST / page_files.REFUSES_BOTS).exists())

        self.update()
        self.assertTrue((self.root / HOST / page_files.REFUSES_BOTS).exists())
        self.change(self.site, ai_bots=Site.AIBots.IGNORE)
        self.assertFalse((self.root / HOST / page_files.REFUSES_BOTS).exists())

    def test_a_post_withdrawn_during_a_build(self):
        real = page_files.fetch

        def withdrawing(site, path):
            response = real(site, path)
            Post.objects.filter(pk=self.other.pk).update(trashed_at=timezone.now())
            return response

        self.post.draft.title = "Rain"
        self.post.draft.save()
        self.post.publish()
        with mock.patch.object(page_files, "fetch", side_effect=withdrawing):
            self.update()
        self.assertNotIn(f"{self.other.address}/index.html", self.names())

    def test_an_error_on_the_disk_does_not_stop_the_change(self):
        with mock.patch.object(page_files, "withdraw", side_effect=OSError):
            with self.assertLogs("django.test", "ERROR"), self.without_worker():
                self.change(self.post, title="Rain")
