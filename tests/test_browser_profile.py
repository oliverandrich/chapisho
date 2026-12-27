# SPDX-License-Identifier: AGPL-3.0-or-later
"""The page with the profile of a person."""

from django.test import override_settings
from model_bakery import baker
from playwright.sync_api import Route, expect

from chapisho.models import Membership, ProfileLink, Site, User
from tests.browser import BrowserTestCase
from tests.utils import image_file

DROP = """(target, [bytes, type]) => {
    const dataTransfer = new DataTransfer();
    dataTransfer.items.add(new File([new Uint8Array(bytes)], "a", { type }));
    const options = { dataTransfer, bubbles: true, cancelable: true };
    const refused = target.dispatchEvent(new DragEvent("dragover", options));
    target.dispatchEvent(new DragEvent("drop", options));
    return !refused;
}"""


@override_settings(ROOT_URLCONF="chapisho.urls")
class ProfileTest(BrowserTestCase):
    def setUp(self):
        super().setUp()
        self.user = baker.make(User)
        site = Site.objects.create(name="Ada", slug="ada")
        baker.make(Membership, user=self.user, site=site, role="author")
        self.sign_in(self.user)

    def test_a_person_fills_in_the_profile(self):
        page = self.page
        page.goto(self.url("/sites/ada/posts/"))
        page.get_by_role("button", name="Account").click()
        page.get_by_role("link", name="Your profile").click()

        page.get_by_label("Name", exact=True).fill("Ada Lovelace")
        page.get_by_label("A sentence about you").fill("Writes about machines.")
        page.get_by_role("button", name="Save", exact=True).click()
        expect(page.get_by_text("Saved.")).to_be_visible()
        account = page.get_by_role("button", name="Account: Ada Lovelace")
        expect(account).to_contain_text("Ada Lovelace")

        links = page.get_by_role("region", name="Your links")
        for address in ("@ada@chaos.example", "github.com/ada"):
            links.get_by_text("New link").click()
            links.get_by_label("Address").fill(address)
            links.get_by_role("button", name="Add the link").click()
            expect(links.get_by_role("listitem").last).to_contain_text("ada")
        links.get_by_role("button", name="Move GitHub up").click()
        expect(links.get_by_role("listitem").first).to_contain_text("GitHub")
        links.get_by_role("button", name="Remove Mastodon").click()
        expect(links.get_by_role("listitem")).to_have_count(1)

    def test_a_photo_is_stored_at_once(self):
        page = self.page
        page.set_viewport_size({"width": 390, "height": 640})
        page.goto(self.url("/profile/"))
        section = page.get_by_role("region", name="Your photo")
        circle = section.locator("[data-circle]")
        photo = section.locator("img")
        expect(photo).to_have_count(0)
        expect(section).to_contain_text("drop an image on it")
        before = circle.bounding_box()
        page.get_by_label("Name", exact=True).fill("Ada")

        with page.expect_file_chooser() as chooser:
            circle.click()
        chooser.value.set_files(
            {"name": "a.jpg", "mimeType": "image/jpeg", "buffer": image_file((800, 600)).read()}
        )
        expect(photo).to_have_js_property("naturalWidth", 400)
        expect(page.locator("#account-button img")).to_have_count(1)
        self.assertEqual(circle.bounding_box(), before)
        # Nobody saved the name yet.
        expect(page.get_by_label("Name", exact=True)).to_have_value("Ada")
        first = photo.get_attribute("src") or ""

        # A refused file leaves the photo.
        section.locator("input[type=file]").set_input_files(
            {"name": "b.jpg", "mimeType": "image/jpeg", "buffer": image_file((90, 90)).read()}
        )
        expect(section).to_contain_text("The image needs at least 200 x 200 pixels.")
        expect(photo).to_have_attribute("src", first)
        self.assertEqual(page.evaluate("scrollY"), 0)
        self.assertEqual(page.url, self.url("/profile/"))

        # The keyboard reaches the field, which the circle stands for.
        section.get_by_role("button", name="Delete the photo").focus()
        page.keyboard.press("Shift+Tab")
        expect(section.get_by_label("Change the photo")).to_be_focused()
        expect(circle).to_have_css("outline-style", "solid")

        section.get_by_role("button", name="Delete the photo").click()
        expect(photo).to_have_count(0)
        self.assertEqual(circle.bounding_box(), before)
        expect(section.locator("input[type=file]")).to_be_focused()

    def test_a_dropped_photo(self):
        page = self.page
        page.goto(self.url("/profile/"))
        section = page.get_by_role("region", name="Your photo")
        image = [list(image_file((800, 600)).read()), "image/jpeg"]

        # Beside the circle, the browser would leave the page and open the file.
        self.assertTrue(page.get_by_role("heading", name="Your links").evaluate(DROP, image))
        page.wait_for_timeout(300)
        expect(section.locator("img")).to_have_count(0)

        self.assertTrue(section.locator("[data-circle]").evaluate(DROP, image))
        expect(section.locator("img")).to_have_js_property("naturalWidth", 400)

    def test_a_photo_on_its_way_blocks_another_one(self):
        page = self.page
        page.goto(self.url("/profile/"))
        held: list[Route] = []
        page.route("**/profile/photo/", held.append)
        section = page.get_by_role("region", name="Your photo")
        section.locator("input[type=file]").set_input_files(
            {"name": "a.jpg", "mimeType": "image/jpeg", "buffer": image_file((800, 600)).read()}
        )
        place = section.locator("[data-round-picture]")
        expect(place).to_have_attribute("aria-busy", "true")

        choices = []
        page.on("filechooser", choices.append)
        section.locator("[data-circle]").click()
        page.wait_for_timeout(300)
        self.assertEqual(choices, [])

        held[0].continue_()
        expect(section.locator("img")).to_have_js_property("naturalWidth", 400)
        with page.expect_file_chooser():
            section.locator("[data-circle]").click()

    def test_a_new_link_stays_while_others_move(self):
        for name in ("a", "b"):
            ProfileLink.objects.create(
                user=self.user, url=f"https://{name}.example", service="website"
            )
        page = self.page
        page.goto(self.url("/profile/"))
        links = page.get_by_role("region", name="Your links")
        links.get_by_text("New link").click()
        links.get_by_label("Address").fill("github.com/ada")

        links.get_by_role("button", name="Move b.example up").click()
        expect(links.get_by_role("listitem").first).to_contain_text("b.example")
        expect(links.get_by_label("Address")).to_have_value("github.com/ada")

    def test_a_photo_chosen_before_the_script_is_there(self):
        page = self.page
        held: list[Route] = []
        page.route("**/js/picture.mjs", held.append)
        page.goto(self.url("/profile/"), wait_until="commit")
        section = page.get_by_role("region", name="Your photo")
        page.get_by_label("Name", exact=True).fill("Ada")
        section.locator("input[type=file]").set_input_files(
            {"name": "a.jpg", "mimeType": "image/jpeg", "buffer": image_file((800, 600)).read()}
        )
        sent = []
        page.on("request", lambda request: sent.append(request.method))

        held[0].continue_()
        expect(section.locator("img")).to_have_js_property("naturalWidth", 400)
        # A plain form post would load the page anew, without the name.
        expect(page.get_by_label("Name", exact=True)).to_have_value("Ada")
        self.assertEqual(sent.count("POST"), 1)
