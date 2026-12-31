# SPDX-License-Identifier: AGPL-3.0-or-later
"""The blog tells other sites about its links, their changes and their end."""

from datetime import timedelta
from email.message import Message
from unittest import mock

from django.db.models import F
from django.test import SimpleTestCase
from django.utils import timezone

from chapisho import announcing, outbound
from chapisho.models import Domain, Page, Post, SentMention
from chapisho.outbound import Answer
from tests.entries import make_entry
from tests.test_blog import BlogCase

EVE = "https://eve.example/walk/"
BOB = "https://bob-writes.example/"
ENDPOINT = "https://eve.example/webmention"


def linking(*urls: str) -> dict:
    links = [
        {"type": "link", "url": url, "children": [{"type": "text", "text": "x"}]} for url in urls
    ]
    block = {"type": "paragraph", "children": links}
    return {"root": {"type": "root", "children": [block]}}


class AnnouncingCase(BlogCase):
    def setUp(self):
        self.sent: list[tuple[str, str, str]] = []
        self.visits: list[str] = []
        self.status = 202
        self.page_status = 200
        self.head = f'<link rel="webmention" href="{ENDPOINT}">'

        patch = mock.patch.object(outbound, "request", self.request)
        patch.start()
        self.addCleanup(patch.stop)

    def request(self, url: str, *, data: dict | None = None, **options: object) -> Answer:
        headers = Message()
        if data is not None:
            self.sent.append((url, data["source"], data["target"]))
            return Answer(url, self.status, headers, b"")

        self.visits.append(url)
        headers["Content-Type"] = "text/html"
        return Answer(url, self.page_status, headers, self.head.encode())

    def post(self, *urls: str, model: type[Post | Page] = Post, **fields):
        entry = self.published(model, **fields)
        self.update(entry, *urls)
        return entry

    def update(self, entry: Post | Page, *urls: str) -> None:
        entry.draft.content = linking(*urls)
        entry.draft.save()
        entry.publish(entry.published_at)

    def run_schedule(self) -> list[str]:
        """The targets that got a message in this run."""

        self.sent.clear()
        announcing.announce_links.call()
        return sorted(target for _endpoint, _source, target in self.sent)

    def let_pass(self, time: timedelta) -> None:
        SentMention.objects.update(due_at=F("due_at") - time)


class AnnounceTest(AnnouncingCase):
    def test_a_page_restored_at_another_address_before_the_next_run(self):
        page = self.post(EVE, model=Page, slug="walk")
        self.run_schedule()

        page.refresh_from_db()
        page.trashed_at = timezone.now()
        page.save()
        self.published(Page, slug="walk")
        self.assertTrue(page.restore())
        self.assertEqual(self.run_schedule(), [EVE])
        self.assertIn(page.slug, self.sent[0][1])

    def test_a_link_is_announced_once(self):
        post = self.post(EVE, EVE)
        self.assertEqual(self.run_schedule(), [EVE])
        source = f"https://ada.example/{post.address}/"
        self.assertEqual(self.sent, [(ENDPOINT, source, EVE)])
        self.assertEqual(self.run_schedule(), [])

    def test_a_page_too(self):
        self.post(EVE, model=Page, slug="about")
        self.run_schedule()
        self.assertEqual(self.sent, [(ENDPOINT, "https://ada.example/about/", EVE)])

    def test_the_page_that_a_post_refers_to(self):
        post = self.post(BOB, reference=EVE, reference_kind="like")
        self.assertEqual(self.run_schedule(), sorted([BOB, EVE]))

        post.draft.reference = ""
        self.update(post, BOB)
        self.assertEqual(self.run_schedule(), sorted([BOB, EVE]))
        self.update(post, BOB)
        self.assertEqual(self.run_schedule(), [BOB])

    def test_what_is_never_announced(self):
        Domain.objects.create(site=self.site, host="old.example")
        self.post(
            "mailto:eve@eve.example", "/about/", "https://old.example/x/", "https://ada.example"
        )
        self.post(f"{EVE}{'x' * 1000}")
        code = {"type": "code", "children": linking(EVE)["root"]["children"]}
        post = self.published()
        post.draft.content = {"root": {"type": "root", "children": [code]}}
        post.draft.save()
        post.publish(post.published_at)
        self.assertEqual((self.run_schedule(), self.visits), ([], []))

    def test_drafts_and_planned_posts_wait(self):
        draft = make_entry(Post, site=self.site, draft__title="Draft", draft__content=linking(EVE))
        planned = self.post(EVE, date=timezone.now() + timedelta(hours=1))
        self.assertEqual(self.run_schedule(), [])

        date = timezone.now() - timedelta(minutes=1)
        Post.objects.filter(pk=planned.pk).update(published_at=date, updated_at=date)
        self.assertEqual(self.run_schedule(), [EVE])
        draft.publish()
        self.assertEqual(self.run_schedule(), [EVE])

    def test_a_blog_without_a_domain_waits_for_one(self):
        Domain.objects.filter(site=self.site).update(is_primary=False)
        self.post(EVE)
        self.assertEqual(self.run_schedule(), [])
        Domain.objects.filter(site=self.site).update(is_primary=True)
        self.assertEqual(self.run_schedule(), [EVE])

    def test_a_strange_node_stops_nobody(self):
        """The renderer never reads the children of a text, so it admits anything there."""

        strange = self.published()
        content = linking(BOB)
        content["root"]["children"].append(
            {"type": "paragraph", "children": [{"type": "text", "text": "x", "children": 5}]}
        )
        strange.draft.content = content
        strange.draft.save()
        strange.publish(strange.published_at)
        self.post(EVE)
        self.assertEqual(self.run_schedule(), sorted([BOB, EVE]))


class ChangeTest(AnnouncingCase):
    def setUp(self):
        super().setUp()
        self.entry = self.post(EVE, BOB)
        self.run_schedule()

    def test_an_update_reaches_all_and_a_removed_link_once_more(self):
        self.update(self.entry, EVE)
        self.assertEqual(self.run_schedule(), sorted([BOB, EVE]))
        self.update(self.entry, EVE)
        self.assertEqual(self.run_schedule(), [EVE])

    def test_an_unpublished_change_reaches_nobody(self):
        self.entry.refresh_from_db()
        self.entry.draft.content = linking()
        self.entry.draft.save()
        self.assertEqual(self.run_schedule(), [])

    def test_a_new_address_keeps_the_one_that_others_know(self):
        source = self.entry.address
        self.entry.take_address("elsewhere")
        self.update(self.entry, EVE, BOB)
        self.run_schedule()
        self.assertEqual({sent[1] for sent in self.sent}, {f"https://ada.example/{source}/"})

    def test_an_address_that_leads_elsewhere_now_is_replaced(self):
        page = self.post(EVE, model=Page, slug="about")
        self.run_schedule()
        page.draft.slug = "info"
        page.publish(page.published_at)
        self.run_schedule()
        self.assertEqual(self.sent[0][1], "https://ada.example/about/")

        self.published(Page, slug="about")
        self.update(page, EVE)
        self.run_schedule()
        self.assertEqual(self.sent[0][1], "https://ada.example/info/")

    def test_the_limit_forgets_no_announced_link(self):
        with mock.patch.object(announcing, "MAX_TARGETS", 2):
            self.update(self.entry, "https://a.example/", EVE, BOB, "https://z.example/")
            self.assertEqual(self.run_schedule(), sorted([BOB, EVE]))
            self.update(self.entry, "https://a.example/", EVE)
            self.assertEqual(self.run_schedule(), sorted(["https://a.example/", BOB, EVE]))

    def test_the_limit_never_leaves_out_the_reference(self):
        self.entry.draft.reference = "https://a.example/"
        with mock.patch.object(announcing, "MAX_TARGETS", 2):
            self.update(self.entry, EVE, BOB, "https://z.example/")
            self.assertEqual(self.run_schedule(), sorted(["https://a.example/", BOB, EVE]))

    def test_a_withdrawn_post_says_that_it_is_gone(self):
        path = f"/{self.entry.address}/"
        Post.objects.update(status="draft")
        self.assertEqual(self.run_schedule(), sorted([BOB, EVE]))
        self.assertEqual(self.run_schedule(), [])
        self.assertEqual(self.get(path).status_code, 410)
        self.assertEqual(self.get(path, "bob.example").status_code, 404)

        self.update(self.entry, EVE)
        self.assertEqual(self.get(path).status_code, 200)
        self.assertEqual(self.run_schedule(), sorted([BOB, EVE]))
        self.assertEqual(self.run_schedule(), [])

    def test_a_deleted_post_too(self):
        path = f"/{self.entry.address}/"
        self.entry.delete()
        self.assertEqual(self.run_schedule(), sorted([BOB, EVE]))
        self.assertEqual(self.get(path).status_code, 410)
        self.assertEqual(self.run_schedule(), [])


class RepeatTest(AnnouncingCase):
    def test_a_site_that_is_down_gets_more_messages_later(self):
        self.status = 503
        self.post(EVE)
        self.assertEqual(self.run_schedule(), [EVE])
        self.assertEqual(self.run_schedule(), [])
        for wait in announcing.WAITS:
            self.let_pass(wait)
            self.assertEqual(self.run_schedule(), [EVE])
        self.let_pass(timedelta(days=30))
        self.assertEqual(self.run_schedule(), [])

    def test_a_busy_page_is_asked_again(self):
        self.page_status, self.head = 429, ""
        self.post(EVE)
        self.run_schedule()
        self.let_pass(announcing.WAITS[0])
        self.run_schedule()
        self.assertEqual(self.visits, [EVE, EVE])

    def test_a_refusal_is_final(self):
        self.status = 400
        self.post(EVE)
        self.run_schedule()
        self.let_pass(timedelta(days=30))
        self.assertEqual(self.run_schedule(), [])

    def test_a_page_without_an_endpoint_gets_nothing(self):
        self.head = "<p>rel=webmention</p>"
        self.post(EVE)
        self.assertEqual((self.run_schedule(), self.visits), ([], [EVE]))
        self.let_pass(timedelta(days=30))
        self.run_schedule()
        self.assertEqual(self.visits, [EVE])

    def test_a_change_during_the_message_is_sent_as_well(self):
        entry = self.post(EVE)

        def change(url: str, **options: object) -> Answer:
            if "data" not in options and len(self.visits) == 0:
                self.update(entry, EVE)
                announcing.note_links(Post, entry.pk)
            return self.request(url, **options)  # ty: ignore[invalid-argument-type]

        with mock.patch.object(outbound, "request", change):
            self.run_schedule()
        self.assertEqual(self.run_schedule(), [EVE])


class EndpointTest(SimpleTestCase):
    def find(self, body: str = "", *links: str, kind: str = "text/html") -> str | None:
        headers = Message()
        headers["Content-Type"] = kind
        for link in links:
            headers["Link"] = link
        answer = Answer("https://eve.example/a/b?c", 200, headers, body.encode())
        with mock.patch.object(outbound, "request", return_value=answer):
            return announcing.find_endpoint("https://eve.example/start")

    def test_every_way_to_name_it(self):
        end = "https://eve.example/end"
        for body, links, endpoint in (
            ('<link rel="webmention" href="/end">', (), end),
            ('<a href="/end" rel="nofollow WebMention">x</a>', (), end),
            ('<link rel="webmention"><a rel=webmention href="/end">', (), end),
            ('<link rel="webmention" href="">', (), "https://eve.example/a/b?c"),
            ('<link rel="webmention" href="/x">', ("</end>; rel=webmention",), end),
            ("", ('</x>; rel="next", </end>; title="a, b"; rel="x webmention"',), end),
            ('<base href="/"><link rel="webmention" href="end">', (), end),
            ('<base href="/b/"><p>', ("<end>; rel=webmention",), "https://eve.example/a/end"),
            ("", ("</w\u00c3\u00a9b>; rel=webmention",), "https://eve.example/w\u00e9b"),
            ("", ("</x>; rel=next", "</end>;rel='webmention'"), None),
            ("", ("</x>; rel=next", "<../end?q=1>;REL=webmention"), "https://eve.example/end?q=1"),
            ('<!-- <link rel="webmention" href="/x"> -->', (), None),
            ('<link rel="not-webmention" href="/x">', (), None),
            ("", ("<" * 60_000, "<a>;" * 15_000), None),
        ):
            with self.subTest(body or str(links)[:50]):
                self.assertEqual(self.find(body, *links), endpoint)

        body = '<link rel="webmention" href="/end">'
        self.assertEqual(self.find(body, kind="application/xhtml+xml"), end)
        self.assertIsNone(self.find(body, kind="text/plain"))
