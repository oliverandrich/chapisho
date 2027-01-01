# SPDX-License-Identifier: AGPL-3.0-or-later
"""Posts that share a page of another site, with its title as the heading."""

from email.message import Message
from unittest import mock

import mf2py
from django.urls import reverse

from tests.entries import update_draft
from chapisho import outbound
from chapisho.models import Post
from chapisho.outbound import Answer
from tests.test_blog import BlogCase
from tests.test_publishing import PublishingCase, Status
from tests.test_writing import Role, written
from tests.utils import SHIPPED_THEMES, words_of_link

URL = "https://eve.example/walk/"


class NewLinkTest(PublishingCase):
    def create(self, url: str = URL, body: str = "<title>A walk</title>", status: int = 200):
        headers = Message()
        headers["Content-Type"] = "text/html"
        answer = Answer(url, status, headers, body.encode())
        with mock.patch.object(outbound, "request", return_value=answer):
            return self.client.post(reverse("new_link", args=["ada"]), {"reference": url})

    def test_the_draft_starts_with_the_address_and_the_title(self):
        user = self.sign_in(Role.CONTRIBUTOR)
        self.assertContains(self.client.get(reverse("posts", args=["ada"])), "New link")
        self.assertContains(self.client.get(reverse("new_link", args=["ada"])), "https://")

        response = self.create()
        post = Post.objects.get()
        self.assertRedirects(response, self.url("edit", post))
        self.assertEqual((post.kind, post.draft.title, post.author), ("link", "A walk", user))
        self.assertEqual((post.draft.reference, post.draft.reference_title), (URL, "A walk"))
        self.assertEqual((post.draft.reference_kind, post.status), ("repost", Status.DRAFT))
        # Somebody chose the page, so the draft is worth keeping without a comment.
        self.assertContains(self.client.get(reverse("posts", args=["ada"])), "A walk")

    def test_a_page_without_an_answer_leaves_the_title_open(self):
        self.sign_in(Role.AUTHOR)
        self.create(status=404)
        post = Post.objects.get()
        self.assertEqual((post.draft.title, post.draft.reference), ("", URL))

        # Readers need something to click.
        update_draft(post, content=written("Worth it"))
        self.act(post, "publish", reference=URL)
        post.refresh_from_db()
        self.assertEqual(post.title, "eve.example")

    def test_what_is_no_address_creates_nothing(self):
        self.sign_in(Role.AUTHOR)
        for value in ("", "no address", "javascript:alert(1)"):
            with self.subTest(value):
                self.assertContains(self.create(value), 'id="id_reference_error"')
        self.assertFalse(Post.objects.exists())

        # The other way to a new post knows no address.
        response = self.client.post(reverse("new_post", args=["ada"]), {"kind": "link"})
        self.assertEqual(response.status_code, 400)

    def test_the_details_keep_an_address_and_offer_no_kind(self):
        self.sign_in(Role.AUTHOR)
        self.create()
        post = Post.objects.get()
        page = self.client.get(self.url("edit", post))
        self.assertContains(page, f'value="{URL}"')
        self.assertNotContains(page, "id_reference_kind")

        answer = self.act(post, "save").json()
        self.assertEqual(set(answer["details"]["errors"]), {"reference"})
        self.assertContains(self.act(post, "publish"), 'id="id_reference_error"')
        self.act(post, "save", reference="https://bob.example/", reference_kind="like")
        post.refresh_from_db()
        draft = post.draft
        self.assertEqual(
            (draft.reference, draft.reference_kind), ("https://bob.example/", "repost")
        )

    def test_a_link_needs_a_comment(self):
        self.sign_in(Role.AUTHOR)
        self.create()
        response = self.act(Post.objects.get(), "publish", reference=URL)
        self.assertContains(response, "nothing to publish")


class ShownLinkTest(BlogCase):
    def setUp(self):
        fields = {"reference": URL, "reference_title": "A walk", "reference_kind": "repost"}
        self.post = self.published(
            Post, draft__title="A <walk>", slug="walk", kind="link", text="Worth it", **fields
        )

    def test_the_title_leads_to_the_other_page(self):
        for theme in SHIPPED_THEMES:
            self.site.theme = theme
            self.site.save()
            # A tile of the theme Photos leads to the post.
            paths = ("/", f"/{self.post.address}/")[theme == "photos" :]
            for path in paths:
                with self.subTest(theme, path=path):
                    html = self.get(path).content.decode()
                    self.assertEqual(html.count(f'href="{URL}"'), 1)
                    self.assertNotIn("Shared:", html)
                    # The title runs into the text of the default theme.
                    self.assertEqual("eve.example</span>" in html, theme == "plain")

                    (item, *_others) = mf2py.parse(doc=html, url="http://ada.example/")["items"]
                    item = item["children"][0] if "h-feed" in item["type"] else item
                    properties = item["properties"]
                    self.assertEqual(properties["name"], ["A <walk>"])
                    self.assertEqual(properties["repost-of"], [URL])
                    self.assertEqual(
                        properties["url"], [f"http://ada.example/{self.post.address}/"]
                    )

    def test_the_archive_leads_to_the_post(self):
        found = words_of_link(self.get("/archive/").text, f"/{self.post.address}/")
        self.assertTrue(found.startswith("A <walk"), found)

    def test_the_feeds_name_both_pages(self):
        for path in ("/feed.json", "/feed/links.json"):
            with self.subTest(path):
                (item,) = self.get(path).json()["items"]
                self.assertEqual(item["external_url"], URL)
                self.assertEqual(item["url"], f"http://ada.example/{self.post.address}/")
                start = f'<p><a href="{URL}">eve.example</a></p>'
                self.assertTrue(item["content_html"].startswith(start), item["content_html"])

        self.assertContains(self.get("/feed/links.xml"), "ada – Links")
        self.assertEqual(self.get("/feed/notes.json").json()["items"], [])

        # A note that shares a page is about itself.
        Post.objects.update(kind="note")
        (item,) = self.get("/feed.json").json()["items"]
        self.assertNotIn("external_url", item)
