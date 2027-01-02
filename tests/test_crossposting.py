# SPDX-License-Identifier: AGPL-3.0-or-later
"""Posts that the worker shares on Mastodon, from the form in the studio to the server."""

import json
import re
from datetime import timedelta
from email.message import Message
from typing import Any
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from django.urls import reverse
from django.utils import timezone

from tests.entries import update_draft
from chapisho import crossposting, encryption, mastodon, outbound, tasks
from chapisho.models import Domain, MastodonAccount, MastodonStatus, Page, Post, Site
from chapisho.outbound import Answer
from chapisho.status_text import weight
from tests.test_publishing import PublishingCase
from tests.test_writing import Role, written
from tests.utils import image_file, stored_image

HOST = "social.example"
Problem = MastodonStatus.Problem


class Server:
    """Keeps statuses and media as Mastodon does."""

    def __init__(self) -> None:
        self.statuses: dict[str, dict[str, Any]] = {}
        self.media: dict[str, bytes] = {}
        self.keys: dict[str, str] = {}
        self.calls: list[str] = []
        # The status code that the next requests for a path get.
        self.failures: dict[str, int] = {}
        self.found: list[dict] = []
        self.is_lost = False
        # GoToSocial ignores the key of a request.
        self.knows_keys = True
        self.created: dict[str, str] = {}

    def request(
        self, url: str, *, data: Any = None, method: str = "", headers=None, token="", **_options
    ) -> Answer:
        parts = urlsplit(url)
        if parts.netloc != HOST:
            # The page that a post answers. Its title is of no interest here.
            raise TimeoutError
        assert token == "token", url  # noqa: S105
        method = method or ("GET" if data is None else "POST")
        self.calls.append(f"{method} {parts.path}")
        for path, status in self.failures.items():
            if f"{method} {parts.path}".startswith(path):
                if not status:
                    raise TimeoutError
                return Answer(url, status, Message(), b"{}")

        status, body = self.answer(method, parts, data, headers or {})
        if self.is_lost:
            raise TimeoutError
        return Answer(url, status, Message(), json.dumps(body).encode())

    def answer(self, method: str, parts: Any, data: Any, headers: Any) -> tuple[int, Any]:
        number = parts.path.rpartition("/")[2]
        match method, parts.path:
            case "GET", "/api/v1/accounts/verify_credentials":
                return 200, {"id": "1"}
            case "GET", "/api/v1/accounts/1/statuses":
                return 200, [self.shown(number) for number in reversed(self.statuses)]
            case "GET", path if path.endswith("/source"):
                number = path.split("/")[-2]
                return 200, {"id": number, "text": self.statuses[number]["status"]}
            case "GET", "/api/v2/search":
                assert parse_qs(parts.query)["resolve"] == ["true"]
                return 200, {"statuses": self.found}
            case "POST", "/api/v2/media":
                number = str(len(self.media) + 1)
                self.media[number] = data
                return 200, {"id": number, "url": "https://x.example/"}
            case "POST", "/api/v1/statuses":
                key = headers["Idempotency-Key"] if self.knows_keys else str(len(self.keys))
                if key not in self.keys:
                    self.keys[key] = str(100 + len(self.keys))
                    self.statuses[self.keys[key]] = data
                    self.created[self.keys[key]] = timezone.now().isoformat()
                return 200, self.shown(self.keys[key])
            case "PUT", _ if number in self.statuses:
                self.statuses[number] = data
                return 200, self.shown(number)
            case "DELETE", _ if number in self.statuses:
                del self.statuses[number]
                return 200, {}
        return 404, {}

    def shown(self, number: str) -> dict[str, Any]:
        images = self.statuses[number].get("media_ids[]", [])
        return {
            "id": number,
            "url": f"https://{HOST}/@ada/{number}",
            "created_at": self.created[number],
            "media_attachments": [{"id": image} for image in images],
        }

    @property
    def texts(self) -> list[str]:
        return [status["status"] for status in self.statuses.values()]


class SharingCase(PublishingCase):
    # Of a class derived from Server in some tests.
    server: Any

    def setUp(self):
        Domain.objects.create(site=self.site, host="ada.example", is_primary=True)
        self.account = MastodonAccount.objects.create(
            site=self.site,
            server=HOST,
            username="ada",
            token=encryption.encrypt("token"),
        )
        self.server = Server()
        self.enterContext(mock.patch.object(outbound, "request", self.server.request))
        self.sign_in(Role.EDITOR)

    def act(self, entry: Any, action: str, **fields: Any):
        with self.captureOnCommitCallbacks(execute=True):
            response = super().act(entry, action, **fields)
        entry.refresh_from_db()
        return response

    def share(self, **fields: Any) -> Post:
        post: Any = self.draft(kind="note", draft__title="", **fields)
        self.assertEqual(self.act(post, "publish", shares_on_mastodon="on").status_code, 302)
        return post

    def write(self, post: Post, text: str) -> None:
        update_draft(post, content=written(text))

    def run_schedule(self, *, later: timedelta = timedelta()) -> None:
        now = timezone.now() + later
        with mock.patch.object(timezone, "now", return_value=now):
            with self.captureOnCommitCallbacks(execute=True):
                crossposting.share_posts.func()

    def status(self) -> MastodonStatus:
        return MastodonStatus.objects.get()


class AccountTest(SharingCase):
    def test_only_the_same_account_has_a_status(self):
        def status(**fields: Any) -> MastodonStatus:
            values = {"site": self.site, "server": HOST, "username": "ada"} | fields
            return MastodonStatus.objects.create(**values)

        own = status()
        others = [
            status(username="bob"), status(server="other.example"), status(site=self.other_site),
        ]  # fmt: skip
        self.assertEqual(list(self.account.statuses()), [own])
        self.assertEqual(own.account, self.account)
        for other in others:
            with self.subTest(status=str(other.pk)):
                self.assertIsNone(other.account)


class PublishTest(SharingCase):
    def test_a_published_post_appears_at_once(self):
        self.share()
        self.assertEqual(self.server.texts, ["Text"])
        sent = self.server.statuses["100"]
        self.assertEqual((sent["visibility"], sent["language"]), ("public", "en"))
        status = self.status()
        self.assertEqual((status.status_id, status.url), ("100", f"https://{HOST}/@ada/100"))
        self.assertIsNone(status.due_at)

        self.run_schedule()
        self.assertEqual(self.server.calls.count("POST /api/v1/statuses"), 1)

    def test_the_rules_of_mastodon_hold_for_every_server(self):
        post: Any = self.draft(kind="note", draft__title="")
        self.write(post, "One sentence. " * 60)
        self.act(post, "publish", shares_on_mastodon="on")
        self.assertLessEqual(weight(self.server.texts[0]), 500)
        self.assertIn("https://ada.example/", self.server.texts[0])
        # GoToSocial would read the text as Markdown in some accounts.
        self.assertEqual(self.server.statuses["100"]["content_type"], "text/plain")

    def test_only_with_the_switch(self):
        self.act(self.draft(), "publish")
        self.run_schedule()
        self.assertEqual(self.server.calls, [])

    def test_a_draft_waits_for_its_publication(self):
        post: Any = self.draft()
        self.act(post, "save", shares_on_mastodon="on")
        self.run_schedule()
        self.assertEqual(self.server.calls, [])
        self.act(post, "publish", shares_on_mastodon="on")
        self.assertEqual(len(self.server.statuses), 1)

    def test_a_planned_post_appears_when_it_is_due(self):
        post: Any = self.draft()
        date = timezone.localtime(timezone.now() + timedelta(days=1))
        form = {"shares_on_mastodon": "on", "published_at": f"{date:%Y-%m-%dT%H:%M}"}
        self.act(post, "publish", **form)
        self.run_schedule()
        self.assertEqual(self.server.statuses, {})
        self.run_schedule(later=timedelta(days=1, minutes=1))
        self.assertEqual(len(self.server.statuses), 1)

    def test_what_not_everybody_may_find_stays_away(self):
        self.act(self.draft(), "publish", shares_on_mastodon="on", visibility="unlisted")
        Site.objects.filter(pk=self.site.pk).update(password="x")  # noqa: S106
        self.act(self.draft(), "publish", shares_on_mastodon="on")
        page = self.entry(Page, draft__content=written("Text"), slug="imprint")
        self.act(page, "publish", shares_on_mastodon="on")
        self.run_schedule()
        self.assertEqual(self.server.calls, [])

    def test_a_blog_without_a_domain_holds_nobody_up(self):
        other = MastodonAccount.objects.create(site=self.other_site, server=HOST, username="bob")
        # The one changed last comes first.
        for site in (self.site, other.site):
            post: Any = self.draft(kind="note", draft__title="", site=site, shares_on_mastodon=True)
            post.publish(timezone.now())
        with mock.patch.object(crossposting, "MAX_STATUSES", 1):
            self.run_schedule()
        self.assertEqual(self.server.texts, ["Text"])

    def test_a_photo_brings_its_image_and_the_description(self):
        image = stored_image(self.site, self.people[Role.EDITOR], image_file())
        image.alt = "Ein Boot"
        image.save()
        state = written("At sea")
        state["root"]["children"].append({"type": "image", "image": image.pk})
        post: Any = self.entry(kind="photo", draft__content=state)
        self.act(post, "publish", shares_on_mastodon="on")
        self.assertEqual(self.server.statuses["100"]["media_ids[]"], ["1"])
        self.assertIn(b"Ein Boot", self.server.media["1"])
        with image.file.open() as file:
            self.assertIn(file.read(), self.server.media["1"])

        # An edit names the image again, since the server removes it otherwise.
        update_draft(post, title="Boat")
        self.act(post, "publish")
        self.assertEqual(self.server.statuses["100"]["media_ids[]"], ["1"])
        self.assertEqual(len(self.server.media), 1)

    def test_a_real_answer(self):
        self.server.found = [{"id": "7", "account": {"acct": "eve@other.example"}}]
        fields = {"reference": "https://web.other.example/@eve/123", "reference_kind": "reply"}
        post: Any = self.draft(kind="note", draft__title="")
        self.act(post, "publish", shares_on_mastodon="on", **fields)
        sent = self.server.statuses["100"]
        self.assertEqual(sent["in_reply_to_id"], "7")
        self.assertEqual(sent["status"], "@eve@other.example Text")

    def test_an_answer_to_a_status_that_the_server_does_not_find(self):
        fields = {"reference": "https://other.example/@eve/123", "reference_kind": "reply"}
        post: Any = self.draft(kind="note", draft__title="")
        self.act(post, "publish", shares_on_mastodon="on", **fields)
        sent = self.server.statuses["100"]
        self.assertNotIn("in_reply_to_id", sent)
        self.assertEqual(sent["status"], "Text\n\nhttps://other.example/@eve/123")


class ChangeTest(SharingCase):
    def test_a_changed_text_changes_the_status(self):
        post = self.share()
        self.write(post, "Better")
        self.act(post, "publish")
        self.assertEqual(self.server.texts, ["Better"])
        # The same text again asks for nothing.
        calls = len(self.server.calls)
        self.act(post, "publish")
        self.assertNotIn("PUT /api/v1/statuses/100", self.server.calls[calls:])

    def test_a_text_of_ones_own_stays(self):
        post = self.share()
        self.act(post, "publish", mastodon_text="Mine")
        self.assertIn("Mine", self.server.texts[0])
        self.write(post, "Better")
        self.act(post, "publish", mastodon_text="Mine")
        self.assertEqual(self.server.calls.count("PUT /api/v1/statuses/100"), 1)

    def test_the_status_stays_in_the_trash_and_ends_with_the_post(self):
        post = self.share()
        self.act(post, "trash")
        self.run_schedule()
        self.assertEqual(self.server.texts, ["Text"])

        long_ago = timezone.now() - timedelta(days=31)
        Post.everything.filter(pk=post.pk).update(trashed_at=long_ago)
        tasks.empty_trash.func()
        self.run_schedule()
        self.assertEqual(self.server.statuses, {})
        self.assertFalse(MastodonStatus.objects.exists())

    def test_a_withdrawn_post_takes_its_status_along(self):
        tomorrow = timezone.localtime(timezone.now() + timedelta(days=1))
        for action, fields in (
            ("draft", {}),
            ("publish", {"visibility": "unlisted"}),
            ("publish", {"published_at": f"{tomorrow:%Y-%m-%dT%H:%M}"}),
        ):
            with self.subTest(action=action, fields=list(fields)):
                self.server.__init__()
                post = self.share()
                self.act(post, action, **fields)
                self.assertEqual(self.server.statuses, {})
                self.assertFalse(MastodonStatus.objects.exists())
                self.run_schedule()
                self.assertEqual(self.server.statuses, {})
                Post.objects.all().delete()

    def test_a_new_publication_shares_the_post_again(self):
        post = self.share()
        self.act(post, "draft")
        self.act(post, "publish", shares_on_mastodon="on")
        self.assertEqual(self.server.texts, ["Text"])
        self.assertNotEqual(self.status().status_id, "100")

    def test_a_withdrawal_is_repeated(self):
        post = self.share()
        self.server.failures = {"DELETE": 503}
        self.act(post, "draft")
        self.assertEqual(self.server.texts, ["Text"])
        self.server.failures = {}
        self.run_schedule(later=timedelta(minutes=2))
        self.assertEqual(self.server.statuses, {})
        self.assertFalse(MastodonStatus.objects.exists())

    def test_a_withdrawn_post_in_the_trash(self):
        post = self.share()
        self.server.failures = {"DELETE": 503}
        self.act(post, "draft")
        self.act(post, "trash")
        self.server.failures = {}
        self.run_schedule(later=timedelta(minutes=2))
        self.assertEqual(self.server.statuses, {})

    def test_a_withdrawal_while_another_worker_sends(self):
        for is_deleted in (False, True):
            with self.subTest(is_deleted=is_deleted):
                self.server.__init__()
                self.server.failures = {"POST /api/v1/statuses": 0}
                post = self.share()
                self.server.failures = {}
                if is_deleted:
                    post.delete()
                    self.run_schedule()
                else:
                    self.act(post, "draft")

                # The answer arrives only now.
                self.server.statuses["100"] = {"status": "Text"}
                self.server.created["100"] = timezone.now().isoformat()
                MastodonStatus.objects.update(status_id="100")
                self.run_schedule(later=timedelta(minutes=2))
                self.assertEqual(self.server.statuses, {})
                self.assertFalse(MastodonStatus.objects.exists())

    def test_a_password_of_the_blog_leaves_the_statuses(self):
        post = self.share()
        Site.objects.filter(pk=self.site.pk).update(password="x")  # noqa: S106
        self.act(post, "publish")
        self.assertEqual(self.server.texts, ["Text"])

    def test_somebody_deleted_the_status_there(self):
        post = self.share()
        self.server.statuses.clear()
        self.write(post, "Better")
        self.act(post, "publish")
        self.assertEqual(self.status().problem, Problem.GONE)
        self.run_schedule()
        self.assertEqual(self.server.statuses, {})

        Post.objects.filter(pk=post.pk).delete()
        self.run_schedule()
        self.assertFalse(MastodonStatus.objects.exists())

    def test_another_account_leaves_the_former_statuses_alone(self):
        post = self.share()
        MastodonAccount.objects.update(username="bob")
        calls = len(self.server.calls)
        self.write(post, "Better")
        self.act(post, "publish", shares_on_mastodon="on")
        Post.objects.filter(pk=post.pk).delete()
        self.run_schedule()
        self.assertEqual(self.server.calls[calls:], [])
        self.assertFalse(MastodonStatus.objects.exists())


class FailureTest(SharingCase):
    def test_a_server_that_is_down_for_some_minutes(self):
        self.server.failures = {"POST /api/v1/statuses": 503}
        self.share()
        self.assertEqual((self.status().problem, self.status().status_id), ("", ""))
        self.run_schedule()
        self.assertEqual(self.server.calls.count("POST /api/v1/statuses"), 1)

        self.server.failures = {}
        self.run_schedule(later=timedelta(minutes=2))
        self.assertEqual(self.server.texts, ["Text"])

    def lose_answers(self) -> Any:
        """The server creates statuses, but its answers get lost."""

        answer = self.server.answer

        def lose(method: str, parts: Any, *others: Any) -> tuple[int, Any]:
            found = answer(method, parts, *others)
            if (method, parts.path) == ("POST", "/api/v1/statuses"):
                raise TimeoutError
            return found

        return mock.patch.object(self.server, "answer", lose)

    def test_a_lost_answer_leads_to_no_second_status(self):
        for knows_keys in (True, False):
            with self.subTest(knows_keys=knows_keys):
                self.server.__init__()
                self.server.knows_keys = knows_keys
                with self.lose_answers():
                    self.share()
                self.run_schedule(later=timedelta(minutes=2))
                self.assertEqual(self.server.texts, ["Text"])
                self.assertEqual(self.status().status_id, "100")
                self.assertEqual(self.status().url, f"https://{HOST}/@ada/100")
                MastodonStatus.objects.all().delete()
                Post.objects.all().delete()

    def test_a_change_after_lost_answers_arrives(self):
        self.server.knows_keys = False
        with self.lose_answers():
            post = self.share()
            self.write(post, "Better")
            self.act(post, "publish", shares_on_mastodon="on")
        self.run_schedule(later=timedelta(minutes=2))
        self.assertEqual(self.server.texts, ["Better"])

    def test_a_change_between_two_attempts(self):
        # The first one never arrived, and the answer to the second one got lost.
        self.server.knows_keys = False
        self.server.failures = {"POST /api/v1/statuses": 0}
        post = self.share()
        self.server.failures = {}
        self.write(post, "Better")
        with self.lose_answers():
            self.act(post, "publish", shares_on_mastodon="on")
        self.run_schedule(later=timedelta(minutes=2))
        self.assertEqual(self.server.texts, ["Better"])

    def test_another_worker_finishes_meanwhile(self):
        self.server.knows_keys = False
        # The other one stores the number while this one reads the list, or right after it.
        for path in ("/api/v1/accounts/verify_credentials", "/api/v2/media"):
            with self.subTest(path=path):
                self.server.__init__()
                self.server.knows_keys = False
                image = stored_image(self.site, self.people[Role.EDITOR], image_file())
                state = written("At sea")
                state["root"]["children"].append({"type": "image", "image": image.pk})
                Site.objects.update(requires_alt_texts=False)
                post: Any = self.entry(kind="note", draft__title="", draft__content=state)
                self.server.failures = {"POST /api/v1/statuses": 0}
                self.act(post, "publish", shares_on_mastodon="on")
                self.server.failures = {}
                is_upload = path == "/api/v2/media"
                if is_upload:
                    MastodonStatus.objects.update(media={})
                answer = self.server.answer
                sent = {"status": self.status().text, "media_ids[]": ["1"]}

                def finish(
                    method: str,
                    parts: Any,
                    *others: Any,
                    path: str = path,
                    answer: Any = answer,
                    sent: Any = sent,
                ) -> tuple[int, Any]:
                    if parts.path == path and not self.server.statuses:
                        self.server.statuses["100"] = sent
                        self.server.created["100"] = timezone.now().isoformat()
                        MastodonStatus.objects.update(status_id="100")
                    return answer(method, parts, *others)

                with mock.patch.object(self.server, "answer", finish):
                    self.run_schedule(later=timedelta(minutes=2))
                self.assertEqual(list(self.server.statuses), ["100"])
                self.assertEqual(self.server.calls.count("POST /api/v1/statuses"), 1)
                if not is_upload:
                    # It has everything already, so readers see no edit.
                    self.assertNotIn("PUT /api/v1/statuses/100", self.server.calls)
                MastodonStatus.objects.all().delete()
                Post.objects.all().delete()

    def test_other_images_after_a_lost_answer_arrive(self):
        image = stored_image(self.site, self.people[Role.EDITOR], image_file())
        Site.objects.update(requires_alt_texts=False)
        state = written("At sea")
        state["root"]["children"].append({"type": "image", "image": image.pk})
        post: Any = self.entry(kind="note", draft__title="", draft__content=state)
        with self.lose_answers():
            self.act(post, "publish", shares_on_mastodon="on")
        self.assertEqual(self.server.statuses["100"]["media_ids[]"], ["1"])

        # It has given up meanwhile, which forgets the images.
        MastodonStatus.objects.update(problem=Problem.UNREACHABLE, due_at=None)
        self.write(post, "At sea")
        self.act(post, "publish", shares_on_mastodon="on")
        self.assertNotIn("media_ids[]", self.server.statuses["100"])

    def test_an_equal_status_of_somebody_is_left_alone(self):
        # Written by hand, long before the post.
        self.server.statuses["50"] = {"status": "Text"}
        self.server.created["50"] = (timezone.now() - timedelta(days=1)).isoformat()
        self.server.failures = {"POST /api/v1/statuses": 0}
        self.share()
        self.server.failures = {}
        self.run_schedule(later=timedelta(minutes=2))
        self.assertEqual(self.status().status_id, "100")

    def test_a_post_deleted_after_a_lost_answer(self):
        with self.lose_answers():
            post = self.share()
        post.delete()
        self.run_schedule(later=timedelta(minutes=2))
        self.assertEqual(self.server.statuses, {})

    def test_a_disconnected_account(self):
        self.server.failures = {"POST /api/v1/statuses": 503}
        self.share()
        MastodonStatus.objects.update(media={"1-a": "5"})
        fields = {"server": HOST, "username": "ada", "token": self.account.token}
        self.account.delete()
        self.run_schedule(later=timedelta(minutes=2))
        self.assertEqual(self.status().problem, Problem.ACCESS)

        # The same account again. The server has forgotten the images.
        self.server.failures = {}
        account = MastodonAccount.objects.create(site=self.site, **fields)
        mastodon.resume(account)
        self.assertEqual(self.status().media, {})
        self.run_schedule()
        self.assertEqual(self.server.texts, ["Text"])

    def test_nothing_older_than_the_connection_is_shared(self):
        post: Any = self.draft(kind="note", draft__title="", shares_on_mastodon=True)
        post.publish(timezone.now() - timedelta(hours=1))
        self.run_schedule()
        self.assertEqual(self.server.texts, [])

    def test_it_gives_up_within_the_hour_that_the_server_remembers(self):
        self.server.failures = {"POST /api/v1/statuses": 0}
        post = self.share()
        for minutes in range(1, 180):
            self.run_schedule(later=timedelta(minutes=minutes))
        self.assertEqual(self.status().problem, Problem.UNREACHABLE)
        self.assertEqual(
            self.server.calls.count("POST /api/v1/statuses"), len(crossposting.WAITS) + 1
        )
        self.assertLess(sum(crossposting.WAITS, timedelta()), timedelta(hours=1))

        page = self.client.get(self.url("edit", post))
        self.assertContains(page, "The server did not answer.")
        self.server.failures = {}
        self.act(post, "publish", shares_on_mastodon="on")
        self.assertEqual(self.server.texts, ["Text"])
        self.assertEqual(self.status().problem, "")

    def test_refusals_are_final(self):
        for code, problem in ((401, Problem.ACCESS), (403, Problem.ACCESS), (422, Problem.REFUSED)):
            with self.subTest(code=code):
                MastodonStatus.objects.all().delete()
                self.server.failures = {"POST /api/v1/statuses": code}
                self.share()
                calls = len(self.server.calls)
                self.run_schedule(later=timedelta(minutes=5))
                self.assertEqual(self.status().problem, problem)
                self.assertEqual(len(self.server.calls), calls)
                Post.objects.all().delete()

    def test_a_post_that_disappears_before_it_is_sent(self):
        self.server.failures = {"POST /api/v1/statuses": 503}
        post = self.share()
        self.act(post, "draft")
        self.server.failures = {}
        self.run_schedule(later=timedelta(minutes=2))
        self.assertEqual(self.server.statuses, {})
        self.assertFalse(MastodonStatus.objects.exists())

    def test_an_answer_of_another_shape(self):
        with mock.patch.object(self.server, "answer", return_value=(200, {"id": 5})):
            self.share()
        self.assertEqual(self.status().status_id, "")


class FormTest(SharingCase):
    def field(self, post: Any, name: str = "shares_on_mastodon") -> str:
        page = self.client.get(self.url("edit", post)).content.decode()
        found = re.search(rf'<(?:input|textarea)[^>]*name="{name}"[^>]*>', page)
        return found[0] if found else ""

    def test_the_switch_follows_the_setting(self):
        self.assertIn("checked", self.field(self.draft()))
        MastodonAccount.objects.update(shares_by_default=False)
        self.assertNotIn("checked", self.field(self.draft()))

        # The choice for a post stays.
        post: Any = self.draft()
        self.act(post, "save", shares_on_mastodon="on")
        self.assertIn("checked", self.field(post))

    def test_a_post_from_before_the_connection_is_not_shared_by_an_update(self):
        post = self.published()
        self.assertTrue(self.field(post))
        self.assertNotIn("checked", self.field(post))

    def test_a_shared_post_shows_the_way_there_instead(self):
        post = self.share()
        self.assertEqual(self.field(post), "")
        self.assertTrue(self.field(post, "mastodon_text"))
        self.assertContains(self.client.get(self.url("edit", post)), f"https://{HOST}/@ada/100")

    def test_who_sees_it(self):
        self.sign_in(Role.CONTRIBUTOR)
        own: Any = self.draft(self.people[Role.CONTRIBUTOR])
        self.assertEqual(self.field(own), "")
        self.act(own, "save", shares_on_mastodon="on")
        self.assertIsNone(own.shares_on_mastodon)

        self.sign_in(Role.EDITOR)
        self.assertEqual(self.field(self.entry(Page)), "")
        MastodonAccount.objects.all().delete()
        self.assertEqual(self.field(self.draft()), "")

    def test_another_tab_notices_a_change(self):
        post: Any = self.draft()
        self.act(post, "save", mastodon_text="Mine")
        self.act(post, "save", mastodon_text="Yours", revision=0)
        post.refresh_from_db()
        self.assertEqual(post.draft.mastodon_text, "Mine")

    def test_the_preview(self):
        post = self.draft(draft__title="Fog", kind="article")
        url = reverse("mastodon_preview", args=["ada", post.pk])
        response = self.client.get(url, {"tags": "Sea, Big Fog", "mastodon_text": ""})
        self.assertContains(response, "#Sea #BigFog")
        self.assertContains(response, "Fog\n\nText")
        self.assertContains(self.client.get(url, {"slug": "my-fog"}), "/my-fog-")
        self.assertEqual(self.client.get(url, {"slug": "/?"}).status_code, 200)
        self.assertContains(self.client.get(url, {"mastodon_text": "<b>"}), "&lt;b&gt;")

        self.sign_in(Role.CONTRIBUTOR)
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_the_hint_below_the_address_of_an_answer(self):
        post: Any = self.draft(kind="note")
        url = reverse("mastodon_preview", args=["ada", post.pk])

        def hint(address: str = "https://web.other.example/@eve/123", **fields: str) -> str:
            sent = {"reference": address, "reference_kind": "reply", "visibility": "public"}
            page = self.client.get(url, sent | fields).content.decode()
            found = re.search(r'<div id="id_reference_helptext">(.*?)</div>', page, re.DOTALL)
            return found[1].strip() if found else "missing"

        on = {"shares_on_mastodon": "on"}
        usual = "The other site learns about your post."
        self.assertEqual(hint(**on), "Appears on Mastodon as a reply to this post.")
        self.assertIn("Turn on “Share on Mastodon”", hint())
        self.assertEqual(hint("https://other.example/fog", **on), usual)
        self.assertEqual(hint(reference_kind="like", **on), usual)
        # Mastodon never gets the post, or has it already and cannot make a reply of it.
        self.assertEqual(hint(visibility="unlisted", **on), "")
        self.act(post, "publish", **on)
        self.assertEqual(hint(), "")

    def test_the_preview_names_whom_an_unsaved_address_answers(self):
        post = self.draft(kind="note")
        url = reverse("mastodon_preview", args=["ada", post.pk])
        fields = {"reference": "https://web.other.example/@eve/123", "reference_kind": "reply"}
        self.assertContains(self.client.get(url, fields), "@eve@web.other.example Hello")
        fields["reference"] = "no address"
        self.assertNotContains(self.client.get(url, fields), "@eve")

    def test_the_setting(self):
        self.sign_in(Role.ADMIN)
        page = reverse("mastodon_settings", args=["ada"])
        self.assertContains(self.client.get(page), 'name="shares_by_default" checked')
        self.client.post(reverse("mastodon_default", args=["ada"]), {})
        self.account.refresh_from_db()
        self.assertFalse(self.account.shares_by_default)

    def test_the_settings_tell_about_a_lost_access(self):
        self.server.failures = {"POST /api/v1/statuses": 401}
        self.share()
        self.sign_in(Role.ADMIN)
        page = self.client.get(reverse("mastodon_settings", args=["ada"]))
        self.assertContains(page, "no longer accepts")
