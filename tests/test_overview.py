# SPDX-License-Identifier: AGPL-3.0-or-later
"""The first page of a site in the studio: what to go on with, and what happens next."""

import re
from datetime import timedelta

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from model_bakery import baker

from chapisho.models import Image, Mention, Post, User
from tests.test_writing import Role, WritingCase


class OverviewTest(WritingCase):
    def sections(self) -> dict[str, list[str]]:
        """The titles of the posts below each heading."""

        page = self.client.get(reverse("site", args=["ada"])).content.decode()
        # The sidebar has headings too.
        main = page[page.index("<main") :]
        found = re.findall(r"<h2[^>]*>([^<]+)</h2>(.*?)</section>", main, re.DOTALL)
        return {title: re.findall(r">My ([^<]+)<", rows) for title, rows in found}

    def post(self, title: str, author: User | None = None, *, days: int | None = None, **fields):
        """A post of `author`. With `days` it is published that many days from now."""

        post = self.entry(draft__title=f"My {title}", slug=title.replace(" ", "-"), author=author)
        if days is not None:
            post.publish(timezone.now() + timedelta(days=days))
        Post.objects.filter(pk=post.pk).update(**fields)
        return post

    def test_what_each_role_sees(self):
        other = baker.make(User)
        for role in Role:
            with self.subTest(role):
                Post.objects.all().delete()
                me = self.sign_in(role)
                for name, author in (("own", me), ("foreign", other)):
                    self.post(f"{name} draft", author)
                    self.post(f"{name} text", author, status="review")
                    self.post(f"{name} plan", author, days=1)
                    self.post(f"{name} news", author, days=-1)

                if role in {Role.EDITOR, Role.ADMIN}:
                    expected = {
                        "Go on writing": ["own draft"],
                        "Waiting for you": ["foreign text", "own text"],
                        "Appearing next": ["foreign plan", "own plan"],
                        "Published last": ["foreign news", "own news"],
                    }
                else:
                    # They wait for somebody else, but may still change the text.
                    expected = {
                        "Go on writing": ["own draft", "own text"],
                        "Appearing next": ["own plan"],
                        "Published last": ["own news"],
                    }
                found = {title: sorted(posts) for title, posts in self.sections().items()}
                self.assertEqual(found, expected)

    def test_the_order_and_the_limit(self):
        me = self.sign_in(Role.EDITOR)
        for number in range(1, 7):
            self.post(f"plan {number}", me, days=number)
            self.post(f"news {number}", me, days=-number)

        sections = self.sections()
        self.assertEqual(sections["Appearing next"], [f"plan {number}" for number in range(1, 6)])
        self.assertEqual(sections["Published last"], [f"news {number}" for number in range(1, 6)])

    def test_a_link_leads_to_the_rest(self):
        me = self.sign_in(Role.EDITOR)
        url, rest = reverse("site", args=["ada"]), f"{reverse('posts', args=['ada'])}?status=draft"
        for number in range(5):
            self.post(f"draft {number}", me)
        self.assertNotContains(self.client.get(url), rest)

        self.post("draft 5", me)
        self.assertContains(self.client.get(url), rest)

        # What an author goes on with includes posts in review, so their link names no status.
        me = self.sign_in(Role.AUTHOR)
        for number in range(6):
            self.post(f"text {number}", me, status="review")
        response = self.client.get(url)
        self.assertNotContains(response, rest)
        self.assertContains(response, "Show all")
        # Django has a translation of its own for these words.
        german = self.client.get(url, headers={"accept-language": "de"})
        self.assertContains(german, "Alle zeigen")

    def test_mentions_wait_without_a_post(self):
        self.sign_in(Role.EDITOR)
        post = self.post("news", days=-1)
        waiting = Mention.Status.WAITING
        baker.make(Mention, site=self.site, post=post, status=waiting, author_name="My Eve")

        self.assertEqual(self.sections()["Waiting for you"], ["Eve"])

    def test_a_site_without_posts(self):
        self.sign_in(Role.EDITOR)
        url, hint = reverse("site", args=["ada"]), "Write the first post."
        # Somebody opened the editor and wrote nothing.
        self.entry(draft__revision=0)
        self.assertContains(self.client.get(url), hint)
        self.assertEqual(self.sections(), {})

        # The draft of somebody else is no task for the editor.
        self.post("draft", baker.make(User))
        self.assertNotContains(self.client.get(url), hint)
        self.assertContains(self.client.get(url), "Nothing to do right now.")

    def test_the_number_of_queries_stays(self):
        me = self.sign_in(Role.EDITOR)
        url = reverse("site", args=["ada"])

        def fill() -> None:
            for number, days in enumerate((None, 1, -1)):
                image = baker.make(Image, site=self.site, file="a.jpg", width=4, height=3)
                name = f"{Post.objects.count()} {number}"
                self.post(name, me, days=days, card_image=image)

        fill()
        # The first request remembers the site in the session.
        self.client.get(url)
        with CaptureQueriesContext(connection) as few:
            self.client.get(url)

        fill()
        with self.assertNumQueries(len(few)):
            self.client.get(url)
