# SPDX-License-Identifier: AGPL-3.0-or-later
"""Posts that only their link reaches."""

from django.urls import reverse

from chapisho.announcing import announce_links
from chapisho.models import CODE_LENGTH, SECRET_LENGTH, Mention, Page, Post, SentMention, Site, Tag
from tests.entries import make_entry
from tests.test_announcing import EVE, AnnouncingCase
from tests.test_blog import BlogCase
from tests.test_publishing import PublishingCase
from tests.test_writing import Role


class UnlistedCase(BlogCase):
    def unlisted(self) -> Post:
        post = self.published(draft__title="Fog")
        post.set_unlisted(is_unlisted=True)
        post.save()
        return post

    def short_path(self, post: Post) -> str:
        """The address it has or had in public."""

        return f"/{post.slug}-{post.code}/"


class ReadingTest(UnlistedCase):
    def test_the_link_alone_shows_the_post(self):
        post = self.unlisted()
        self.assertEqual(len(post.secret), SECRET_LENGTH)
        self.assertEqual(post.address, f"hello-{post.secret}")
        response = self.get(f"/{post.address}/")
        self.assertContains(response, "Fog")
        self.assertEqual(response["X-Robots-Tag"], "noindex, nofollow")

        # Four characters are quickly tried out.
        self.assertEqual(len(post.code), CODE_LENGTH)
        for path in (self.short_path(post), f"/{post.code}/"):
            with self.subTest(path):
                self.assertEqual(self.get(path).status_code, 404)

    def test_no_list_names_it(self):
        Site.objects.filter(pk=self.site.pk).update(ai_bots="support")
        tag = Tag.objects.create(site=self.site, name="Sea", slug="sea")
        hidden, public = self.unlisted(), self.published(draft__title="Sun", slug="sun")
        for post in (hidden, public):
            post.tags.add(tag)
        paths = ("/", "/archive/", "/tag/sea/", "/feed.xml", "/feed.json", "/feed/articles.xml")
        for path in (*paths, "/tag/sea/feed.xml", "/sitemap.xml", "/llms.txt"):
            with self.subTest(path):
                text = self.get(path).content.decode()
                self.assertIn(public.address, text)
                self.assertNotIn("Fog", text)
                self.assertNotIn(hidden.secret, text)

    def test_it_has_no_markdown_and_accepts_no_webmentions(self):
        Site.objects.filter(pk=self.site.pk).update(ai_bots="support")
        post = self.unlisted()
        self.assertEqual(self.get(f"/{post.address}.md").status_code, 404)
        response = self.client.get(
            f"/{post.address}/", headers={"host": "ada.example", "accept": "text/markdown"}
        )
        self.assertContains(response, "<html")
        self.assertNotContains(response, "text/markdown")
        self.assertNotContains(response, 'rel="webmention"')

        target = f"http://ada.example/{post.address}/"
        data = {"source": EVE, "target": target}
        response = self.client.post("/webmention/", data, headers={"host": "ada.example"})
        self.assertEqual(response.status_code, 400)
        self.assertFalse(Mention.objects.exists())

    def test_its_tags_lead_nowhere_so_the_page_leaves_them_out(self):
        post = self.unlisted()
        post.tags.add(Tag.objects.create(site=self.site, name="Sea", slug="sea"))
        self.assertNotContains(self.get(f"/{post.address}/"), "/tag/sea/")

    def test_a_messenger_shows_its_card(self):
        post = self.unlisted()
        html = self.get(f"/{post.address}/").text
        self.assertIn(f"/card/entry/{post.address}/", html)
        path = html.split('property="og:image" content="')[1].split('"')[0]
        self.assertEqual(self.get(path.removeprefix("http://ada.example")).status_code, 200)

    def test_the_link_goes_on_once_the_post_is_public(self):
        post = self.unlisted()
        link = f"/{post.address}/"
        post.set_unlisted(is_unlisted=False)
        post.save()
        self.assertRedirects(
            self.get(link), self.short_path(post), 301, fetch_redirect_response=False
        )
        self.assertNotIn("X-Robots-Tag", self.get(self.short_path(post)))

        # Hidden again, it has the link that people know.
        post.set_unlisted(is_unlisted=True)
        self.assertEqual(f"/{post.address}/", link)

    def test_no_page_takes_the_address_that_it_would_have_in_public(self):
        post = self.unlisted()
        page = make_entry(Page, site=self.site, draft__title="Imprint")
        self.assertTrue(page.is_taken(f"hello-{post.code}"))


class WebmentionTest(AnnouncingCase):
    def set_unlisted(self, post: Post, *, is_unlisted: bool) -> None:
        post.refresh_from_db()
        post.set_unlisted(is_unlisted=is_unlisted)
        post.save()

    def test_other_sites_learn_that_it_is_gone_and_back(self):
        post = self.post(EVE)
        path = f"/{post.address}/"
        self.assertEqual(self.run_schedule(), [EVE])

        self.set_unlisted(post, is_unlisted=True)
        self.assertEqual(self.run_schedule(), [EVE])
        self.assertEqual(self.get(path).status_code, 410)
        self.assertEqual(self.run_schedule(), [])

        self.set_unlisted(post, is_unlisted=False)
        self.assertEqual(self.run_schedule(), [EVE])
        self.assertEqual(self.get(path).status_code, 200)

    def test_nobody_learns_about_one_that_was_never_public(self):
        post = make_entry(Post, site=self.site, draft__title="Fog", slug="fog")
        post.draft.is_unlisted = True
        self.update(post, EVE)
        announce_links.call()
        self.assertFalse(SentMention.objects.exists())


class StudioTest(PublishingCase):
    def stored(self, post: Post | Page) -> Post:
        return Post.objects.get(pk=post.pk)

    def test_the_details_hide_a_post_and_show_it_again(self):
        post = self.draft(self.sign_in(Role.AUTHOR))
        response = self.act(post, "publish", visibility="unlisted")
        self.assertRedirects(response, self.url("edit", post), fetch_redirect_response=False)
        self.assertTrue(self.stored(post).is_unlisted)
        self.assertFalse(Post.objects.all().public().exists())
        self.assertTrue(Post.objects.all().reachable().exists())

        page = self.client.get(self.url("edit", post))
        self.assertContains(page, self.stored(post).secret)
        self.assertContains(page, "Only people with the link can read it.")

        # A tab from before a deploy sends no choice.
        self.act(post, "publish", slug="hello")
        self.assertTrue(self.stored(post).is_unlisted)
        self.act(post, "publish", slug="hello", visibility="public")
        self.assertTrue(Post.objects.all().public().exists())

    def test_the_lists_of_the_studio_keep_it_and_say_so(self):
        user = self.sign_in(Role.EDITOR)
        self.act(self.draft(user), "publish", visibility="unlisted")
        for url in (
            reverse("posts", args=["ada"]) + "?status=published",
            reverse("site", args=["ada"]),
        ):
            with self.subTest(url):
                self.assertContains(self.client.get(url), "Only with the link")

    def test_only_those_who_may_publish_decide(self):
        post = self.draft(self.sign_in(Role.CONTRIBUTOR))
        self.assertNotContains(self.client.get(self.url("edit", post)), 'name="visibility"')
        self.act(post, "save", visibility="unlisted")
        self.assertFalse(self.stored(post).is_unlisted)

    def test_a_page_has_no_such_choice(self):
        self.sign_in(Role.EDITOR)
        page = self.entry(Page)
        self.assertNotContains(self.client.get(self.url("edit", page)), 'name="visibility"')

    def test_an_outdated_tab_cannot_show_it_again(self):
        post = self.stored(self.published(self.sign_in(Role.AUTHOR)))
        before = post.draft.revision
        self.act(post, "publish", visibility="unlisted")
        self.act(post, "publish", visibility="public", revision=before)
        self.assertTrue(self.stored(post).is_unlisted)
