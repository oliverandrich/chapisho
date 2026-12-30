# SPDX-License-Identifier: AGPL-3.0-or-later
"""Answers to replies on Mastodon, which somebody writes in the studio."""

import re
from typing import Any
from uuid import uuid4

from chapisho.models import MastodonAccount, Membership, Mention, Post
from tests.test_reactions import EVE, MENTIONS, ReactionCase

Kind, Status = Mention.Kind, Mention.Status
CHECKED = f"{MENTIONS}checked/"


class AnswerCase(ReactionCase):
    def setUp(self):
        super().setUp()
        self.number = self.server.reply("eve", "One")
        self.look()
        self.mention = Mention.objects.get()

    def answer(self, text: str = "Thanks", mention: Mention | None = None, **fields: Any):
        address = f"{MENTIONS}{(mention or self.mention).pk}/answer/"
        data = {"text": text, "key": str(uuid4()), "back": "mentions"} | fields
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(address, data, follow=True)

    def own(self) -> Mention:
        return Mention.objects.get(is_own=True)


class AnswerTest(AnswerCase):
    def test_an_answer_reaches_mastodon_and_the_blog(self):
        version = Post.objects.get(pk=self.post.pk).page_version
        response = self.answer("Thanks <all>")
        self.assertRedirects(response, MENTIONS)
        [sent] = self.server.sent
        self.assertEqual(sent["status"], f"{EVE} Thanks <all>")
        self.assertEqual((sent["in_reply_to_id"], sent["visibility"]), (self.number, "public"))
        self.assertNotIn("spoiler_text", sent)

        own = self.own()
        self.assertEqual((own.status, own.answers), (Status.SHOWN, self.mention.source))
        self.assertNotEqual(Post.objects.get(pk=self.post.pk).page_version, version)
        # The next look finds the same one.
        self.look()
        self.assertEqual(Mention.objects.count(), 2)

    def test_an_answer_approves_what_waits(self):
        self.answer()
        self.mention.refresh_from_db()
        self.assertEqual(self.mention.status, Status.SHOWN)

    def test_a_name_in_the_text_is_not_repeated(self):
        for text, is_named in (
            (f"Hello {EVE}!", True),
            (f"Hello {EVE}.", True),
            (f"Hello {EVE.upper()}", True),
            (f"Hello {EVE}.org", False),
            (f"Hello {EVE}s", False),
            (f"Hello {EVE}-x", False),
        ):
            with self.subTest(text):
                self.server.sent.clear()
                self.answer(text)
                expected = text if is_named else f"{EVE} {text}"
                self.assertEqual(self.server.sent[0]["status"], expected)

    def test_the_content_warning_stays(self):
        self.server.reply("bob", "The butler", spoiler_text="The end of a film")
        self.look()
        self.answer(mention=Mention.objects.get(author_name="Bob"))
        self.assertEqual(self.server.sent[0]["spoiler_text"], "The end of a film")

    def test_the_rules_of_mastodon_limit_the_text(self):
        room = 500 - len(EVE) - 1
        link = "https://example.org/" + "x" * 300
        for text, is_sent in (
            ("x" * (room + 1), False),
            ("", False),
            (" \n ", False),
            (f"{'x' * (room - 24)} {link}", True),
        ):
            with self.subTest(text=text[:10], length=len(text)):
                self.server.sent.clear()
                self.assertEqual(self.answer(text).status_code, 200)
                self.assertEqual(bool(self.server.sent), is_sent)

    def test_a_failure_keeps_the_text(self):
        for status, words in (
            (0, "did not answer"),
            (503, "did not answer"),
            (401, "no longer accepts the connection"),
            (404, "is gone"),
            (422, "refused"),
        ):
            with self.subTest(status):
                self.server.failures = {"POST /api/v1/statuses": status}
                response = self.answer("Thanks <all>")
                self.assertContains(response, "Thanks &lt;all&gt;")
                self.assertContains(response, words)
                self.assertEqual(response["HX-Retarget"], f"#answer-{self.mention.pk} form")
        self.mention.refresh_from_db()
        self.assertEqual(self.mention.status, Status.WAITING)

    def test_a_repetition_creates_no_second_one(self):
        key = str(uuid4())
        self.server.is_lost = True
        self.assertContains(self.answer(key=key), "did not answer")
        self.server.is_lost = False
        self.answer(key=key)
        self.assertEqual(len(self.server.sent), 1)
        # Mastodon would take a changed text for the same one.
        self.answer("Something else", key=key)
        self.assertEqual(len(self.server.sent), 2)

    def test_an_invalid_key_is_refused(self):
        self.assertEqual(self.answer(key="x").status_code, 400)
        self.assertEqual(self.server.sent, [])

    def test_only_editors_answer(self):
        self.sign_in(Membership.Role.AUTHOR)
        self.assertEqual(self.answer().status_code, 403)
        self.assertEqual(self.server.sent, [])

    def test_what_nobody_can_answer(self):
        self.server.react("favourite", "bob")
        self.look()
        like = Mention.objects.get(kind=Kind.LIKE)
        self.answer()
        own = self.own()
        url = "https://dora.example/"
        values = {"site": self.site, "post": self.post, "status": Status.SHOWN, "kind": Kind.REPLY}
        webmention = Mention.objects.create(source=url, url=url, host="dora.example", **values)
        page = self.client.get(CHECKED).content.decode()
        self.assertIn(f'id="answer-{self.mention.pk}"', page)
        for mention in (like, own, webmention):
            with self.subTest(mention.author_name):
                self.assertNotIn(f'id="answer-{mention.pk}"', page)
                self.assertEqual(self.answer(mention=mention).status_code, 404)

        # Readers would not see what it is about.
        Mention.objects.filter(pk=self.mention.pk).update(status=Status.HIDDEN)
        self.assertEqual(self.answer().status_code, 404)

    def test_no_answer_without_the_account(self):
        MastodonAccount.objects.update(server="new.example")
        self.assertNotContains(self.client.get(MENTIONS), f'id="answer-{self.mention.pk}"')
        self.assertEqual(self.answer().status_code, 404)
        MastodonAccount.objects.all().delete()
        self.assertNotContains(self.client.get(MENTIONS), f'id="answer-{self.mention.pk}"')
        self.assertEqual(self.answer().status_code, 404)

    def test_the_counter_counts_as_mastodon_does(self):
        address = f"{MENTIONS}{self.mention.pk}/answer/count/"
        start = len(EVE) + 1
        for text, number in (
            ("", start - 1),
            ("Thanks", start + 6),
            ("https://example.org/" + "x" * 300, start + 23),
        ):
            with self.subTest(text[:10]):
                page = self.client.post(address, {"text": text}).content.decode()
                self.assertEqual(re.findall(r"\d+", page), [str(number), "500"])


class DeletionTest(AnswerCase):
    def setUp(self):
        super().setUp()
        self.answer()
        self.page = self.client.get(CHECKED).content.decode()

    def delete(self, mention: Mention):
        address = f"{MENTIONS}{mention.pk}/"
        data = {"action": "delete", "back": "decided_mentions"}
        return self.client.post(address, data, follow=True)

    def delete_all(self):
        numbers = list(Mention.objects.values_list("pk", flat=True))
        data = {"action": "delete", "selected": numbers, "back": "decided_mentions"}
        return self.client.post(f"{MENTIONS}selected/", data, follow=True)

    def left(self) -> int:
        return Mention.objects.all().checked().count()

    def test_an_own_reply_goes_from_mastodon_too(self):
        self.assertEqual(self.page.count("It disappears from Mastodon too."), 1)
        self.delete(self.own())
        self.assertEqual(list(self.server.replies), [self.number])
        self.assertEqual(self.left(), 1)

    def test_the_reply_of_somebody_else_stays_there(self):
        self.delete(self.mention)
        self.assertIn(self.number, self.server.replies)
        self.assertEqual(self.left(), 1)

    def test_one_that_is_gone_there(self):
        self.server.replies.clear()
        self.delete(self.own())
        self.assertEqual(self.left(), 1)

    def test_a_failure_keeps_it(self):
        self.server.failures = {"DELETE": 503}
        self.assertContains(self.delete(self.own()), "Mastodon did not delete")
        self.assertEqual(self.left(), 2)

    def test_several_at_once(self):
        self.server.failures = {"DELETE": 503}
        response = self.delete_all()
        self.assertContains(response, "1 reaction is deleted.")
        self.assertContains(response, "Mastodon did not delete")
        self.assertEqual(self.left(), 1)

        self.server.failures = {}
        self.delete_all()
        self.assertEqual(self.left(), 0)
        self.assertEqual(list(self.server.replies), [self.number])

    def test_one_of_a_former_account_goes_from_the_blog_alone(self):
        MastodonAccount.objects.update(username="bob")
        self.assertNotContains(self.client.get(CHECKED), "It disappears from Mastodon too.")
        self.delete(self.own())
        self.assertEqual(self.left(), 1)
        self.assertEqual(len(self.server.replies), 2)

    def test_a_favourite_of_the_blog_itself(self):
        self.server.react("favourite", "ada")
        self.look()
        like = Mention.objects.get(kind=Kind.LIKE)
        page = self.client.get(CHECKED).content.decode()
        self.assertEqual(page.count("It disappears from Mastodon too."), 1)
        self.delete(like)
        self.assertFalse([call for call in self.server.calls if call.startswith("DELETE")])
        self.assertEqual(self.left(), 2)

    def test_nobody_blocks_the_blog_itself(self):
        address = f"{MENTIONS}{self.own().pk}/"
        self.assertEqual(self.client.post(address, {"action": "block"}).status_code, 400)
        self.assertNotIn(f'id="block-{self.own().pk}"', self.page)
