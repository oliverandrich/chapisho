# SPDX-License-Identifier: AGPL-3.0-or-later
import re
from datetime import UTC, datetime
from urllib.parse import urlsplit

from django.test import override_settings
from django.utils import timezone
from model_bakery import baker
from playwright.sync_api import expect

from chapisho.models import Domain, Membership, Post, PostDraft, Site, User
from tests.entries import make_entry, update_draft
from tests.browser import BrowserTestCase


# The studio's own start page, which tests.urls replaces.
@override_settings(ROOT_URLCONF="chapisho.urls")
class StudioTest(BrowserTestCase):
    def setUp(self):
        super().setUp()
        user = baker.make(User, username="grace")
        for name in ("Ada", "Bob"):
            site = Site.objects.create(name=name, slug=name.lower())
            baker.make(Membership, user=user, site=site, role="admin")
        self.sign_in(user)

    def test_the_switcher_leads_to_another_site(self):
        self.page.goto(self.url("/studio/"))
        expect(self.page.get_by_role("link", name="Bob")).to_be_hidden()

        self.page.get_by_role("button", name="Ada").click()
        self.page.get_by_role("link", name="Bob").click()
        self.page.wait_for_url(self.url("/studio/sites/bob/"))
        expect(self.page.get_by_role("button", name="Bob")).to_be_visible()
        # The menu is closed again on the new page.
        expect(self.page.get_by_role("link", name="Ada")).to_be_hidden()

    def test_each_page_opens_the_blog_in_a_new_tab(self):
        link = self.page.get_by_role("link", name="Open the blog")
        self.page.goto(self.url("/studio/sites/bob/"))
        expect(self.page.get_by_role("button", name="Bob")).to_be_visible()
        expect(link).to_have_count(0)

        Domain.objects.create(
            site=Site.objects.get(slug="ada"), host="ada.localhost", is_primary=True
        )
        start = self.url("/studio/sites/ada/posts/")
        self.page.goto(start)
        with self.context.expect_page() as opened:
            link.click()
        self.assertEqual(urlsplit(opened.value.url).hostname, "ada.localhost")
        opened.value.close()
        expect(self.page).to_have_url(start)

        self.page.set_viewport_size({"width": 390, "height": 800})
        expect(link).to_be_hidden()
        self.page.get_by_role("button", name="Menu").click()
        expect(link).to_be_visible()

    def test_a_narrow_screen_hides_the_navigation_behind_a_button(self):
        self.page.set_viewport_size({"width": 390, "height": 800})
        self.page.goto(self.url("/studio/sites/ada/"))
        navigation = self.page.get_by_role("navigation")
        expect(navigation).to_be_hidden()

        self.page.get_by_role("button", name="Menu").click()
        expect(navigation).to_be_visible()

        # The switcher opens inside the navigation without closing it.
        self.page.get_by_role("button", name="Ada").click()
        expect(self.page.get_by_role("link", name="Bob")).to_be_visible()

        width = self.page.evaluate("document.documentElement.scrollWidth")
        self.assertLessEqual(width, 390)

    def test_the_account_menu_signs_out(self):
        self.page.goto(self.url("/studio/sites/ada/"))
        self.page.get_by_role("button", name="Account").click()
        self.page.get_by_role("button", name="Sign out").click()
        self.page.wait_for_url(self.url("/studio/login/"))
        self.assertIsNone(self.logged_in_user())


@override_settings(ROOT_URLCONF="chapisho.urls")
class SearchTest(BrowserTestCase):
    def setUp(self):
        super().setUp()
        user = baker.make(User)
        site = Site.objects.create(name="Ada", slug="ada")
        baker.make(Membership, user=user, site=site, role="admin")
        self.sign_in(user)
        for title, status in (("Tea", "draft"), ("Green tea", "review"), ("Milk", "review")):
            make_entry(Post, site=site, draft__title=title, status=status, draft__revision=1)

    def test_the_list_follows_the_search_and_the_menu(self):
        page, start = self.page, self.url("/studio/sites/ada/posts/")
        page.goto(start)
        field, rows = page.get_by_role("searchbox"), page.locator("#found li")
        expect(rows).to_have_count(3)
        expect(page.locator("#hits")).to_be_empty()
        top = rows.first.bounding_box()

        # Nobody presses Enter, and the field keeps its focus and its text.
        field.press_sequentially("tea", delay=60)
        expect(rows).to_have_count(2)
        expect(page.locator("#hits")).to_have_text("2 results")
        self.assertEqual(rows.first.bounding_box(), top)
        expect(field).to_be_focused()
        expect(field).to_have_value("tea")
        expect(page).to_have_url(f"{start}?q=tea")

        page.get_by_role("combobox", name="Status").select_option("In review")
        expect(rows).to_have_count(1)
        expect(page).to_have_url(f"{start}?q=tea&status=review")

        page.get_by_role("button", name="Period").click()
        page.get_by_role("button", name="All of").click()
        page.get_by_role("combobox", name="Kind").select_option("Article")
        expect(page).to_have_url(re.compile(r"status=review&kind=article&period=\d{4}$"))
        expect(rows).to_have_count(1)

        # The address alone brings the same list.
        page.reload()
        expect(rows).to_have_count(1)
        expect(field).to_have_value("tea")

        page.get_by_role("link", name="Reset the filters").click()
        expect(rows).to_have_count(3)
        expect(field).to_have_value("")
        expect(page).to_have_url(start)

    def test_a_long_title_stays_on_one_line(self):
        long = "A walk along the river to the old lighthouse and back again before breakfast"
        PostDraft.objects.filter(title="Milk").update(title=long)
        page = self.page
        page.set_viewport_size({"width": 380, "height": 800})

        for path in ("/studio/sites/ada/", "/studio/sites/ada/posts/"):
            page.goto(self.url(path))
            heights = [
                page.get_by_role("link", name=name).evaluate("link => link.offsetHeight")
                for name in ("Green tea", long)
            ]
            self.assertEqual(heights[0], heights[1], path)
            width = page.evaluate("document.documentElement.scrollWidth")
            self.assertEqual(width, 380, path)

    def test_the_overview_leads_to_a_post_and_to_a_new_note(self):
        page = self.page
        page.goto(self.url("/studio/sites/ada/"))
        page.get_by_role("link", name="Green tea").click()
        expect(page.get_by_label("Title")).to_have_value("Green tea")

        page.goto(self.url("/studio/sites/ada/"))
        page.get_by_role("button", name="More kinds of posts").click()
        page.get_by_role("button", name="New note").click()
        expect(page).to_have_url(re.compile(r"/studio/sites/ada/posts/\d+/$"))

    def test_the_editor_leads_back_to_the_filtered_list(self):
        page, start = self.page, self.url("/studio/sites/ada/posts/")
        page.goto(start)
        # htmx brings the rows for the search, and with them the addresses of the editor.
        page.get_by_role("searchbox").press_sequentially("tea", delay=60)
        page.get_by_role("combobox", name="Status").select_option("In review")
        expect(page.locator("#hits")).to_have_text("1 result")
        page.get_by_role("link", name="Green tea").click()

        page.get_by_role("button", name="Details").click()
        page.get_by_role("button", name="Return to the author").click()
        expect(page.get_by_text("This is a draft again.")).to_be_visible()
        page.get_by_role("link", name="Posts").click()
        expect(page).to_have_url(f"{start}?q=tea&status=review")
        expect(page.get_by_role("searchbox")).to_have_value("tea")

    def test_the_calendar_turns_the_years_and_filters_by_month(self):
        draft = Post.objects.get(draft__title="Milk")
        update_draft(draft, updated_at=datetime(2024, 5, 9, tzinfo=UTC))
        page, start = self.page, self.url("/studio/sites/ada/posts/")
        # The page before brings no script of its own, and htmx swaps this one in.
        page.goto(self.url("/studio/sites/ada/"))
        page.get_by_role("navigation").get_by_role("link", name="Posts").click()
        opener = page.get_by_role("button", name="Period")
        expect(opener).to_contain_text("Any time")
        self.wait_for_script("period.mjs")

        opener.focus()
        page.keyboard.press("Enter")
        expect(page.get_by_role("button", name="Later year")).to_be_disabled()
        # Some browsers report a click on the icon of a disabled button.
        page.get_by_role("button", name="Later year").locator("svg").dispatch_event("click")
        expect(page.get_by_role("group", name=str(timezone.now().year))).to_be_visible()
        page.get_by_role("button", name="Earlier year").press("Enter")
        expect(page.get_by_role("group", name="2024")).to_be_visible()
        expect(page.get_by_role("button", name="Later year")).to_be_focused()
        expect(page.get_by_role("button", name="April 2024")).to_be_disabled()

        page.get_by_role("button", name="May 2024").press("Enter")
        expect(page.locator("#found li")).to_have_count(1)
        expect(page).to_have_url(f"{start}?period=2024-05")
        expect(page.locator("#period")).to_be_hidden()
        expect(opener).to_contain_text("May 2024")
        expect(opener).to_be_focused()

        opener.press("Enter")
        chosen = page.get_by_role("button", name="May 2024", exact=True)
        expect(chosen).to_have_attribute("aria-pressed", "true")
        page.locator("#period").get_by_role("button", name="Any time").click()
        expect(page.locator("#found li")).to_have_count(3)
        expect(page).to_have_url(start)


@override_settings(ROOT_URLCONF="chapisho.urls")
class SiteLifeTest(BrowserTestCase):
    def test_a_superadmin_creates_changes_and_deletes_a_site(self):
        self.sign_in(baker.make(User, is_superuser=True))
        page = self.page
        page.goto(self.url("/studio/"))
        page.get_by_role("link", name="Create a site").click()
        page.get_by_label("Name").fill("Ada's Notes")
        page.get_by_label("Domain").fill("ada.localhost")
        page.get_by_role("button", name="Create the site").click()
        page.wait_for_url(self.url("/studio/sites/adas-notes/"))

        page.get_by_role("link", name="Blog", exact=True).click()
        page.get_by_role("link", name="Domains").click()
        page.get_by_text("New domain").click()
        page.get_by_label("Domain", exact=True).fill("Bücher.localhost")
        page.get_by_role("button", name="Add the domain").click()
        page.get_by_role("button", name="Make xn--bcher-kva.localhost the primary").click()

        # The domain that lost the place offers to take it back.
        button = page.get_by_role("button", name="Make ada.localhost the primary")
        expect(button).to_be_visible()

        page.get_by_role("link", name="General").click()
        page.get_by_label("Name", exact=True).fill("Ada")
        page.get_by_role("button", name="Save changes").click()
        expect(page.get_by_role("status")).to_have_text("Saved.")

        # The address in the browser stays usable after a boosted visit to the account pages.
        page.get_by_role("button", name="Account").click()
        page.get_by_role("link", name="Passkeys").click()
        page.get_by_role("link", name="Blog", exact=True).click()

        page.get_by_role("link", name="Delete the site").click()
        page.get_by_label("Name of the site", exact=True).fill("Ada")
        page.get_by_role("button", name="Delete for good").click()
        expect(page.get_by_role("link", name="Create a site")).to_be_visible()
        self.assertFalse(Site.objects.exists())
