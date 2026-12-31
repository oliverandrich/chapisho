# SPDX-License-Identifier: AGPL-3.0-or-later
"""The page with the versions of a post or page."""

import re
from datetime import timedelta

from django.urls import reverse
from reversion.models import Version

from chapisho.models import Domain, Entry, EntryVersion, Image, Page, Post, User
from chapisho.versions import versions
from tests.test_media import single
from tests.test_versions import VersionCase
from tests.test_writing import Role, written

Reason = EntryVersion.Reason


class HistoryCase(VersionCase):
    def two_versions(self, author=None, **fields) -> tuple[Post | Page, Version, Version]:
        """An entry with a published version and a newer one from writing."""

        entry = self.draft(author, **fields)
        self.act(entry, "publish", slug="hello")
        self.age(entry, timedelta(hours=2))
        self.save(entry, title="Second", content=written("Second text"))
        self.age(entry, timedelta(hours=1))
        self.save(entry, title="Third", content=written("Third text"))
        draft, published = versions(entry)
        return entry, published, draft

    def version_url(self, entry: Entry, version: Version, name: str = "version") -> str:
        kind = entry._meta.model_name
        return reverse(f"{name}_{kind}", args=[entry.site.slug, entry.pk, version.pk])


class TimelineTest(HistoryCase):
    def test_the_editor_leads_to_the_versions(self):
        post = self.draft(self.sign_in(Role.AUTHOR))
        response = self.client.get(self.url("edit", post))
        self.assertContains(response, f'href="{self.url("versions", post)}"')

    def test_all_versions_and_the_text_of_the_newest_one(self):
        post, published, draft = self.two_versions(self.sign_in(Role.AUTHOR))
        response = self.client.get(self.url("versions", post))
        for version in (published, draft):
            self.assertContains(response, f'href="{self.version_url(post, version)}"')
        self.assertContains(response, "Second text")
        self.assertNotContains(response, "Third text")

    def test_the_versions_stand_in_the_order_of_their_texts(self):
        post, published, draft = self.two_versions(self.sign_in(Role.AUTHOR))
        # Recorded last, although readers saw it before.
        published.revision.date_created = draft.revision.date_created + timedelta(minutes=5)
        published.revision.save()
        page = self.client.get(self.url("versions", post)).content.decode()
        first, second = (self.version_url(post, version) for version in (published, draft))
        self.assertLess(page.index(first), page.index(second))

    def test_the_days_are_those_of_the_site(self):
        self.site.time_zone = "Pacific/Auckland"
        self.site.save()
        post, published, _draft = self.two_versions(self.sign_in(Role.AUTHOR))
        # Eleven in the evening in UTC is the next day there.
        published.revision.date_created = "2026-03-04T23:00:00Z"
        published.revision.save()
        response = self.client.get(self.url("versions", post))
        self.assertContains(response, "March 5, 2026")

    def test_the_name_of_an_editor_stays_hidden_from_a_contributor(self):
        # With ACCOUNT_IDENTITY=email it is an address.
        contributor, editor = self.people[Role.CONTRIBUTOR], self.sign_in(Role.EDITOR)
        post = self.old(contributor)
        self.save(post, title="By the editor")
        self.age(post, timedelta(hours=1))

        self.sign_in(Role.CONTRIBUTOR)
        self.save(post, title="By the contributor")
        self.age(post, timedelta(hours=1))
        self.save(post, title="Again")
        page = self.client.get(self.url("versions", post)).text
        timeline = page[page.index('<nav aria-label="All versions') :]
        self.assertNotIn(str(editor), timeline)
        self.assertIn(str(contributor), timeline)

        self.sign_in(Role.EDITOR)
        self.assertContains(self.client.get(self.url("versions", post)), str(contributor))

    def test_the_way_back_keeps_the_filters_of_the_list(self):
        post, _published, draft = self.two_versions(self.sign_in(Role.AUTHOR))
        query = "?status=draft&q=sea"
        escaped = query.replace("&", "&amp;")
        response = self.client.get(self.url("edit", post) + query)
        self.assertContains(response, f'href="{self.url("versions", post)}{escaped}"')

        response = self.client.get(self.url("versions", post) + query)
        for url in (self.url("edit", post), self.version_url(post, draft)):
            self.assertContains(response, f'href="{url}{escaped}"')
        delete = self.version_url(post, draft, "delete_version") + query
        self.assertContains(response, delete.replace("&", "&amp;"))
        self.assertRedirects(self.client.post(delete), self.url("versions", post) + query)

    def test_an_entry_without_versions(self):
        post = self.draft(self.sign_in(Role.AUTHOR))
        self.assertContains(self.client.get(self.url("versions", post)), "no versions yet")

    def test_pages_have_the_same_page(self):
        self.sign_in(Role.EDITOR)
        page, published, _draft = self.two_versions(model=Page)
        response = self.client.get(self.version_url(page, published))
        self.assertContains(response, "Hello")


class VersionPageTest(HistoryCase):
    def test_one_version_with_its_details(self):
        post = self.draft(self.sign_in(Role.AUTHOR), draft__excerpt="Short words")
        self.act(post, "publish", slug="hello", tags="Sea", share_title="Look")
        (version,) = versions(post)
        response = self.client.get(self.version_url(post, version))
        for text in ("Hello", "Short words", "<p>Text</p>", "Sea", "Look"):
            self.assertContains(response, text)

    def test_the_circumstances_of_a_version(self):
        post = self.draft(self.sign_in(Role.AUTHOR))
        self.act(post, "publish", slug="hello", card_is_drawn="on")
        post.refresh_from_db()
        (version,) = versions(post)
        response = self.client.get(self.version_url(post, version))
        self.assertContains(response, f"<dd>/{post.address}/</dd>", html=True)
        self.assertContains(response, "<dd>Title card</dd>", html=True)

    def test_the_address_leads_to_the_blog_while_readers_can_open_it(self):
        Domain.objects.create(site=self.site, host="ada.example", is_primary=True)
        post = self.draft(self.sign_in(Role.AUTHOR))
        self.act(post, "publish", slug="old")
        old = Post.objects.get().address
        self.act(post, "publish", slug="new")
        # Another address alone makes no new version.
        (first,) = versions(post)
        url = self.version_url(post, first)
        # The blog redirects an old address.
        link = rf'<a href="https?://ada\.example(:\d+)?/{old}/"[^>]*>/{old}/</a>'
        self.assertRegex(self.client.get(url).text, link)

        self.act(post, "draft", slug="new")
        response = self.client.get(url)
        self.assertNotRegex(response.text, link)
        self.assertContains(response, f"/{old}/")

    def test_an_address_that_readers_never_knew_is_no_link(self):
        Domain.objects.create(site=self.site, host="ada.example", is_primary=True)
        self.sign_in(Role.EDITOR)
        page = self.old(model=Page, slug="abuot")
        self.save(page, title="New")
        self.act(page, "publish", slug="about")

        published, draft = versions(page)
        self.assertRegex(self.client.get(self.version_url(page, published)).text, r">/about/</a>")
        response = self.client.get(self.version_url(page, draft))
        self.assertContains(response, "/abuot/")
        self.assertNotContains(response, "/abuot/</a>")

    def assert_person(self, response, label: str, user: User) -> None:
        # The initial of a person without a photo stands before the name.
        pattern = rf"<dt>{label}</dt><dd>(?:(?!</dd>).)*>{re.escape(user.display_name)}</span>"
        self.assertRegex(response.text, re.compile(pattern, re.DOTALL))

    def test_the_names_say_what_each_person_did(self):
        author, editor = self.people[Role.CONTRIBUTOR], self.sign_in(Role.EDITOR)
        post = self.old(author)
        self.save(post, title="New")
        self.age(post, timedelta(hours=1))
        self.save(post, title="Newer")
        response = self.client.get(self.version_url(post, versions(post)[0]))
        self.assert_person(response, "Last edited by", editor)

        self.act(post, "publish", slug="hello")
        url = self.version_url(post, versions(post)[0])
        response = self.client.get(url)
        self.assert_person(response, "Published by", editor)
        self.assert_person(response, "Author", author)
        # The name stands to the right of the date.
        self.assertLess(
            response.text.index("Publication date"), response.text.index("Published by")
        )

        # Nobody needs to read the same name twice.
        type(post).objects.filter(pk=post.pk).update(author=editor)
        self.assertNotContains(self.client.get(url), "<dt>Author</dt>")

    def test_a_link_within_the_blog_leads_to_the_blog(self):
        Domain.objects.create(site=self.site, host="ada.example", is_primary=True)
        link = {"type": "link", "url": "/about/", "children": [{"type": "text", "text": "Me"}]}
        text = {"root": {"type": "root", "children": [{"type": "paragraph", "children": [link]}]}}
        post = self.entry(author=self.sign_in(Role.AUTHOR), draft__content=text)
        self.act(post, "publish")
        (version,) = versions(post)
        response = self.client.get(self.version_url(post, version))
        self.assertRegex(response.text, r'href="https?://ada\.example(:\d+)?/about/"')

    def test_an_image_that_is_gone(self):
        values = {"file": "images/x.jpg", "width": 4, "height": 3, "alt": "Sea"}
        image = Image.objects.create(site=self.site, **values)
        post = self.entry(author=self.sign_in(Role.AUTHOR), draft__content=single(image))
        self.act(post, "publish")
        (version,) = versions(post)
        url = self.version_url(post, version)
        self.assertNotContains(self.client.get(url), "no longer exists")
        image.delete()
        self.assertContains(self.client.get(url), "no longer exists")

    def test_only_those_who_may_edit_the_entry_see_it(self):
        post, published, _draft = self.two_versions(self.sign_in(Role.AUTHOR))
        other = self.draft(self.people[Role.AUTHOR])
        self.assertEqual(self.client.get(self.version_url(other, published)).status_code, 404)

        self.sign_in(Role.CONTRIBUTOR)
        for url in (self.url("versions", post), self.version_url(post, published)):
            self.assertIn(self.client.get(url).status_code, {403, 404})


class DeleteTest(HistoryCase):
    def test_a_version_from_writing_is_deleted_for_good(self):
        post, published, draft = self.two_versions(self.sign_in(Role.AUTHOR))
        response = self.client.post(self.version_url(post, draft, "delete_version"))
        self.assertRedirects(response, self.url("versions", post))
        self.assertEqual(list(versions(post)), [published])

    def test_a_published_version_stays(self):
        post, published, draft = self.two_versions(self.sign_in(Role.AUTHOR))
        url = self.version_url(post, published, "delete_version")
        self.assertEqual(self.client.post(url).status_code, 403)
        self.assertEqual(versions(post).count(), 2)
        self.assertNotContains(self.client.get(self.version_url(post, published)), url)
        delete = self.version_url(post, draft, "delete_version")
        self.assertContains(self.client.get(self.version_url(post, draft)), delete)

    def test_nobody_else_deletes_one(self):
        post, _published, draft = self.two_versions(self.sign_in(Role.AUTHOR))
        url = self.version_url(post, draft, "delete_version")
        self.assertEqual(self.client.get(url).status_code, 405)
        self.sign_in(Role.CONTRIBUTOR)
        self.assertIn(self.client.post(url).status_code, {403, 404})
        self.assertEqual(versions(post).count(), 2)
