# SPDX-License-Identifier: AGPL-3.0-or-later
"""The studio's list of webmentions: what waits, what readers see and what is hidden."""

from chapisho.models import Membership, Mention, Post
from tests.test_writing import WritingCase

Status = Mention.Status


class ModerationTest(WritingCase):
    def setUp(self):
        super().setUp()
        self.post = Post.objects.create(site=self.site, title="Beach", revision=1)
        self.sign_in(Membership.Role.EDITOR)

    def mention(self, name: str = "Eve", status: str = Status.WAITING, **fields) -> Mention:
        source = f"https://eve.example/{name}/"
        values = {
            "site": self.site,
            "source": source,
            "url": source,
            "host": "eve.example",
            "text": f"By {name}",
        }
        return Mention.objects.create(
            post=self.post, author_name=name, status=status, **(values | fields)
        )

    def change(self, mention: Mention, action: str):
        return self.client.post(f"/sites/ada/mentions/{mention.pk}/", {"action": action})

    def test_only_editors_decide(self):
        mention = self.mention()
        for role, status in ((Membership.Role.EDITOR, 200), (Membership.Role.AUTHOR, 403)):
            self.sign_in(role)
            with self.subTest(role):
                self.assertEqual(self.client.get("/sites/ada/mentions/").status_code, status)
                overview = self.client.get("/sites/ada/").content.decode()
                self.assertEqual('href="/sites/ada/mentions/"' in overview, status == 200)

        self.assertEqual(self.change(mention, "show").status_code, 403)
        mention.refresh_from_db()
        self.assertEqual(mention.status, Status.WAITING)

    def test_what_waits_comes_first(self):
        self.mention("Shown", Status.SHOWN)
        self.assertContains(self.client.get("/sites/ada/mentions/"), "By Shown")

        waiting = self.mention("Waiting")
        self.mention("Unchecked", Status.NEW)
        response = self.client.get("/sites/ada/mentions/")
        self.assertContains(response, "By Waiting")
        self.assertContains(response, "Beach")
        self.assertNotContains(response, "By Shown")
        self.assertNotContains(response, "By Unchecked")

        response = self.client.get("/sites/ada/mentions/?status=new")
        self.assertNotContains(response, "By Unchecked")
        response = self.client.get("/sites/ada/")
        self.assertContains(response, "1 webmention waits for approval")
        waiting.delete()
        self.assertNotContains(self.client.get("/sites/ada/"), "waits for approval")

    def test_the_decisions(self):
        mention = self.mention()
        for action, status, message in (
            ("show", Status.SHOWN, "New mentions from eve.example appear at once."),
            ("hide", Status.HIDDEN, "Readers do not see it any more."),
            ("show", Status.SHOWN, "Readers see it now."),
        ):
            with self.subTest(action):
                response = self.change(mention, action)
                self.assertContains(self.client.get(response["Location"]), message)
                mention.refresh_from_db()
                self.assertEqual(mention.status, status)

        self.assertEqual(self.change(mention, "nothing").status_code, 400)
        self.change(mention, "delete")
        self.assertFalse(Mention.objects.exists())

    def test_a_hidden_one_whose_page_is_gone_stays_hidden(self):
        mention = self.mention(status=Status.HIDDEN, url="", text="")
        response = self.client.get("/sites/ada/mentions/?status=hidden")
        self.assertContains(response, "eve.example")
        self.assertNotContains(response, "Show again")
        self.assertEqual(self.change(mention, "show").status_code, 400)

    def test_a_shared_host_promises_no_trust(self):
        mention = self.mention(host="bsky.brid.gy")
        response = self.client.get(self.change(mention, "show")["Location"])
        self.assertContains(response, "Readers see it now.")
        self.assertNotContains(response, "New mentions from")

    def test_mentions_of_another_site_and_unchecked_ones(self):
        for mention in (self.mention("A", site=self.other_site), self.mention("B", Status.NEW)):
            with self.subTest(mention):
                self.assertEqual(self.change(mention, "delete").status_code, 404)
        self.assertEqual(Mention.objects.count(), 2)

    def test_the_words_of_a_stranger_stay_text(self):
        self.mention(text="<script>alert(1)</script>", title="<b>x</b>")
        response = self.client.get("/sites/ada/mentions/")
        self.assertContains(response, "&lt;script&gt;alert(1)")
        self.assertNotContains(response, "<b>x</b>")
