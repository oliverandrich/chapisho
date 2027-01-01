# SPDX-License-Identifier: AGPL-3.0-or-later
"""The small editor for descriptions, in a browser."""

from django.test import override_settings
from django.utils import translation
from model_bakery import baker
from playwright.sync_api import expect

from chapisho import content
from chapisho.models import Membership, Series, Site, Tag, User
from tests.browser import BrowserTestCase
from tests.test_content import document, paragraph

PASTE = """(node, [html, text]) => {
    const data = new DataTransfer();
    if (html) data.setData("text/html", html);
    data.setData("text/plain", text);
    const options = { clipboardData: data, bubbles: true, cancelable: true };
    node.dispatchEvent(new ClipboardEvent("paste", options));
}"""


@override_settings(ROOT_URLCONF="chapisho.urls")
class DescriptionTest(BrowserTestCase):
    def setUp(self):
        super().setUp()
        self.site = Site.objects.create(name="Ada", slug="ada")
        self.user = baker.make(User)
        baker.make(Membership, user=self.user, site=self.site, role="admin")
        self.sign_in(self.user)
        self.field = self.page.get_by_role("textbox", name="Description")
        self.bar = self.page.get_by_role("toolbar", name="Format text")

    def open_tag(self, text: str = "") -> Tag:
        description = document(paragraph(text)) if text else {}
        tag = Tag.objects.create(site=self.site, name="Sea", slug="sea", description=description)
        self.page.goto(self.url(f"/studio/sites/ada/tags/{tag.pk}/"))
        return tag

    def save(self, name: str = "Save changes") -> None:
        self.page.get_by_role("button", name=name).click()
        expect(self.field).not_to_be_visible()

    def html(self, item: Tag | Series | Site) -> str:
        item.refresh_from_db()
        return content.render_description(item.description)

    def test_the_field_works_after_a_quick_change_of_pages(self):
        held = []
        self.page.route("**/js/editor/data.mjs", held.append)
        self.page.goto(self.url("/studio/sites/ada/settings/domains/"))
        general = self.page.get_by_role("link", name="General", exact=True)
        with self.page.expect_request("**/js/editor/data.mjs"):
            general.click()

        # Somebody goes on before the scripts of the field are there.
        self.page.get_by_role("link", name="Domains", exact=True).click()
        expect(self.page.get_by_role("heading", name="Domains", exact=True)).to_be_visible()
        for route in held:
            route.continue_()
        self.page.wait_for_load_state("networkidle")

        general.click()
        expect(self.field).to_be_editable()
        self.field.fill("Waves")
        self.page.get_by_role("button", name="Save changes").click()
        expect(self.page.get_by_role("status")).to_have_text("Saved.")
        self.assertEqual(self.html(self.site), "<p>Waves</p>")

    def test_words_get_bold_and_a_link(self):
        tag = self.open_tag()
        self.page.get_by_text("Description", exact=True).click()
        expect(self.field).to_be_focused()
        self.page.keyboard.type("Waves")
        self.page.keyboard.press("Enter")
        self.page.keyboard.type("Coast")
        for _letter in "Coast":
            self.page.keyboard.press("Shift+ArrowLeft")
        self.bar.get_by_role("button", name="Bold").click()
        # Blocks belong to posts and pages alone.
        for name in ("Heading", "Subheading", "Quote", "Turn into a link card"):
            expect(self.bar.get_by_role("button", name=name, exact=True)).to_have_count(0)
        self.bar.get_by_role("button", name="Link", exact=True).click()
        self.page.keyboard.type("coast.example")
        # Enter belongs to the link here and does not send the form.
        self.page.keyboard.press("Enter")
        expect(self.field.get_by_role("link")).to_have_text("Coast")
        self.save()
        self.assertEqual(
            self.html(tag),
            '<p>Waves</p><p><a href="https://coast.example"><strong>Coast</strong></a></p>',
        )

        # A boosted link opens the page again, without loading it anew.
        self.page.get_by_role("link", name="Sea").click()
        expect(self.field.get_by_role("link")).to_have_text("Coast")
        self.field.click()
        self.page.keyboard.press("ControlOrMeta+a")
        self.page.keyboard.press("Backspace")
        self.save()
        tag.refresh_from_db()
        self.assertEqual(tag.description, {})

    def test_a_pasted_page_leaves_paragraphs(self):
        if self.browser.browser_type.name == "firefox":
            self.skipTest("Firefox gives a page's own paste event no data.")
        tag = self.open_tag()
        self.field.click()
        html = "<h2>Big</h2><ul><li>One</li><li><em>Two</em></li></ul><blockquote>Said</blockquote>"
        self.field.evaluate(PASTE, [html, "plain"])
        self.save()
        self.assertEqual(self.html(tag), "<p>Big</p><p>One</p><p><em>Two</em></p><p>Said</p>")

    def test_blank_lines_of_a_pasted_text_leave_no_paragraphs(self):
        if self.browser.browser_type.name == "firefox":
            self.skipTest("Firefox gives a page's own paste event no data.")
        tag = self.open_tag()
        self.field.click()
        self.field.evaluate(PASTE, ["", "One\n\nTwo"])
        expect(self.field.locator("p")).to_have_text(["One", "Two"])
        self.save()
        self.assertEqual(self.html(tag), "<p>One</p><p>Two</p>")

    def test_a_refused_text_stays_in_the_editor(self):
        tag = self.open_tag("x" * 1000)
        self.field.click()
        self.page.keyboard.type("y")
        self.page.get_by_role("button", name="Save changes").click()
        expect(self.page.locator(".error-message")).to_contain_text("1000 characters")
        expect(self.field).to_contain_text("y")
        self.assertNotIn("y", self.html(tag))

    def test_cancelling_a_new_series_empties_it(self):
        page = self.page
        page.goto(self.url("/studio/sites/ada/series/"))
        plus = page.get_by_text("New series", exact=True)
        plus.click()
        self.field.click()
        page.keyboard.type("Along the coast")
        # Escape would discard the text.
        page.keyboard.press("Escape")
        expect(self.field).to_have_text("Along the coast")
        page.get_by_role("button", name="Cancel").click()

        plus.click()
        expect(self.field).to_have_text("")
        page.get_by_label("Name").fill("Walks")
        self.field.click()
        page.keyboard.type("By the sea")
        page.get_by_role("button", name="Add the series").click()
        expect(page.get_by_role("link", name="Walks")).to_be_visible()
        self.assertEqual(self.html(Series.objects.get()), "<p>By the sea</p>")

    def test_the_settings_of_a_site_have_one_too(self):
        self.page.goto(self.url("/studio/sites/ada/settings/"))
        self.field.click()
        self.page.keyboard.type("A blog about waves")
        self.page.get_by_role("button", name="Save changes").click()
        expect(self.page.get_by_role("status")).to_be_visible()
        self.assertEqual(self.html(self.site), "<p>A blog about waves</p>")

    def test_its_buttons_speak_the_language_of_the_person(self):
        self.context.add_cookies([{"name": "django_language", "value": "de", "url": self.url("/")}])
        self.open_tag("Wellen")
        with translation.override("de"):
            names = [translation.gettext(each) for each in ("Bold", "Strikethrough", "Link")]
        self.page.locator("description-editor [role=textbox]").click()
        self.page.keyboard.press("ControlOrMeta+a")
        for name in names:
            expect(self.page.get_by_role("button", name=name, exact=True)).to_be_visible()
