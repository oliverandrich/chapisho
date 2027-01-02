# SPDX-License-Identifier: AGPL-3.0-or-later
"""Both ways into a team, from the invitation to the site."""

from django.test import override_settings
from model_bakery import baker
from playwright.sync_api import expect

from chapisho.models import Membership, Site, User
from tests.browser import PasskeyBrowserTestCase


# The studio's own start page, which tests.urls replaces.
@override_settings(ROOT_URLCONF="chapisho.urls")
class InvitationTest(PasskeyBrowserTestCase):
    def setUp(self):
        super().setUp()
        self.ada = Site.objects.create(name="Ada", slug="ada")
        self.admin = baker.make(User)
        baker.make(Membership, user=self.admin, site=self.ada, role="admin")

    def invitation_link(self) -> str:
        """The link an admin receives on the team page."""

        self.sign_in(self.admin)
        page = self.page
        page.goto(self.url("/studio/sites/ada/"))
        page.get_by_role("link", name="Access").click()
        if User.USERNAME_FIELD == "email":
            self.skipTest("The link goes out by mail.")

        page.get_by_text("Invite a person").click()
        page.get_by_label("Whom is the link for?").fill("Joan")
        page.get_by_label("Role", exact=True).select_option("author")
        page.get_by_role("button", name="Create an invitation").click()
        link = page.locator("[data-invitation-link]").inner_text()

        expect(page.locator("nav [aria-current=page]")).to_have_text("Team")

        # A new visit shows the link no more.
        page.goto(self.url("/studio/sites/ada/team/"))
        expect(page.get_by_role("button", name="Withdraw the invitation for Joan")).to_be_visible()
        expect(page.locator("[data-invitation-link]")).to_have_count(0)

        self.context.clear_cookies()
        return link

    def assert_author_of_ada(self, user) -> None:
        membership = Membership.objects.get(user=user, site=self.ada)
        self.assertEqual(membership.role, "author")
        expect(self.page.get_by_role("heading", name="Ada")).to_be_visible()

    def test_a_new_person_registers_and_lands_on_the_site(self):
        page = self.page
        page.goto(self.invitation_link())
        page.fill("#username", "joan")
        page.get_by_role("button", name="Create a passkey").click()
        page.click("[data-codes-saved] button")
        page.click("[data-continue]")
        page.wait_for_url(self.url("/studio/sites/ada/"))

        self.assert_author_of_ada(User.objects.get(username="joan"))

    def join_with_this_account(self) -> None:
        button = self.page.get_by_role("button", name="Join with this account")
        expect(button).to_be_visible()
        # By then join.mjs has filled in the token.
        self.page.wait_for_load_state()
        button.click()

    def test_an_existing_account_signs_in_and_joins(self):
        link = self.invitation_link()
        user = baker.make(User)
        self.holds_passkey_of(user)

        page = self.page
        page.goto(link)
        page.get_by_role("link", name="I already have an account").click()
        # Autofill offers the passkey, and the authenticator confirms it at once.
        self.join_with_this_account()
        page.wait_for_url(self.url("/studio/sites/ada/"))

        expect(page.get_by_role("status")).to_have_text("Welcome to Ada.")
        self.assert_author_of_ada(user)

    def test_a_new_link_in_the_same_tab_replaces_the_old_one(self):
        link = self.invitation_link()
        self.sign_in(baker.make(User))

        page = self.page
        page.goto(self.url("/studio/invite/#expired"))
        # Only the fragment changes, so the browser does not load the page again.
        page.evaluate("(hash) => { location.hash = hash }", link.partition("#")[2])
        self.wait_until("!location.hash")
        page.get_by_role("button", name="Join with this account").click()
        page.wait_for_url(self.url("/studio/sites/ada/"))

    def test_another_account_takes_over_the_link(self):
        link = self.invitation_link()
        user = baker.make(User)
        self.sign_in(baker.make(User))

        page = self.page
        page.goto(link)
        page.get_by_role("button", name="Use another account").click()
        self.holds_passkey_of(user)
        page.get_by_role("link", name="I already have an account").click()
        # Autofill offers the passkey, and the authenticator confirms it at once.
        self.join_with_this_account()
        page.wait_for_url(self.url("/studio/sites/ada/"))

        self.assert_author_of_ada(user)

    def test_the_form_opens_from_a_link_and_forgets_the_role(self):
        self.sign_in(self.admin)
        page = self.page
        page.goto(self.url("/studio/sites/ada/team/"))
        role = page.get_by_label("Role", exact=True)
        expect(role).to_be_hidden()

        page.get_by_text("Invite a person").click()
        expect(role).to_have_value("author")
        role.select_option("editor")
        page.get_by_role("button", name="Create an invitation").click()
        expect(page.get_by_text("This field is required.")).to_be_visible()
        expect(role).to_have_value("editor")

        # The next invitation must not start with more rights than usual.
        page.get_by_role("button", name="Cancel").click()
        expect(role).to_be_hidden()
        page.get_by_text("Invite a person").click()
        expect(role).to_have_value("author")
        page.keyboard.press("Escape")
        expect(role).to_be_hidden()

    def test_an_admin_changes_a_role_and_removes_a_member(self):
        author = baker.make(User)
        membership = baker.make(Membership, user=author, site=self.ada, role="author")
        self.sign_in(self.admin)

        page = self.page
        page.goto(self.url("/studio/sites/ada/team/"))
        page.get_by_role("button", name=f"Change the role of {author}").click()
        page.get_by_role("combobox", name=f"Role of {author}").select_option("editor")
        page.get_by_role("button", name="Save the role").click()
        expect(page.get_by_role("status")).to_have_text("Saved.")
        membership.refresh_from_db()
        self.assertEqual(membership.role, "editor")

        page.get_by_role("button", name=f"Remove {author}").click()
        page.get_by_role("button", name="Remove from the team").click()
        expect(page.get_by_role("button", name=f"Remove {author}")).to_have_count(0)
        self.assertFalse(Membership.objects.filter(user=author).exists())
