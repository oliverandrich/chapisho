# SPDX-License-Identifier: AGPL-3.0-or-later
"""Replies, favourites and boosts that the worker collects from Mastodon."""

from datetime import timedelta
from email.message import Message
from typing import Any
from unittest import mock
from urllib.parse import parse_qs

from django.urls import reverse
from django.utils import timezone

from chapisho import blog, outbound, reactions
from chapisho.mastodon import replace_account
from chapisho.mentions import trusts
from chapisho.models import BlockedHost, MastodonAccount, MastodonStatus, Mention, Post
from tests.test_crossposting import HOST, Server, SharingCase
from tests.test_writing import Role

Kind, Status = Mention.Kind, Mention.Status
EVE = "@eve@other.example"
MENTIONS = "/sites/ada/mentions/"


def account(name: str) -> dict[str, Any]:
    """Of another server, unless it is the one of the blog."""

    if name == "ada":
        return {
            "id": "1",
            "acct": "ada",
            "username": "ada",
            "display_name": "Ada",
            "url": f"https://{HOST}/@ada",
            "emojis": [],
        }
    return {
        "id": f"9{len(name)}{ord(name[0])}",
        "acct": f"{name}@other.example",
        "username": name,
        "display_name": f"{name.title()} :cat:",
        "url": f"https://other.example/@{name}",
        "emojis": [{"shortcode": "cat"}],
    }


class Mastodon(Server):
    """Also knows what others do with the statuses."""

    def __init__(self) -> None:
        super().__init__()
        self.replies: dict[str, dict[str, Any]] = {}
        self.people: dict[str, list[str]] = {"favourited_by": [], "reblogged_by": []}
        self.notifications: list[dict[str, Any]] = []

    def request(self, url: str, *, token: str = "", **options: Any) -> outbound.Answer:
        if token:
            return super().request(url, token=token, **options)
        # The API answers a visitor too, but with no page.
        return outbound.Answer(url, 200, Message(), b"{}")

    def reply(self, name: str, text: str, to: str = "100", **fields: Any) -> str:
        number = str(200 + len(self.replies))
        self.replies[number] = {
            "id": number,
            "url": f"https://other.example/@{name}/{number}",
            "uri": f"https://other.example/users/{name}/statuses/{number}",
            "in_reply_to_id": to,
            "visibility": "public",
            "spoiler_text": "",
            "created_at": timezone.now().isoformat(),
            "content": f'<p><a href="#">@<span>ada</span></a> {text}</p>',
            "account": account(name),
        } | fields
        self.notify("mention", name, self.replies[number])
        return number

    def notify(self, kind: str, name: str, status: Any) -> None:
        number = str(1000 + len(self.notifications))
        found = {"id": number, "type": kind, "account": account(name), "status": status}
        self.notifications.append(found)

    def react(self, kind: str, name: str) -> None:
        path = {"favourite": "favourited_by", "reblog": "reblogged_by"}[kind]
        self.people[path].append(name)
        self.notify(kind, name, {"id": "100"})

    def answer(self, method: str, parts: Any, data: Any, headers: Any) -> tuple[int, Any]:
        path = parts.path.removeprefix("/api/v1/")
        if method != "GET":
            return super().answer(method, parts, data, headers)
        if path == "notifications":
            query = parse_qs(parts.query)
            assert set(query["types[]"]) == {"mention", "favourite", "reblog"}
            found = self.notifications
            if "min_id" in query:
                found = [each for each in found if int(each["id"]) > int(query["min_id"][0])]
                found = found[: int(query["limit"][0])]
            else:
                found = found[-int(query["limit"][0]) :]
            return 200, found[::-1]
        if path == "statuses/100" and "100" in self.statuses:
            return 200, self.shown("100")
        if path == "statuses/100/context" and "100" in self.statuses:
            return 200, {"ancestors": [], "descendants": list(self.replies.values())}
        if path in {"statuses/100/favourited_by", "statuses/100/reblogged_by"}:
            return 200, [account(name) for name in self.people[path.split("/")[-1]]]
        if path.startswith("statuses/2") and "/" not in path[9:]:
            found = self.replies.get(path[9:])
            return (200, found) if found else (404, {})
        return super().answer(method, parts, data, headers)


class ReactionCase(SharingCase):
    def setUp(self):
        super().setUp()
        self.server = Mastodon()
        self.enterContext(mock.patch.object(outbound, "request", self.server.request))
        self.post = self.share()
        # Remembers where the notifications of the account begin.
        self.collect()

    def collect(self, *, later: timedelta = timedelta()) -> None:
        now = timezone.now() + later
        with mock.patch.object(timezone, "now", return_value=now):
            with self.captureOnCommitCallbacks(execute=True):
                reactions.collect_reactions.func()

    def look(self) -> None:
        """Look at the statuses themselves, whatever their turn."""

        self.server.notifications.clear()
        MastodonStatus.objects.update(look_at=None)
        self.collect()

    def found(self, **fields: Any) -> list[tuple[str, str, str]]:
        found = Mention.objects.filter(**fields).order_by("pk")
        return list(found.values_list("kind", "author_name", "status"))


class NotificationTest(ReactionCase):
    def test_a_reply_waits_for_an_approval(self):
        self.server.reply("eve", "Nice <b>picture</b>")
        self.collect()
        mention = Mention.objects.get()
        self.assertEqual((mention.kind, mention.status), (Kind.REPLY, Status.WAITING))
        self.assertEqual((mention.author_name, mention.text), ("Eve", "Nice picture"))
        self.assertEqual((mention.person, mention.host), (EVE, "other.example"))
        self.assertEqual(mention.url, "https://other.example/@eve/200")
        self.assertEqual(mention.post, self.post)
        self.assertIsNotNone(mention.published_at)

    def test_favourites_and_boosts_count_at_once(self):
        self.server.react("favourite", "eve")
        self.server.react("reblog", "eve")
        self.collect()
        expected = [(Kind.LIKE, "Eve", Status.SHOWN), (Kind.REPOST, "Eve", Status.SHOWN)]
        self.assertEqual(self.found(), expected)
        self.assertEqual(Mention.objects.first().url, "https://other.example/@eve")  # ty: ignore

    def test_nothing_private(self):
        for visibility in ("private", "direct"):
            self.server.reply("eve", "Secret", visibility=visibility)
        self.server.reply("bob", "Quiet", visibility="unlisted")
        self.collect()
        self.look()
        self.assertEqual(self.found(), [(Kind.REPLY, "Bob", Status.WAITING)])

    def test_each_notification_is_read_once(self):
        self.server.reply("eve", "One")
        self.collect()
        Mention.objects.all().delete()
        MastodonStatus.objects.update(look_at=timezone.now() + timedelta(days=1))
        self.collect()
        self.assertEqual(self.found(), [])

    def test_more_than_one_page(self):
        with mock.patch.object(reactions, "PER_PAGE", 2):
            for number in range(5):
                self.server.reply("eve", f"Number {number}")
            MastodonStatus.objects.update(look_at=timezone.now() + timedelta(days=1))
            self.collect()
        self.assertEqual(Mention.objects.count(), 5)

    def test_a_mention_elsewhere_is_no_reply(self):
        self.server.reply("eve", "Hello", to="999")
        self.server.reply("eve", "Hello", in_reply_to_id=None)
        self.server.notify("favourite", "eve", {"id": "999"})
        MastodonStatus.objects.update(look_at=timezone.now() + timedelta(days=1))
        self.collect()
        self.assertEqual(self.found(), [])

    def test_a_server_that_fails_loses_nothing(self):
        self.server.reply("eve", "One")
        self.server.failures = {"GET /api/v1/notifications": 503}
        self.collect()
        self.server.failures = {}
        self.collect()
        self.assertEqual(len(self.found()), 1)

    def test_strange_answers_break_nothing(self):
        self.server.reply("eve", "One", account=None)
        self.server.reply("eve", "Two", url="javascript:alert(1)", uri="x")
        self.server.reply("eve", "Three\x00", spoiler_text=None)
        self.server.notifications.append({"id": "1500", "type": "mention"})
        self.server.reply("bob", "Four")
        self.server.notifications[-1]["id"] = "1501"
        self.collect()
        self.assertIn((Kind.REPLY, "Bob", Status.WAITING), self.found())
        self.assertFalse(Mention.objects.filter(url__startswith="java").exists())

    def test_an_endless_handle_holds_nobody_up(self):
        long = account("eve") | {"acct": f"{'e' * 300}@other.example"}
        self.server.reply("eve", "One", account=long)
        self.server.reply("bob", "Two")
        self.collect()
        self.assertEqual(self.found(), [(Kind.REPLY, "Bob", Status.WAITING)])

    def test_a_refused_access_is_shown_until_it_works_again(self):
        self.server.failures = {"GET /api/v1/notifications": 401}
        self.collect()
        self.sign_in(Role.ADMIN)
        page = reverse("mastodon_settings", args=["ada"])
        self.assertContains(self.client.get(page), "no longer accepts")
        self.server.failures = {}
        self.collect()
        self.assertNotContains(self.client.get(page), "no longer accepts")


class LookTest(ReactionCase):
    def test_replies_to_replies(self):
        first = self.server.reply("eve", "One")
        self.server.reply("bob", "Two", to=first)
        self.look()
        eve, bob = Mention.objects.order_by("pk")
        self.assertEqual((eve.answers, bob.answers), ("", eve.source))

    def test_an_answer_of_the_blog_is_shown(self):
        first = self.server.reply("eve", "One")
        self.server.reply("ada", "Thanks", to=first)
        self.look()
        self.assertIn((Kind.REPLY, "Ada", Status.SHOWN), self.found())

    def test_a_changed_reply(self):
        number = self.server.reply("eve", "One")
        self.look()
        self.server.replies[number]["content"] = "<p>Better</p>"
        self.look()
        self.assertEqual(Mention.objects.get().text, "Better")

    def test_a_deleted_reply_disappears(self):
        number = self.server.reply("eve", "One")
        self.server.reply("bob", "Two")
        self.look()
        del self.server.replies[number]
        self.look()
        self.assertEqual(self.found(), [(Kind.REPLY, "Bob", Status.WAITING)])

    def test_a_reply_that_becomes_private_disappears(self):
        number = self.server.reply("eve", "One")
        self.look()
        self.server.replies[number]["visibility"] = "private"
        self.look()
        self.assertEqual(self.found(), [])

    def test_a_reply_that_the_thread_leaves_out_stays(self):
        # A server shortens long threads.
        self.server.reply("eve", "One")
        self.look()
        answer = self.server.answer

        def shorten(method: str, parts: Any, *others: Any) -> tuple[int, Any]:
            if parts.path.endswith("/context"):
                return 200, {"ancestors": [], "descendants": []}
            return answer(method, parts, *others)

        with mock.patch.object(self.server, "answer", shorten):
            self.look()
        self.assertEqual(len(self.found()), 1)

    def test_withdrawn_favourites_disappear(self):
        self.server.react("favourite", "eve")
        self.server.react("favourite", "bob")
        self.server.react("reblog", "eve")
        self.look()
        self.assertEqual(len(self.found()), 3)
        self.server.people["favourited_by"].remove("eve")
        self.look()
        self.assertEqual(self.found(kind=Kind.LIKE), [(Kind.LIKE, "Bob", Status.SHOWN)])

        # A full page may leave somebody out.
        with mock.patch.object(reactions, "PER_LIST", 1):
            self.server.people["favourited_by"] = ["eve"]
            self.look()
        self.assertEqual(len(self.found(kind=Kind.LIKE)), 2)

    def test_one_strange_person_holds_nobody_up(self):
        self.server.react("favourite", "eve")
        self.server.react("favourite", "bob")
        self.server.react("reblog", "cleo")
        self.look()

        answer = self.server.answer

        def garble(method: str, parts: Any, *others: Any) -> tuple[int, Any]:
            status, found = answer(method, parts, *others)
            if parts.path.endswith("/favourited_by"):
                # The first one is still there, so its favourite stays.
                found = [found[0] | {"url": None}, account("dan")]
            return status, found

        with mock.patch.object(self.server, "answer", garble):
            self.server.people["reblogged_by"] = []
            self.look()
        names = [found[1] for found in self.found()]
        self.assertEqual(names, ["Eve", "Dan"])

    def test_replies_stay_when_the_status_is_gone(self):
        self.server.reply("eve", "One")
        self.look()
        del self.server.statuses["100"]
        self.look()
        self.assertEqual(len(self.found()), 1)
        self.assertEqual(self.status().problem, MastodonStatus.Problem.GONE)
        calls = len(self.server.calls)
        self.collect(later=timedelta(days=30))
        self.assertNotIn("GET /api/v1/statuses/100", self.server.calls[calls:])

    def test_replies_stay_when_the_post_is_withdrawn(self):
        self.server.reply("eve", "One")
        self.look()
        self.act(self.post, "draft")
        self.assertFalse(MastodonStatus.objects.exists())
        self.assertEqual(len(self.found()), 1)

    def test_older_posts_have_their_turn_less_often(self):
        def looks(days: int) -> int:
            published = timezone.now() - timedelta(days=days)
            Post.objects.filter(pk=self.post.pk).update(published_at=published)
            MastodonStatus.objects.update(look_at=None)
            calls = len(self.server.calls)
            for hour in range(48):
                self.collect(later=timedelta(hours=hour))
            return self.server.calls[calls:].count("GET /api/v1/statuses/100/context")

        numbers = [looks(days) for days in (0, 5, 30, 200)]
        self.assertEqual(numbers, sorted(numbers, reverse=True))
        self.assertEqual(numbers[0], 48)
        self.assertEqual(numbers[-1], 1)

    def test_only_a_change_drops_the_page(self):
        self.server.reply("eve", "One")
        self.server.react("favourite", "bob")
        self.look()
        Mention.objects.update(status=Status.SHOWN)
        version = Post.objects.get(pk=self.post.pk).page_version
        self.look()
        self.assertEqual(Post.objects.get(pk=self.post.pk).page_version, version)
        self.server.react("favourite", "cleo")
        self.look()
        self.assertNotEqual(Post.objects.get(pk=self.post.pk).page_version, version)


class PersonTest(ReactionCase):
    def change(self, mention: Mention, action: str):
        return self.client.post(f"{MENTIONS}{mention.pk}/", {"action": action}, follow=True)

    def test_an_approval_holds_for_the_person_alone(self):
        self.server.reply("eve", "One")
        self.look()
        response = self.change(Mention.objects.get(), "show")
        self.assertContains(response, f"New mentions from {EVE} appear at once.")

        self.server.reply("eve", "Two")
        self.server.reply("bob", "Three")
        self.look()
        expected = [("Eve", Status.SHOWN), ("Eve", Status.SHOWN), ("Bob", Status.WAITING)]
        self.assertEqual([found[1:] for found in self.found()], expected)

        # Neither may another page of the server send webmentions that nobody checks.
        self.assertFalse(trusts(self.site, "other.example"))

    def test_a_favourite_is_no_approval(self):
        self.server.react("favourite", "eve")
        self.server.reply("eve", "One")
        self.look()
        self.assertEqual(self.found(kind=Kind.REPLY), [(Kind.REPLY, "Eve", Status.WAITING)])

    def test_a_block_holds_for_the_person_alone(self):
        self.server.reply("eve", "One")
        self.server.react("favourite", "eve")
        self.server.reply("bob", "Two")
        self.look()
        page = self.client.get(MENTIONS)
        self.assertContains(page, f"deletes 2 mentions from {EVE}")

        eve = Mention.objects.get(kind=Kind.REPLY, person=EVE)
        self.assertContains(self.change(eve, "block"), f"Blocked {EVE}.")
        self.assertEqual(BlockedHost.objects.get().host, EVE)
        self.server.reply("eve", "Three")
        self.look()
        self.assertEqual({found[1] for found in self.found()}, {"Bob"})

    def test_a_blocked_site_blocks_its_people(self):
        BlockedHost.objects.create(site=self.site, host="other.example")
        self.server.reply("eve", "One")
        self.server.react("favourite", "eve")
        self.look()
        self.assertEqual(self.found(), [])

    def test_what_somebody_deleted_does_not_return(self):
        self.server.reply("eve", "One")
        self.server.react("favourite", "eve")
        self.look()
        self.change(Mention.objects.get(kind=Kind.REPLY), "delete")
        selection = {"selected": [Mention.objects.get(kind=Kind.LIKE).pk], "action": "delete"}
        self.client.post(f"{MENTIONS}selected/", selection)
        self.look()
        self.assertFalse(Mention.objects.all().checked().exists())
        # Nothing about the person is left.
        for left in Mention.objects.all():
            self.assertEqual((left.author_name, left.person, left.text, left.url), ("",) * 4)

    def test_a_webmention_reaches_no_reply(self):
        self.server.reply("eve", "One")
        self.look()
        mention = Mention.objects.get()
        address = f"https://ada.example/{Post.objects.get(pk=self.post.pk).address}/"
        for source in (mention.source, f"https://{HOST}/api/v1/statuses/200"):
            data = {"source": source, "target": address}
            answer = self.client.post("/webmention/", data, headers={"host": "ada.example"})
            self.assertEqual(answer.status_code, 202 if source.startswith("https:") else 400)
        self.assertTrue(Mention.objects.filter(pk=mention.pk, text="One").exists())

    def test_many_favourites_leave_room_for_the_replies(self):
        self.server.reply("eve", "One")
        self.look()
        Mention.objects.update(status=Status.SHOWN)
        with mock.patch.object(blog, "MENTIONS_LENGTH", 2):
            for name in ("bob", "cleo", "dan"):
                self.server.react("favourite", name)
            self.look()
            data = blog.mention_data(Post.objects.get(pk=self.post.pk))
        self.assertEqual([len(data[name]) for name in ("replies", "likes")], [1, 2])

    def test_another_account_begins_anew(self):
        self.assertEqual(self.account_now().notified_id, "0")
        fields = {"server": HOST, "username": "bob", "token": self.account.token}
        self.account.is_refused = True
        self.account.save()
        replace_account(self.site, fields)
        account = self.account_now()
        self.assertEqual((account.notified_id, account.is_refused), ("", False))

    def account_now(self) -> MastodonAccount:
        return MastodonAccount.objects.get(site=self.site)

    def test_a_hidden_one_stays_hidden(self):
        self.server.reply("eve", "One")
        self.look()
        self.change(Mention.objects.get(), "hide")
        self.look()
        self.assertEqual(self.found(), [(Kind.REPLY, "Eve", Status.HIDDEN)])

    def test_a_content_warning_covers_the_text(self):
        self.server.reply("eve", "The butler", spoiler_text="The end of a film")
        self.look()
        self.assertContains(self.client.get(MENTIONS), "The end of a film")
        self.change(Mention.objects.get(), "show")
        slug = Post.objects.get(pk=self.post.pk).address
        page = self.client.get(f"/{slug}/", headers={"host": "ada.example"}).content.decode()
        covered = page[page.index("<details") : page.index("</details>")]
        self.assertIn("The end of a film", covered)
        self.assertIn("The butler", covered)
