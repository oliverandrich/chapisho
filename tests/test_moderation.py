# SPDX-License-Identifier: AGPL-3.0-or-later
"""The studio's list of webmentions: what waits, what readers see and what is hidden."""

import re

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils.html import escape

from chapisho.models import BlockedHost, Membership, Mention, Page, Post
from tests.entries import make_entry
from tests.test_writing import WritingCase

Status = Mention.Status
CHECKED = "/studio/sites/ada/mentions/checked/"
BLOCKED = "/studio/sites/ada/mentions/blocked/"


class ModerationTest(WritingCase):
    def setUp(self):
        super().setUp()
        self.post = make_entry(Post, site=self.site, draft__title="Beach", draft__revision=1)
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
        values |= {"post": self.post, "author_name": name, "status": status}
        return Mention.objects.create(**(values | fields))

    def change(self, mention: Mention, action: str):
        return self.client.post(f"/studio/sites/ada/mentions/{mention.pk}/", {"action": action})

    def test_the_list_shows_and_filters_the_origin(self):
        self.mention("Eve")
        self.mention("Bob", origin=Mention.Origin.MASTODON, person="@bob@other.example")
        page = self.client.get("/studio/sites/ada/mentions/").content.decode()
        for name in ("Webmention", "Mastodon"):
            self.assertRegex(page, rf"</svg>\s*{name}\s*</span>")
        for query, expected in {
            "?origin=webmention": ["Eve"],
            "?origin=mastodon": ["Bob"],
            "?origin=other": ["Bob", "Eve"],
        }.items():
            with self.subTest(query):
                self.assertEqual(self.names(query), expected)

    def test_only_editors_decide(self):
        mention = self.mention()
        for role, status in ((Membership.Role.EDITOR, 200), (Membership.Role.AUTHOR, 403)):
            self.sign_in(role)
            with self.subTest(role):
                self.assertEqual(self.client.get("/studio/sites/ada/mentions/").status_code, status)
                overview = self.client.get("/studio/sites/ada/").content.decode()
                self.assertEqual('href="/studio/sites/ada/mentions/"' in overview, status == 200)

        self.assertEqual(self.change(mention, "show").status_code, 403)
        mention.refresh_from_db()
        self.assertEqual(mention.status, Status.WAITING)

    def names(self, query: str = "", path: str = "/studio/sites/ada/mentions/") -> list[str]:
        page = self.client.get(path + query).content.decode()
        return re.findall(r">By ([^<]+)<", page)

    def test_one_page_for_what_waits_and_one_for_the_rest(self):
        for name, status in (
            ("Waiting", Status.WAITING),
            ("Shown", Status.SHOWN),
            ("Hidden", Status.HIDDEN),
            ("Unchecked", Status.NEW),
        ):
            self.mention(name, status)

        self.assertEqual(self.names(), ["Waiting"])
        for query, names in {
            "": ["Hidden", "Shown"],
            "?status=shown": ["Shown"],
            "?status=hidden": ["Hidden"],
            "?status=waiting": ["Hidden", "Shown"],
            "?q=shown": ["Shown"],
        }.items():
            with self.subTest(query=query):
                self.assertEqual(self.names(query, CHECKED), names)

    def test_the_status_is_shown_where_it_differs(self):
        self.mention()
        self.mention("Bob", Status.SHOWN)
        for path, count in {
            "/studio/sites/ada/mentions/": 0,
            "/studio/sites/ada/": 1,
            CHECKED: 1,
        }.items():
            with self.subTest(path=path):
                self.assertContains(self.client.get(path), "data-stage=", count=count)

    def test_the_navigation_counts_what_waits_and_opens_there(self):
        self.mention("Shown", Status.SHOWN)
        self.assertNotContains(self.client.get("/studio/sites/ada/posts/"), "waiting</span>")

        self.mention("A")
        self.mention("B")
        elsewhere = self.client.get("/studio/sites/ada/posts/")
        self.assertContains(elsewhere, '2<span class="sr-only"> waiting</span>')
        self.assertNotContains(elsewhere, f'href="{CHECKED}"')
        for path in ("/studio/sites/ada/mentions/", CHECKED, BLOCKED):
            with self.subTest(path=path):
                page = self.client.get(path)
                self.assertContains(page, f'href="{CHECKED}"')
                self.assertContains(page, f'href="{BLOCKED}"')
                self.assertContains(page, 'aria-current="page"', count=1)

    def test_an_author_sees_no_number(self):
        self.mention()
        self.sign_in(Membership.Role.AUTHOR)
        self.assertNotContains(self.client.get("/studio/sites/ada/posts/"), "waiting</span>")

    def test_the_overview_shows_what_waits_and_stays(self):
        self.mention("Shown", Status.SHOWN)
        first, *_rest = [self.mention(f"M{number}") for number in range(5)]
        self.assertEqual(self.names(path="/studio/sites/ada/"), ["M4", "M3", "M2", "M1", "M0"])
        self.assertNotContains(self.client.get("/studio/sites/ada/"), "wait for approval")

        self.mention("M5")
        response = self.client.get("/studio/sites/ada/")
        self.assertEqual(self.names(path="/studio/sites/ada/"), ["M5", "M4", "M3", "M2", "M1"])
        self.assertContains(response, '<a href="/studio/sites/ada/mentions/" class="button-link">')
        self.assertContains(response, "6 reactions wait for approval")

        address = f"/studio/sites/ada/mentions/{first.pk}/"
        response = self.client.post(address, {"action": "show", "back": "site"})
        self.assertRedirects(response, "/studio/sites/ada/")
        page = self.client.get("/studio/sites/ada/").content.decode()
        self.assertEqual(page.count('name="back" value="site"'), 5)

    def test_the_search_and_the_kind(self):
        self.mention("Eve", title="Five walks")
        self.mention("Bob", host="bob.example", kind=Mention.Kind.REPLY)
        # Without a name the host stands for it.
        self.mention("Cleo", author_name="", kind=Mention.Kind.LIKE)

        for query, names in {
            "?q=eve": ["Cleo", "Eve"],
            "?q=bob.example": ["Bob"],
            "?q=walks+five": ["Eve"],
            "?q=by+cleo": ["Cleo"],
            "?q=%00": ["Cleo", "Bob", "Eve"],
            "?kind=reply": ["Bob"],
            "?kind=x": ["Cleo", "Bob", "Eve"],
            "?q=eve&kind=like": ["Cleo"],
        }.items():
            with self.subTest(query=query):
                self.assertEqual(self.names(query), names)
        self.assertContains(
            self.client.get("/studio/sites/ada/mentions/?q=zebra"), "No entry matches"
        )

    def test_the_address_of_a_search_names_only_what_is_set(self):
        response = self.client.get("/studio/sites/ada/mentions/?q=eve&kind=")
        self.assertEqual(response["HX-Replace-Url"], "/studio/sites/ada/mentions/?q=eve")

    def test_a_decision_leads_back_to_the_same_list(self):
        waiting, shown = self.mention(), self.mention("Bob", Status.SHOWN)
        for mention, back, path in (
            (waiting, "mentions", "/studio/sites/ada/mentions/"),
            (waiting, "mentions", "/studio/sites/ada/mentions/?q=by&kind=mention"),
            (shown, "decided_mentions", CHECKED),
            (shown, "decided_mentions", f"{CHECKED}?q=by&status=shown"),
        ):
            with self.subTest(path=path):
                _path, _mark, query = path.partition("?")
                address = f"/studio/sites/ada/mentions/{mention.pk}/" + (
                    f"?{query}" if query else ""
                )
                page = self.client.get(path)
                self.assertContains(page, f'action="{escape(address)}"')
                self.assertContains(page, f'name="back" value="{back}"')

                response = self.client.post(address, {"action": "hide", "back": back})
                self.assertRedirects(response, path)
                mention.save()

    def test_a_decision_made_elsewhere_meanwhile_keeps_the_list(self):
        mention = self.mention(status=Status.SHOWN)
        address = f"/studio/sites/ada/mentions/{mention.pk}/"
        for back, path in {
            "mentions": "/studio/sites/ada/mentions/",
            "team": "/studio/sites/ada/mentions/",
        }.items():
            with self.subTest(back=back):
                response = self.client.post(address, {"action": "hide", "back": back})
                self.assertRedirects(response, path)

    def test_the_introduction_leaves_with_the_first_mention(self):
        words = "links from other sites and replies from Mastodon"
        page = self.client.get("/studio/sites/ada/mentions/")
        self.assertContains(page, words)
        # The filters replace this part, also after somebody decided on the last mention.
        self.assertContains(page, 'id="found"')

        self.mention(status=Status.SHOWN)
        page = self.client.get("/studio/sites/ada/mentions/")
        self.assertNotContains(page, words)
        self.assertContains(page, "Nothing waits for your approval.")

    def test_a_hint_names_what_an_approval_means(self):
        hint = "later ones from the same site appear immediately"
        self.mention(status=Status.SHOWN)
        self.mention("Bob")
        for path, count in {
            "/studio/sites/ada/mentions/": 1,
            "/studio/sites/ada/": 1,
            CHECKED: 0,
        }.items():
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).content.decode().count(hint), count)

    def test_a_block_removes_every_mention_of_the_site(self):
        first = self.mention("Eve", host="eve.example")
        self.mention("Cleo", Status.SHOWN, host="blog.eve.example")
        self.mention("Dan", Status.NEW, host="eve.example")
        self.mention("Bob", host="bobeve.example")
        foreign = self.entry(site=self.other_site)
        self.mention("Fay", site=self.other_site, post=foreign, host="eve.example")

        response = self.client.get("/studio/sites/ada/mentions/")
        self.assertContains(response, "deletes 2 reactions from eve.example")
        self.assertContains(response, "deletes 1 reaction from bobeve.example")
        address = f"/studio/sites/ada/mentions/{first.pk}/?q=e"
        response = self.client.post(address, {"action": "block"}, follow=True)
        self.assertRedirects(response, "/studio/sites/ada/mentions/?q=e")
        self.assertContains(response, "Blocked eve.example.")

        self.assertEqual(self.names(), ["Bob"])
        left = Mention.objects.values_list("author_name", flat=True)
        self.assertEqual(set(left), {"Bob", "Fay"})
        self.assertEqual(BlockedHost.objects.get().host, "eve.example")

    def test_a_block_of_a_www_host_spares_its_neighbours(self):
        # Without "www." the host may be a suffix that many sites share.
        first = self.mention("Eve", host="www.gov.example")
        self.mention("Bare", host="gov.example")
        self.mention("Town", host="town.gov.example")

        response = self.client.get("/studio/sites/ada/mentions/")
        self.assertContains(response, "deletes 2 reactions from www.gov.example")
        self.change(first, "block")

        self.assertEqual(self.names(), ["Town"])

    def test_a_block_is_found_and_lifted(self):
        self.assertContains(self.client.get(BLOCKED), "No site is blocked.")
        block = BlockedHost.objects.create(site=self.site, host="eve.example")
        BlockedHost.objects.create(site=self.site, host="spam.example")
        foreign = BlockedHost.objects.create(site=self.other_site, host="other.example")

        page = self.client.get(BLOCKED)
        self.assertContains(page, "spam.example")
        self.assertNotContains(page, "other.example")
        found = self.client.get(f"{BLOCKED}?q=example+EVE")
        self.assertContains(found, "eve.example")
        self.assertNotContains(found, "spam.example")
        self.assertContains(self.client.get(f"{BLOCKED}?q=zebra"), "No entry matches")

        self.assertEqual(self.client.post(f"{BLOCKED}{foreign.pk}/").status_code, 404)
        self.assertEqual(self.client.get(f"{BLOCKED}{block.pk}/").status_code, 405)
        response = self.client.post(f"{BLOCKED}{block.pk}/?q=e", follow=True)
        self.assertRedirects(response, f"{BLOCKED}?q=e")
        self.assertFalse(BlockedHost.objects.filter(pk=block.pk).exists())

    def test_a_shared_host_cannot_be_blocked(self):
        mention = self.mention(host="eve.medium.com")
        self.assertNotContains(self.client.get("/studio/sites/ada/mentions/"), "Block the site")
        self.assertEqual(self.change(mention, "block").status_code, 400)
        self.assertFalse(BlockedHost.objects.exists())

    def test_the_number_of_queries_stays(self):
        def fill() -> None:
            number = Mention.objects.count()
            self.mention(f"A{number}", post=self.entry())
            self.mention(f"B{number}", post=None, page=self.entry(Page))

        fill()
        self.client.get("/studio/sites/ada/mentions/")
        with CaptureQueriesContext(connection) as few:
            self.client.get("/studio/sites/ada/mentions/")

        fill()
        with self.assertNumQueries(len(few)):
            self.client.get("/studio/sites/ada/mentions/")

    def test_the_decisions(self):
        mention = self.mention()
        for action, status, message in (
            ("show", Status.SHOWN, "New reactions from eve.example appear immediately."),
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

    def change_selected(self, action: str, *mentions: Mention, query: str = "", **data):
        data |= {"action": action, "selected": [mention.pk for mention in mentions]}
        return self.client.post(f"/studio/sites/ada/mentions/selected/{query}", data, follow=True)

    def test_a_decision_about_several(self):
        first, second, other = (self.mention(name) for name in ("A", "B", "C"))
        for action, status, message in (
            ("show", Status.SHOWN, "Readers see 2 reactions now."),
            ("hide", Status.HIDDEN, "2 reactions are hidden."),
        ):
            with self.subTest(action):
                response = self.change_selected(action, first, second)
                self.assertContains(response, message)
                found = Mention.objects.filter(status=status)
                self.assertEqual(set(found), {first, second})

        self.assertEqual(self.client.get("/studio/sites/ada/mentions/selected/").status_code, 405)
        self.assertEqual(self.change_selected("block", first).status_code, 400)
        response = self.change_selected("delete", first, second)
        self.assertContains(response, "2 reactions are deleted.")
        self.assertEqual(Mention.objects.get(), other)

    def test_a_decision_about_several_leads_back_to_the_same_list(self):
        mention = self.mention(status=Status.SHOWN)
        query = "?q=by&status=shown"
        page = self.client.get(CHECKED + query)
        self.assertContains(page, f'action="/studio/sites/ada/mentions/selected/{escape(query)}"')
        response = self.change_selected("hide", mention, query=query, back="decided_mentions")
        self.assertRedirects(response, CHECKED + query)

    def test_an_empty_one_is_not_shown_with_others(self):
        full = self.mention(status=Status.HIDDEN)
        empty = self.mention("Gone", Status.HIDDEN, url="", text="")
        response = self.change_selected("show", full, empty)
        self.assertContains(response, "Readers see 1 reaction now.")
        self.assertContains(response, "1 webmention stays hidden")
        self.assertEqual(Mention.objects.get(status=Status.SHOWN), full)

    def test_only_checked_mentions_of_the_site_are_changed_with_others(self):
        foreign, unchecked = self.mention("A", site=self.other_site), self.mention("B", Status.NEW)
        self.change_selected("show", foreign, unchecked)
        self.change_selected("delete", foreign, unchecked)
        self.assertEqual(Mention.objects.filter(status=Status.SHOWN).count(), 0)
        self.assertEqual(Mention.objects.count(), 2)

        mention = self.mention()
        self.sign_in(Membership.Role.AUTHOR)
        self.assertEqual(self.change_selected("delete", mention).status_code, 403)

    def test_the_overview_selects_nothing(self):
        self.mention()
        self.assertContains(self.client.get("/studio/sites/ada/mentions/"), 'name="selected"')
        self.assertNotContains(self.client.get("/studio/sites/ada/"), 'name="selected"')

    def test_a_hidden_one_whose_page_is_gone_stays_hidden(self):
        mention = self.mention(status=Status.HIDDEN, url="", text="")
        response = self.client.get(CHECKED)
        self.assertContains(response, "eve.example")
        # The bar for several mentions has the button too.
        self.assertNotContains(response, 'value="show" aria-describedby')
        self.assertEqual(self.change(mention, "show").status_code, 400)

    def test_a_shared_host_promises_no_trust(self):
        mention = self.mention(host="bsky.brid.gy")
        response = self.client.get(self.change(mention, "show")["Location"])
        self.assertContains(response, "Readers see it now.")
        self.assertNotContains(response, "New reactions from")

    def test_mentions_of_another_site_and_unchecked_ones(self):
        for mention in (self.mention("A", site=self.other_site), self.mention("B", Status.NEW)):
            with self.subTest(mention):
                self.assertEqual(self.change(mention, "delete").status_code, 404)
        self.assertEqual(Mention.objects.count(), 2)

    def test_the_words_of_a_stranger_stay_text(self):
        self.mention(text="<script>alert(1)</script>", title="<b>x</b>")
        response = self.client.get("/studio/sites/ada/mentions/")
        self.assertContains(response, "&lt;script&gt;alert(1)")
        self.assertNotContains(response, "<b>x</b>")
