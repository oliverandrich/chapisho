# SPDX-License-Identifier: AGPL-3.0-or-later
"""A blog with a password, from the settings to the reader, in Chromium."""

from urllib.parse import urlsplit

from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from model_bakery import baker
from playwright.sync_api import expect

from chapisho.models import Domain, Membership, Post, Site, User
from tests.entries import make_entry
from tests.browser import BrowserTestCase
from tests.test_writing import written


@override_settings(ROOT_URLCONF="chapisho.urls")
class AccessTest(BrowserTestCase):
    def test_a_password_for_the_whole_blog(self):
        site = Site.objects.create(name="Ada", slug="ada")
        Domain.objects.create(site=site, host="ada.localhost", is_primary=True)
        admin = baker.make(User)
        baker.make(Membership, user=admin, site=site, role="admin")
        post = make_entry(
            Post,
            site=site,
            draft__title="Fog",
            slug="fog",
            draft__content=written("For the family"),
        )
        post.publish(timezone.now())

        self.sign_in(admin)
        self.page.goto(self.url(reverse("access_settings", args=["ada"])))
        self.page.get_by_label("Password", exact=True).fill("fog and sea")
        self.page.get_by_role("button", name="Save").click()
        expect(self.page.get_by_role("status")).to_have_text("Saved.")
        self.page.get_by_role("link", name="Overview").click()
        expect(self.page.get_by_text("Only people with the password")).to_be_visible()

        port = urlsplit(self.url("/")).port
        blog = f"http://ada.localhost:{port}"
        reader = self.new_page()
        reader.goto(f"{blog}/{post.address}/")
        expect(reader.get_by_role("heading", level=1)).to_have_text("This blog needs a password")
        expect(reader.get_by_text("For the family")).to_have_count(0)
        # The styles of the theme arrive without the password.
        button = reader.get_by_role("button", name="Open")
        expect(button).to_have_css("font-weight", "600")

        field = reader.get_by_label("Password")
        field.fill("sea")
        field.press("Enter")
        expect(reader.get_by_role("alert")).to_be_visible()
        field.fill("fog and sea")
        button.click()
        expect(reader).to_have_url(f"{blog}/{post.address}/")
        expect(reader.get_by_text("For the family")).to_be_visible()

        reader.get_by_role("link", name="Ada").first.click()
        expect(reader.get_by_role("link", name="Fog")).to_be_visible()
        expect(reader.get_by_role("link", name="Feed")).to_have_count(0)
