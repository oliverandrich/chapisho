# SPDX-License-Identifier: AGPL-3.0-or-later
"""The arrows of the lists that somebody orders, with the keyboard."""

from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from model_bakery import baker
from playwright.sync_api import expect

from chapisho.models import Link, Membership, Post, ProfileLink, Series, Site, User
from tests.entries import make_entry
from tests.browser import BrowserTestCase
from tests.test_writing import written


@override_settings(ROOT_URLCONF="chapisho.urls")
class OrderTest(BrowserTestCase):
    def setUp(self):
        super().setUp()
        self.site = Site.objects.create(name="Ada", slug="ada")
        self.user = baker.make(User)
        baker.make(Membership, user=self.user, site=self.site, role="admin")
        self.sign_in(self.user)

    def assert_moves(self, rows, names):
        """Two presses move the last row to the top, and a third one changes nothing."""

        first, second, last = names
        up = rows.get_by_role("button", name=f"Move {last} up")
        up.focus()
        for order in ([first, last, second], [last, first, second]):
            self.page.keyboard.press("Enter")
            for number, name in enumerate(order):
                expect(rows.nth(number)).to_contain_text(name)
            expect(up).to_be_focused()

        # At the top the arrow keeps the focus, so somebody can go on from there.
        expect(up).to_have_attribute("aria-disabled", "true")
        expect(up).to_have_css("opacity", "1")
        sent = []
        self.page.on("request", lambda request: sent.append(request.url))
        self.page.keyboard.press("Enter")
        self.page.wait_for_timeout(200)
        self.assertEqual(sent, [])
        expect(up).to_be_focused()

        # Nobody sees the arrow of the last row that leads nowhere, unless it has the focus.
        idle = rows.get_by_role("button", name=f"Move {second} down")
        expect(idle).to_have_attribute("aria-disabled", "true")
        expect(idle).to_have_css("opacity", "0")

    def test_a_link_of_the_menu_keeps_the_focus(self):
        names = ["One", "Two", "Three"]
        for position, title in enumerate(names):
            Link.objects.create(
                site=self.site,
                place="menu",
                title=title,
                url="https://a.example",
                position=position,
            )

        self.page.goto(self.url(reverse("menu_settings", args=["ada"])))
        self.assert_moves(self.page.locator("#menu-links > li"), names)

    def test_a_link_of_the_profile_keeps_the_focus(self):
        names = ["a.example", "b.example", "c.example"]
        for position, host in enumerate(names):
            ProfileLink.objects.create(
                user=self.user, url=f"https://{host}", service="website", position=position
            )

        self.page.goto(self.url(reverse("profile")))
        self.assert_moves(self.page.locator("li:has([name=direction])"), names)

    def test_a_part_of_a_series_keeps_the_focus(self):
        names = ["One", "Two", "Three"]
        for title in names:
            post = make_entry(
                Post,
                site=self.site,
                draft__title=title,
                slug=title.lower(),
                draft__content=written("a"),
            )
            post.publish(timezone.now())
            post.set_series("By bike")
            post.save()

        self.page.goto(self.url(f"/studio/sites/ada/series/{Series.objects.get().pk}/"))
        self.assert_moves(self.page.locator("#parts li"), names)
