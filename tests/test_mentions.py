# SPDX-License-Identifier: AGPL-3.0-or-later
"""Other sites tell a blog that they link to it. Only a link that exists counts."""

from datetime import timedelta
from email.message import Message
from typing import Any
from unittest import mock

from django.db import IntegrityError
from django.db.models import F
from django.utils import timezone
from django.utils.module_loading import import_string

from chapisho import mentions, outbound, page_files, tasks
from chapisho.administration import TASK_TITLES
from chapisho.models import BlockedHost, Domain, HourlyCount, Mention, Page, Post
from chapisho.outbound import Answer
from tests.test_blog import BlogCase
from tests.utils import SHIPPED_THEMES

SOURCE = "https://eve.example/reply/"
Status = Mention.Status


class MentionCase(BlogCase):
    def setUp(self):
        self.post = self.published(draft__title="Beach")
        self.target = f"http://ada.example/{self.post.address}/"
        # The pages of other sites by their address.
        self.pages: dict[str, Answer | Exception] = {}
        self.visits: list[str] = []
        self.write()

        patch = mock.patch.object(outbound, "request", self.request)
        patch.start()
        self.addCleanup(patch.stop)

    def request(self, url: str, **options: object) -> Answer:
        self.visits.append(url)
        answer = self.pages.get(url, Answer(url, 404, Message(), b""))
        if isinstance(answer, Exception):
            raise answer
        return answer

    def write(
        self,
        text: str = "Lovely",
        url: str = SOURCE,
        *,
        link: str = "",
        status: int = 200,
        content_type: str = "text/html; charset=utf-8",
        final: str = "",
    ) -> None:
        """A page at `url` that replies to the post."""

        headers = Message()
        headers["Content-Type"] = content_type
        body = f"""<div class="h-entry"><p class="p-author">Eve</p>
            <a class="u-in-reply-to" href="{link or self.target}">x</a>
            <p class="e-content">{text}</p></div>"""
        self.pages[url] = Answer(final or url, status, headers, body.encode())

    def send(self, source: str = SOURCE, target: str = "", host: str = "ada.example"):
        data = {"source": source, "target": target or self.target}
        return self.client.post("/webmention/", data, headers={"host": host})


class ReceiveTest(MentionCase):
    def test_a_check_keeps_no_other_task_waiting(self):
        others = [import_string(path) for path in TASK_TITLES if "check_mention" not in path]
        lowest = min(page_files.IN_BACKGROUND, *(task.priority for task in others))
        self.assertLess(mentions.check_mention.priority, lowest)

        with mock.patch.object(outbound, "request", side_effect=self.request) as request:
            self.send()
        self.assertLessEqual(request.call_args.kwargs["seconds"], 5)

    def test_a_link_is_checked_and_waits_for_approval(self):
        self.assertEqual(self.send().status_code, 202)
        mention = Mention.objects.get()
        self.assertEqual((mention.site, mention.post, mention.page), (self.site, self.post, None))
        self.assertEqual(
            (mention.kind, mention.status, mention.author_name, mention.text, mention.host),
            ("reply", Status.WAITING, "Eve", "Lovely", "eve.example"),
        )
        self.assertIsNone(mention.requested_at)

    def test_a_page_and_a_former_address(self):
        page = self.published(Page, draft__title="About", slug="about")
        page.take_address("about-me")
        page.save()
        target = "http://ada.example/about/"
        self.write(link=target)
        self.assertEqual(self.send(target=target).status_code, 202)
        self.assertEqual(Mention.objects.get().page, page)

    def test_refused_requests_visit_nothing(self):
        Domain.objects.create(site=self.other, host="other.example")
        draft = self.published(draft__title="Draft")
        draft.status = "draft"
        draft.save()
        planned = self.published(draft__title="Later", date=timezone.now() + timedelta(hours=1))
        for name, data in {
            "no source": {"source": ""},
            "no address": {"source": "eve"},
            "another scheme": {"source": "ftp://eve.example/"},
            "NUL": {"source": f"{SOURCE}\0"},
            "too long": {"source": f"{SOURCE}{'x' * 1000}"},
            "broken": {"source": "http://[/"},
            "a long host": {"source": f"https://{'a' * 900}.example/"},
            "many bytes": {"source": f"https://eve.example/{chr(0x1F600) * 900}"},
            "the same address": {"source": self.target},
            "the blog itself": {"source": "http://ada.example/other/"},
            "another blog": {"target": f"http://bob.example/{self.post.address}/"},
            "an unknown host": {"target": f"http://eve.example/{self.post.address}/"},
            "the timeline": {"target": "http://ada.example/"},
            "nothing there": {"target": "http://ada.example/nothing/"},
            "a deeper path": {"target": f"{self.target}more/"},
            "a draft": {"target": f"http://ada.example/{draft.address}/"},
            "a planned post": {"target": f"http://ada.example/{planned.address}/"},
        }.items():
            with self.subTest(name):
                self.assertEqual(self.send(**data).status_code, 400)
        self.assertEqual((self.visits, Mention.objects.count()), ([], 0))
        response = self.client.get("/webmention/", headers={"host": "ada.example"})
        self.assertEqual(response.status_code, 405)

    def test_what_does_not_link_leaves_nothing(self):
        changes: dict[str, dict[str, Any]] = {
            "no link": {"link": "http://ada.example/other/"},
            "gone": {"status": 410},
            "an error": {"status": 500},
            "no page": {"content_type": "image/png"},
        }
        for name, change in changes.items():
            with self.subTest(name):
                self.write(**change)
                self.assertEqual(self.send().status_code, 202)
                self.assertFalse(Mention.objects.exists())
        for answer in (TimeoutError(), Answer("https://eve.example/a\0b", 200, Message(), b"")):
            self.pages[SOURCE] = answer
            self.send()
        self.assertFalse(Mention.objects.exists())

    def test_a_redirect_to_the_blog_itself(self):
        self.write(final="http://ada.example/other/")
        self.send()
        self.assertFalse(Mention.objects.exists())

    def test_a_strange_address_of_the_blog_on_the_page(self):
        self.write("<a href='http://ada.example/&#xd800;/'>x</a><a href='http://ada.example/%00'>")
        self.assertEqual(self.send().status_code, 202)
        self.assertEqual(Mention.objects.count(), 1)

    def test_a_browser_needs_no_token(self):
        client = self.client_class(enforce_csrf_checks=True)
        data = {"source": SOURCE, "target": self.target}
        response = client.post("/webmention/", data, headers={"host": "ada.example"})
        self.assertEqual(response.status_code, 202)

    def test_an_entry_names_the_endpoint(self):
        link = '<link rel="webmention" href="/webmention/">'
        self.assertContains(self.get(f"/{self.post.address}/"), link)
        self.assertNotContains(self.get(), link)


class UpdateTest(MentionCase):
    def setUp(self):
        super().setUp()
        self.send()
        self.mention = Mention.objects.get()

    def show(self, status: str = Status.SHOWN) -> None:
        Mention.objects.update(status=status)

    def test_a_second_message_brings_the_new_text(self):
        for status in (Status.WAITING, Status.SHOWN, Status.HIDDEN):
            with self.subTest(status):
                self.show(status)
                self.write(f"Now {status}")
                self.send()
                self.mention.refresh_from_db()
                self.assertEqual(
                    (self.mention.text, self.mention.status), (f"Now {status}", status)
                )

    def test_a_removed_link_removes_the_mention(self):
        changes: list[dict[str, Any]] = [{"link": "http://ada.example/"}, {"status": 410}]
        for change in changes:
            with self.subTest(change):
                self.write()
                self.send()
                self.show()
                self.write(**change)
                self.send()
                self.assertFalse(Mention.objects.exists())

    def test_a_hidden_mention_stays_hidden_after_its_page_was_gone(self):
        self.show(Status.HIDDEN)
        self.write(status=410)
        self.send()
        self.mention.refresh_from_db()
        self.assertEqual((self.mention.author_name, self.mention.text), ("", ""))

        self.write()
        self.send()
        self.mention.refresh_from_db()
        self.assertEqual((self.mention.status, self.mention.text), (Status.HIDDEN, "Lovely"))

    def test_a_lost_check_is_repeated(self):
        self.write("Newer")
        Mention.objects.update(requested_at=timezone.now() - timedelta(days=1))
        tasks.prune_unchecked_mentions.call()
        self.mention.refresh_from_db()
        self.assertEqual((self.mention.text, self.mention.requested_at), ("Newer", None))

    def test_a_failure_of_the_other_site_changes_nothing(self):
        self.show()
        for answer in (TimeoutError(), Answer(SOURCE, 503, Message(), b"")):
            with self.subTest(answer):
                self.pages[SOURCE] = answer
                self.send()
                self.mention.refresh_from_db()
                self.assertEqual((self.mention.text, self.mention.status), ("Lovely", "shown"))
                self.assertIsNone(self.mention.requested_at)

    def test_one_check_answers_every_message_before_it(self):
        self.visits.clear()
        mentions.check_mention.call(self.mention.pk)
        self.assertEqual(self.visits, [])

    def test_a_message_during_a_check(self):
        """The page changed after the visit, so only the later check may write."""

        old = self.pages[SOURCE]

        def change(url: str, **options: object) -> object:
            if not self.visits:
                self.visits.append(url)
                self.write("Newer")
                self.send()
                return old
            return self.request(url)

        self.visits.clear()
        with mock.patch.object(outbound, "request", change):
            self.send()
        self.mention.refresh_from_db()
        self.assertEqual((self.mention.text, self.mention.requested_at), ("Newer", None))

    def test_a_stranger_removes_nothing_with_another_address_of_the_post(self):
        self.show()
        other = f"http://ada.example/x-{self.post.address.rpartition('-')[2]}/"
        self.assertEqual(self.send(target=other).status_code, 202)
        self.assertEqual(Mention.objects.get().status, Status.SHOWN)

    def test_copies_of_one_page_count_once(self):
        self.show()
        for query in ("?x=1", "#part"):
            self.write(url=f"{SOURCE}{query}")
            self.send(f"{SOURCE}{query}")
        self.assertEqual(Mention.objects.get(), self.mention)

    def test_nobody_takes_the_place_of_another_page(self):
        """The first page claims the address of the second one on the same host."""

        claimed = '<a class="u-url" href="https://eve.example/victim/">x</a>'
        for name in ("bad", "victim"):
            self.write(f"By {name}{claimed}", url=f"https://eve.example/{name}/")
            self.send(f"https://eve.example/{name}/")
        self.assertEqual(Mention.objects.count(), 3)

    def test_one_mention_for_each_page_and_entry(self):
        with self.assertRaises(IntegrityError):
            Mention.objects.create(site=self.site, post=self.post, source=SOURCE)

    def test_a_check_leaves_the_mentions_of_the_trash_alone(self):
        for is_trashed_before in (True, False):
            with self.subTest(is_trashed_before):
                Post.everything.update(trashed_at=timezone.now() if is_trashed_before else None)
                Mention.objects.update(requested_at=timezone.now(), status=Status.SHOWN)

                def trash(url: str, **options: object) -> Answer:
                    Post.objects.all().trash()
                    return self.request(url, **options)

                with mock.patch("chapisho.outbound.request", trash):
                    mentions.check_mention.call(self.mention.pk)
                self.assertTrue(Mention.objects.exists())

        # The check comes after the restoration.
        Post.everything.update(trashed_at=None)
        Mention.objects.update(requested_at=timezone.now() - timedelta(hours=7))
        tasks.prune_unchecked_mentions.call()
        self.assertIsNone(Mention.objects.get().requested_at)

    def test_a_mention_deleted_during_the_check(self):
        def delete(url: str, **options: object) -> Answer:
            Mention.objects.all().delete()
            return self.request(url)

        with mock.patch.object(outbound, "request", delete):
            self.send()
        self.assertFalse(Mention.objects.exists())


class TrustTest(MentionCase):
    def second(self, source: str, final: str = "") -> str:
        self.write(f"From {source}", url=source, final=final or source)
        self.send(source)
        return Mention.objects.get(source=source).status

    def test_an_approved_host_needs_no_second_approval(self):
        self.send()
        self.assertEqual(self.second("https://eve.example/2/"), Status.WAITING)
        Mention.objects.filter(source=SOURCE).update(status=Status.SHOWN)
        self.assertEqual(self.second("https://eve.example/3/"), Status.SHOWN)
        self.assertEqual(self.second("https://mallory.example/"), Status.WAITING)

    def test_a_redirect_to_another_host_is_not_trusted(self):
        self.send()
        Mention.objects.update(status=Status.SHOWN)
        status = self.second("https://eve.example/out?u=x", final="https://mallory.example/spam")
        self.assertEqual(status, Status.WAITING)

    def test_a_shown_page_that_moves_to_another_host_waits_again(self):
        self.send()
        Mention.objects.update(status=Status.SHOWN)
        self.write("Spam", final="https://mallory.example/spam")
        self.send()
        mention = Mention.objects.get()
        self.assertEqual((mention.status, mention.host), (Status.WAITING, "mallory.example"))

    def test_trust_belongs_to_one_site(self):
        self.send()
        Mention.objects.update(status=Status.SHOWN, site=self.other)
        self.assertEqual(self.second("https://eve.example/2/"), Status.WAITING)

    def test_a_host_of_many_people_is_never_trusted(self):
        self.assertEqual(self.second("https://brid.gy/comment/1"), Status.WAITING)
        Mention.objects.update(status=Status.SHOWN)
        self.assertEqual(self.second("https://brid.gy/comment/2"), Status.WAITING)
        self.assertEqual(self.second("https://bsky.brid.gy/1"), Status.WAITING)
        Mention.objects.update(status=Status.SHOWN)
        self.assertEqual(self.second("https://bsky.brid.gy/2"), Status.WAITING)


class BlockedHostTest(MentionCase):
    def setUp(self):
        super().setUp()
        BlockedHost.objects.create(site=self.site, host="eve.example")

    def test_a_blocked_site_is_refused_without_a_visit(self):
        for source in (SOURCE, "https://blog.eve.example/a/", "https://www.EVE.example/a/"):
            with self.subTest(source):
                self.assertEqual(self.send(source).status_code, 400)
        self.assertEqual(self.visits, [])
        self.assertFalse(Mention.objects.exists())

    def test_others_get_through(self):
        for source in ("https://noteve.example/", "https://eve.example.org/a/"):
            with self.subTest(source):
                self.write(url=source)
                self.assertEqual(self.send(source).status_code, 202)
        self.assertEqual(Mention.objects.count(), 2)

    def test_a_blocked_www_host(self):
        BlockedHost.objects.update(host="www.eve.example")
        hosts = {"www.eve.example": 400, "eve.example": 400, "blog.eve.example": 202}
        for host, status in hosts.items():
            with self.subTest(host=host):
                self.assertEqual(self.send(f"https://{host}/a/").status_code, status)

    def test_a_redirect_to_a_blocked_site(self):
        source = "https://short.example/a/"
        self.write(url=source, final=SOURCE)
        self.send(source)
        self.assertEqual(self.visits, [source])
        self.assertFalse(Mention.objects.exists())

    def test_a_block_belongs_to_one_site(self):
        BlockedHost.objects.update(site=self.other)
        self.send()
        self.assertTrue(Mention.objects.exists())

    def test_a_site_blocked_before_the_check(self):
        mention = Mention.objects.create(
            site=self.site,
            post=self.post,
            source=SOURCE,
            target=self.target,
            host="eve.example",
            requested_at=timezone.now(),
        )
        self.write(final="https://elsewhere.example/a/")

        mentions.check_mention.func(mention.pk)

        self.assertFalse(Mention.objects.exists())


class LimitTest(MentionCase):
    def test_strangers_cannot_keep_the_server_busy(self):
        with mock.patch.object(mentions, "PER_SITE_AND_HOUR", 2):
            codes = [self.send(f"https://e{n}.example/").status_code for n in range(3)]
        self.assertEqual((codes, len(self.visits)), ([202, 202, 429], 2))

        HourlyCount.objects.update(hour=F("hour") - timedelta(hours=1))
        with mock.patch.object(mentions, "PER_SITE_AND_HOUR", 2):
            self.assertEqual(self.send().status_code, 202)

    def test_unchecked_ones_disappear(self):
        self.send()
        Mention.objects.create(site=self.site, post=self.post, source="https://eve.example/lost/")
        yesterday = timezone.now() - timedelta(days=2)
        Mention.objects.update(received_at=yesterday)
        tasks.prune_unchecked_mentions.call()
        self.assertEqual(Mention.objects.get().source, SOURCE)


class ShownTest(MentionCase):
    def mention(self, name: str, kind: str = "reply", status: str = Status.SHOWN, **fields):
        url = f"https://eve.example/{name}"
        return Mention.objects.create(
            **{"site": self.site, "post": self.post, "source": url, "url": url} | fields,
            host="eve.example",
            author_name=name,
            kind=kind,
            status=status,
        )

    def page(self, theme: str = "default") -> str:
        self.site.theme = theme
        self.site.save()
        return self.get(f"/{self.post.address}/").content.decode()

    def test_readers_see_what_is_approved(self):
        self.assertNotIn('id="mentions"', self.page())
        for status in (Status.NEW, Status.WAITING, Status.HIDDEN):
            self.mention(f"Secret {status}", status=status)
        self.assertNotIn("Secret", self.page())

        now = timezone.now()
        self.mention("Late", text="Second", published_at=now)
        self.mention("Early", text="First", published_at=now - timedelta(days=1))
        self.mention("Bo", "like")
        self.mention("Cy", "like")
        self.mention("Di", "repost")
        for theme in SHIPPED_THEMES:
            with self.subTest(theme):
                html = self.page(theme)
                self.assertLess(html.index("First"), html.index("Second"))
                self.assertIn("Liked by", html)
                link = '<a href="https://eve.example/Di" rel="nofollow ugc">Di</a>'
                self.assertInHTML(link, html)

    def test_a_page_and_another_post(self):
        page = self.published(Page, draft__title="About", slug="about")
        self.mention("Eve", post=None, page=page)
        self.assertContains(self.get("/about/"), 'id="mentions"')
        self.assertNotIn('id="mentions"', self.page())

    def test_the_words_of_a_stranger_stay_text(self):
        self.mention("<b>Eve</b>", text="<script>alert(1)</script>", title="{{ site.name }}")
        for theme in SHIPPED_THEMES:
            with self.subTest(theme):
                html = self.page(theme)
                self.assertNotIn("<b>Eve", html)
                self.assertNotIn("<script>alert", html)
                self.assertIn("{{ site.name }}", html)
