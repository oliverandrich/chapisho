# SPDX-License-Identifier: AGPL-3.0-or-later
"""From the settings of a site to the blog that its readers see, in Chromium."""

import json
import re
import shutil
from collections import Counter
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock
from urllib.parse import urlsplit
from zipfile import ZipFile

from django.conf import settings
from django.core import signing
from django.test import override_settings
from model_bakery import baker
from playwright.sync_api import FilePayload, FloatRect, Locator, expect
from playwright.sync_api import Page as BrowserPage

from chapisho import highlighting, theme
from chapisho.models import Domain, Image, Link, Membership, Page, Post, Site, Tag, User
from tests.entries import make_entry
from tests.browser import BrowserTestCase
from tests.test_diagrams import FLOW
from tests.test_media import showing
from tests.test_writing import written
from tests.utils import image_file, stored_image


# Of the text in an element to the background of another. The canvas turns any form of a color
# into numbers.
CONTRAST = """(place, ground) => {
    const canvas = document.createElement("canvas").getContext("2d");
    const luminance = (color) => {
        canvas.fillStyle = color;
        canvas.fillRect(0, 0, 1, 1);
        const [r, g, b] = [...canvas.getImageData(0, 0, 1, 1).data].map((value) =>
            value / 255 <= 0.04045
                ? value / 255 / 12.92
                : ((value / 255 + 0.055) / 1.055) ** 2.4,
        );
        return 0.2126 * r + 0.7152 * g + 0.0722 * b;
    };
    const text = luminance(getComputedStyle(place).color);
    const back = luminance(getComputedStyle(document.querySelector(ground)).backgroundColor);
    return (Math.max(text, back) + 0.05) / (Math.min(text, back) + 0.05);
}"""


@override_settings(ROOT_URLCONF="chapisho.urls")
class SiteLookTest(BrowserTestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        media = override_settings(MEDIA_ROOT=directory.name)
        media.enable()
        self.addCleanup(media.disable)

        super().setUp()
        self.site = Site.objects.create(name="Ada's Notes", slug="ada")
        Domain.objects.create(site=self.site, host="ada.localhost", is_primary=True)
        self.blog = f"http://ada.localhost:{urlsplit(self.live_server_url).port}"

    def test_the_header_leads_to_the_search_and_is_as_wide_as_the_footer(self):
        Link.objects.create(site=self.site, place="menu", title="About", url="/about/")
        page = self.page
        page.goto(f"{self.blog}/")
        places = "(node) => [node.getBoundingClientRect().left, node.getBoundingClientRect().right]"
        header, footer = page.locator("body > header"), page.locator("footer")
        left, right = header.evaluate(places)
        self.assertEqual((right - left, footer.evaluate(places)), (1020, [left, right]))

        search = header.get_by_role("link", name="Search")
        self.assertAlmostEqual(search.locator("svg").evaluate(places)[1], right, delta=1)

        # On a phone the menu has a line of its own.
        page.set_viewport_size({"width": 375, "height": 700})
        top = "(node) => node.getBoundingClientRect().top"
        menu = header.get_by_role("link", name="About")
        self.assertGreater(menu.evaluate(top), search.evaluate(top) + 20)
        self.assertAlmostEqual(
            search.locator("svg").evaluate(places)[1], header.evaluate(places)[1], delta=1
        )

        search.click()
        expect(page.get_by_role("searchbox")).to_be_visible()
        expect(search).to_have_attribute("aria-current", "page")

    def test_the_footer_has_the_social_links_in_its_middle(self):
        Link.objects.create(site=self.site, place="footer", title="Imprint", url="/imprint/")
        page = self.page
        page.goto(f"{self.blog}/")
        footer = page.locator("footer")
        feed = footer.get_by_role("link", name="Feed")

        def box(part: Locator) -> FloatRect:
            found = part.bounding_box()
            assert found is not None
            return found

        def right(of: FloatRect) -> float:
            return of["x"] + of["width"]

        # The links stay at the right without any social link.
        self.assertAlmostEqual(right(box(feed)), right(box(footer)), delta=1)

        address = "https://mastodon.example/@ada"
        Link.objects.create(site=self.site, place="social", service="mastodon", url=address)
        page.reload()
        whole, icon = box(footer), box(footer.locator("svg"))
        line = box(footer.get_by_text("© Ada's Notes"))
        middle = whole["x"] + whole["width"] / 2
        self.assertAlmostEqual(icon["x"] + icon["width"] / 2, middle, delta=1)
        self.assertAlmostEqual(line["x"], whole["x"], delta=1)
        self.assertAlmostEqual(right(box(feed)), right(whole), delta=1)
        heights = [each["y"] + each["height"] / 2 for each in (line, icon, box(feed))]
        self.assertLess(max(heights) - min(heights), 3)

        # One below the other on a phone.
        page.set_viewport_size({"width": 375, "height": 700})
        places = [box(footer.get_by_text("© Ada's Notes")), box(footer.locator("svg")), box(feed)]
        self.assertEqual([each["y"] for each in places], sorted({each["y"] for each in places}))
        self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), 375)

    def test_the_color_of_a_theme_with_a_preview(self):
        post = make_entry(Post, site=self.site, draft__title="Fog", draft__revision=1)
        post.draft.content = written("Text")
        post.draft.save()
        post.publish()
        admin = baker.make(User)
        baker.make(Membership, user=admin, site=self.site, role="admin")
        self.sign_in(admin)
        look = self.url("/studio/sites/ada/settings/look/")
        self.page.goto(look)
        form = self.page.locator("#theme-settings")
        color = form.get_by_label("Accent colour")
        link = form.get_by_role("link", name="Preview")
        before = link.get_attribute("href")

        color.fill("#ffff00")
        expect(link).not_to_have_attribute("href", before or "")
        with self.page.expect_popup() as opening:
            link.click()
        self.assert_readable(opening.value)
        opening.value.close()

        with self.settings(SECURE_CSP=settings.CONTENT_SECURITY_POLICY):
            self.page.goto(f"{self.blog}/")
            date = self.page.locator("main time")
            expect(date).to_have_css("color", "rgb(190, 24, 93)")
            self.page.goto(look)
            color.fill("#ffff00")
            form.get_by_role("button", name="Save the settings").click()
            expect(self.page.get_by_role("status")).to_have_text("Saved.")
            expect(color).to_have_value("#ffff00")
            self.page.goto(f"{self.blog}/")
            self.assert_readable(self.page)

        self.page.goto(look)
        form.get_by_role("button", name="Back to the defaults").click()
        expect(color).to_have_value("#be185d")
        expect(form.get_by_role("button", name="Back to the defaults")).to_have_count(0)

    def assert_readable(self, page: BrowserPage) -> None:
        """The date has the chosen yellow in a tone that fits the background."""

        # A new tab may still wait for its styles.
        page.wait_for_load_state()
        date = page.locator("main time")
        tones = set()
        for scheme in ("light", "dark"):
            page.emulate_media(color_scheme=scheme)
            self.assertGreater(date.evaluate(CONTRAST, "body"), 4.5, scheme)
            tones.add(date.evaluate("(place) => getComputedStyle(place).color"))
        self.assertEqual(len(tones), 2)
        self.assertNotIn("rgb(190, 24, 93)", tones)
        page.emulate_media(color_scheme="light")

    def test_a_theme_of_ones_own(self):
        self.enterContext(override_settings(THEMES_ROOT=Path(settings.MEDIA_ROOT) / "themes"))
        admin = baker.make(User)
        baker.make(Membership, user=admin, site=self.site, role="admin")
        self.sign_in(admin)
        look = self.url("/studio/sites/ada/settings/look/")
        self.page.goto(look)
        with self.page.expect_download() as download:
            self.page.get_by_role("link", name="Download Default").click()
        with ZipFile(download.value.path()) as archive:
            files = {name: archive.read(name) for name in archive.namelist()}

        def upload(**changes: str) -> None:
            """Uploads the files with new `changes`, at the end of the file with that name."""

            buffer = BytesIO()
            with ZipFile(buffer, "w") as archive:
                for name, data in files.items():
                    added = changes.get(name.rpartition("/")[2].partition(".")[0], "")
                    archive.writestr(name, data + added.encode())
            file = FilePayload(name="own.zip", mimeType="application/zip", buffer=buffer.getvalue())
            self.page.get_by_label("Upload a theme").set_input_files(file)

        status = self.page.get_by_role("status")
        upload(timeline="{% nonsense %}")
        expect(self.page.get_by_role("alert")).to_contain_text("templates/timeline.liquid, line")

        upload(timeline="<p id=mark>One</p>")
        expect(status).to_have_text("The theme is uploaded.")
        expect(self.page.get_by_role("alert")).to_have_count(0)
        self.page.get_by_role("button", name="Use Default").click()
        # Only a theme that is not in use has it. The blog must not open before the answer.
        expect(self.page.get_by_role("button", name="Delete Default")).to_have_count(0)
        with self.settings(SECURE_CSP=settings.CONTENT_SECURITY_POLICY):
            other = self.context.new_page()
            other.goto(f"{self.blog}/")
            expect(other.locator("#mark")).to_have_text("One")
            # The font of the theme comes from its new address.
            self.wait_until(
                "[...document.fonts].some((font) => font.status === 'loaded')", page=other
            )
            expect(other.locator("body")).to_have_css("font-family", re.compile("Mulish"))

            upload(timeline="<p id=mark>Two</p>")
            expect(status).to_have_text("A new version waits.")
            other.reload()
            expect(other.locator("#mark")).to_have_text("One")
            self.page.get_by_role("button", name="Take over").click()
            expect(status).to_have_text("The blog shows the new version.")
            other.reload()
            expect(other.locator("#mark")).to_have_text("Two")
            other.close()

        self.page.get_by_role("button", name="Use Default").click()
        self.page.get_by_role("button", name="Delete Default").click()
        self.page.get_by_role("button", name="Delete the theme").click()
        expect(self.page.get_by_role("link", name="Download Default")).to_have_count(1)

    def test_the_logo_of_a_theme(self):
        directory = self.enterContext(TemporaryDirectory())
        themes = Path(directory) / "themes"
        shutil.copytree(theme.THEMES, themes)
        declaration = themes / "default/theme.json"
        declared = json.loads(declaration.read_text())
        declared["settings"].append({"key": "logo", "type": "image"})
        declaration.write_text(json.dumps(declared))
        texts = themes / "default/locales/en.json"
        texts.write_text(json.dumps(json.loads(texts.read_text()) | {"setting_logo": "Logo"}))
        self.enterContext(mock.patch.object(theme, "THEMES", themes))
        admin = baker.make(User)
        baker.make(Membership, user=admin, site=self.site, role="admin")
        self.sign_in(admin)

        page = self.page
        page.goto(self.url("/studio/sites/ada/settings/look/"))
        color = page.get_by_label("Accent colour")
        color.fill("#0f766e")
        link = page.locator("#theme-preview a")
        expect(link).to_be_visible()
        before = link.get_attribute("href")

        logo = page.get_by_role("group", name="Logo")
        file: FilePayload = {
            "name": "logo.png",
            "mimeType": "image/png",
            "buffer": image_file((600, 100), "PNG").read(),
        }
        logo.locator("input[type=file]").set_input_files(file)
        expect(logo.locator("img")).to_have_js_property("naturalWidth", 600)
        # The color that nobody saved stays, and the new link holds both.
        expect(color).to_have_value("#0f766e")
        expect(link).not_to_have_attribute("href", before or "")
        path = str(link.get_attribute("href")).rstrip("/").rpartition("/")[2]
        values = signing.loads(path, salt="chapisho.preview.theme.version")[3]
        self.assertEqual(values, {"accent": "#0f766e", "logo": Image.objects.get().pk})

        logo.get_by_role("button", name="Remove Logo").click()
        expect(logo.locator("img")).to_have_count(0)
        expect(logo.get_by_text("Upload an image")).to_be_visible()

    def test_an_admin_arranges_the_blog(self):
        about = make_entry(
            Page, site=self.site, draft__title="About me", slug="about", draft__revision=1
        )
        about.draft.content = written("Hello")
        about.draft.save()
        about.publish()
        admin = baker.make(User)
        baker.make(Membership, user=admin, site=self.site, role="admin")
        self.sign_in(admin)

        page = self.page
        page.goto(self.url("/studio/sites/ada/settings/"))
        page.get_by_label("Description").click()
        page.keyboard.type("Coffee, cats and code.")
        page.get_by_role("button", name="Save changes").click()
        expect(page.get_by_role("status")).to_have_text("Saved.")

        # The text that nobody saved yet stays.
        page.get_by_label("Name", exact=True).fill("Unsaved")
        photo: FilePayload = {
            "name": "me.jpg",
            "mimeType": "image/jpeg",
            "buffer": image_file((600, 400)).read(),
        }
        icon = page.get_by_role("region", name="Icon of the blog")
        icon.locator("input[type=file]").set_input_files(photo)
        expect(page.get_by_role("button", name="Remove the icon")).to_be_visible()
        expect(icon.locator("[data-picture] img")).to_have_js_property("naturalWidth", 192)
        expect(icon.locator("[data-tab] img")).to_have_js_property("naturalWidth", 64)
        expect(page.locator("#site-switcher img")).to_have_js_property("naturalWidth", 64)
        expect(page.get_by_label("Name", exact=True)).to_have_value("Unsaved")

        page.get_by_role("link", name="Design").click()
        page.get_by_role("link", name="Menus").click()
        social = page.get_by_role("region", name="Social media")
        social.get_by_text("New link").click()
        social.get_by_label("Address").fill("@ada@chaos.example")
        social.get_by_role("button", name="Add the link").click()
        expect(social.get_by_role("listitem")).to_contain_text("https://chaos.example/@ada")

        menu = page.get_by_role("region", name="Main menu")
        menu.get_by_text("New link").click()
        menu.get_by_label("Page").select_option("About me")
        menu.get_by_role("button", name="Add the link").click()
        expect(menu.get_by_role("listitem")).to_have_count(1)

        # The refused link stays in the form, which stays open.
        menu.get_by_text("New link").click()
        menu.get_by_label("Address").fill("code.example")
        menu.get_by_role("button", name="Add the link").click()
        expect(menu).to_contain_text("This field is required.")
        menu.get_by_label("Text").fill("Code")
        menu.get_by_role("button", name="Add the link").click()
        menu.get_by_role("button", name="Move Code up").click()
        expect(menu.get_by_role("listitem").first).to_contain_text("https://code.example")

        page.goto(f"{self.blog}/")
        expect(page.get_by_text("Coffee, cats and code.")).to_be_visible()
        expect(page.get_by_role("navigation", name="Menu").get_by_role("link")).to_have_text(
            ["Code", "About me"]
        )
        profile = page.get_by_role("navigation", name="Social media").get_by_role("link")
        expect(profile).to_have_accessible_name("Mastodon")
        self.assertGreaterEqual((profile.bounding_box() or {"width": 0})["width"], 40)

        # The photo is wider than high, and the circle cuts its sides off.
        picture = page.locator("main img")
        self.assertTrue(picture.evaluate("(img) => img.decode().then(() => img.complete)"))
        self.assertEqual(picture.evaluate("(img) => [img.width, img.height]"), [72, 72])

        page.get_by_role("link", name="About me").click()
        expect(page.get_by_role("heading", name="About me")).to_be_visible()

    def test_an_admin_previews_and_chooses_a_theme(self):
        image = Image.objects.create(site=self.site, file="images/x.jpg", width=1600, height=900)
        photo = {"type": "image", "image": image.pk, "size": "full"}
        post = make_entry(Post, site=self.site, draft__title="A day " + "x" * 80, slug="day")
        post.draft.content = showing(
            photo, {"type": "gallery", "images": [{"image": image.pk}] * 3}
        )
        post.draft.save()
        post.publish()
        admin = baker.make(User)
        baker.make(Membership, user=admin, site=self.site, role="admin")
        self.sign_in(admin)

        page = self.page
        page.goto(self.url("/studio/sites/ada/settings/look/"))
        themes = page.get_by_role("region", name="Theme")
        with page.expect_popup() as popup:
            themes.get_by_role("link", name="Preview of Plain").click()
        preview = popup.value
        expect(preview.get_by_text("Preview of the theme.")).to_be_visible()
        expect(preview.locator("body")).to_have_css("font-family", "Georgia, serif")
        preview.close()

        page.goto(f"{self.blog}/")
        expect(page.locator("body")).to_have_css("font-family", "Mulish, system-ui, sans-serif")

        page.goto(self.url("/studio/sites/ada/settings/look/"))
        themes.get_by_role("button", name="Use Plain").click()
        expect(themes.get_by_role("listitem").filter(has_text="Plain")).to_contain_text("In use")

        page.set_viewport_size({"width": 390, "height": 800})
        for path in ("/", f"/{post.address}/", "/archive/", "/nothing/"):
            with self.subTest(path=path):
                page.goto(f"{self.blog}{path}")
                expect(page.locator("body")).to_have_css("font-family", "Georgia, serif")
                found = page.evaluate("document.documentElement.scrollWidth")
                self.assertLessEqual(found, 390)

    def test_each_title_in_the_archive_takes_one_line(self):
        for kind in ("article", "link", "photo", "note"):
            title = "" if kind == "note" else "A very long title " * 12
            make_entry(
                Post,
                site=self.site,
                kind=kind,
                draft__title=title,
                draft__content=written("Sand " * 60),
            ).publish()

        self.page.set_viewport_size({"width": 700, "height": 800})
        self.page.goto(f"{self.blog}/archive/")
        titles = self.page.locator("main li a > span")
        expect(titles).to_have_count(4)
        for title in titles.all():
            expect(title).to_have_css("-webkit-line-clamp", "1")
            height = title.evaluate("e => e.offsetHeight")
            line = title.evaluate("e => parseFloat(getComputedStyle(e).lineHeight)")
            self.assertAlmostEqual(height, line, delta=1)

    def test_an_editor_changes_a_tag(self):
        post = make_entry(
            Post, site=self.site, draft__title="Beach", draft__content=written("Sand")
        )
        post.publish()
        post.set_tags(["Sea", "Sun"])
        editor = baker.make(User)
        baker.make(Membership, user=editor, site=self.site, role="editor")
        self.sign_in(editor)

        page = self.page
        page.goto(self.url("/studio/sites/ada/tags/"))
        # The whole row leads to the tag, like the row of a post.
        page.get_by_text("1 post", exact=True).first.click(force=True)
        name = page.get_by_role("textbox", name="Name")
        name.fill("Sun")
        page.get_by_role("textbox", name="Description").fill("Waves and wind")
        page.get_by_role("button", name="Save").click()
        expect(page.get_by_text("Another tag has this name.")).to_be_visible()
        name.fill("Ocean")
        page.get_by_role("button", name="Save").click()
        expect(page.get_by_text("Saved.", exact=True)).to_be_visible()
        expect(page).to_have_url(self.url("/studio/sites/ada/tags/"))
        expect(page.get_by_text("Waves and wind")).to_be_visible()

        # The reader follows the tag from the post, and the archive leads back.
        page.goto(f"{self.blog}/{post.address}/")
        page.get_by_role("link", name="Ocean").click()
        page.wait_for_url(f"{self.blog}/tag/sea/")
        expect(page.get_by_role("heading", name="Ocean")).to_be_visible()
        expect(page.get_by_text("Waves and wind")).to_be_visible()
        page.get_by_role("link", name="Ada's Notes").click()
        page.get_by_role("link", name="Archive").click()
        page.get_by_role("link", name="Beach").click()
        page.wait_for_url(f"{self.blog}/{post.address}/")

    def test_an_editor_deletes_the_tags_without_posts(self):
        post = make_entry(Post, site=self.site, draft__title="Beach")
        post.set_tags(["Sea", "Sun", "Tea"])
        post.set_tags(["Sun"])
        editor = baker.make(User)
        baker.make(Membership, user=editor, site=self.site, role="editor")
        self.sign_in(editor)

        page = self.page
        page.goto(self.url("/studio/sites/ada/tags/"))
        page.get_by_role("combobox", name="Use").select_option("Without posts")
        expect(page.locator("#hits")).to_have_text("2 results")
        page.get_by_role("checkbox", name="Select Sea").check()
        page.get_by_role("button", name="Select all").click()
        bar = page.get_by_role("form", name="Selection")
        bar.get_by_role("button", name="Delete", exact=True).click()
        bar.get_by_role("button", name="Delete for good (2)").click()
        expect(page.get_by_text("2 tags are deleted.")).to_be_visible()
        expect(page).to_have_url(self.url("/studio/sites/ada/tags/?use=unused"))
        self.assertEqual([tag.name for tag in Tag.objects.all()], ["Sun"])

        # One tag goes through the button in its row.
        page.get_by_role("link", name="Reset the filters").click()
        page.get_by_role("button", name="Delete Sun").click()
        page.get_by_role("button", name="Delete for good", exact=True).click()
        expect(page.get_by_text("1 tag is deleted.")).to_be_visible()
        self.assertFalse(Tag.objects.exists())

    def test_highlighted_text_is_readable_in_both_schemes(self):
        # Bits of Lexical's text format: bold, code and highlight.
        texts = [{"type": "text", "text": "x", "format": bits} for bits in (128, 128 | 1, 128 | 16)]
        post = make_entry(Post, site=self.site, draft__title="Marked")
        post.draft.content = showing({"type": "paragraph", "children": texts})
        post.draft.save()
        post.publish()

        for scheme in ("light", "dark"):
            self.page.emulate_media(color_scheme=scheme)
            self.page.goto(f"{self.blog}/{post.address}/")
            found = self.page.locator("mark *").evaluate_all("""(nodes) => nodes.map((node) => {
                const style = getComputedStyle(node), mark = getComputedStyle(node.closest("mark"));
                return [style.color === mark.color, style.backgroundColor];
            })""")
            with self.subTest(scheme=scheme):
                self.assertEqual(found, [[True, "rgba(0, 0, 0, 0)"]] * 2)

    def test_the_colors_are_readable(self):
        post = make_entry(Post, site=self.site, draft__title="Code", slug="code")
        code = {"type": "code", "language": "python", "children": [{"type": "text", "text": "a"}]}
        post.draft.content = showing(code)
        post.draft.save()
        post.publish()
        self.page.goto(f"{self.blog}/{post.address}/")
        self.page.locator("pre code").evaluate(
            """(code, kinds) => {
                for (const kind of kinds) {
                    const part = document.createElement("span");
                    part.className = `code-${kind}`;
                    part.textContent = kind;
                    code.append(part);
                }
            }""",
            sorted(highlighting.KINDS),
        )
        for scheme in ("light", "dark"):
            self.page.emulate_media(color_scheme=scheme)
            for kind in highlighting.KINDS:
                with self.subTest(scheme=scheme, kind=kind):
                    part = self.page.locator(f".code-{kind}")
                    self.assertGreaterEqual(part.evaluate(CONTRAST, "pre"), 4.5)
            footer = self.page.locator("footer")
            self.assertGreaterEqual(footer.evaluate(CONTRAST, "body"), 4.5)

    def test_wide_code_is_wider_than_the_text_and_fits_on_a_phone(self):
        code = {"type": "code", "children": [{"type": "text", "text": "x" * 300, "format": 0}]}
        post = make_entry(Post, site=self.site, draft__title="Code")
        post.draft.content = showing(code, code | {"$": {"size": "wide"}})
        post.draft.save()
        post.publish()

        for width, gain in ((1280, 300), (390, 0)):
            with self.subTest(width=width):
                self.page.set_viewport_size({"width": width, "height": 800})
                self.page.goto(f"{self.blog}/{post.address}/")
                normal, wide = (
                    self.page.locator("pre").nth(number).evaluate("(node) => node.offsetWidth")
                    for number in (0, 1)
                )
                self.assertEqual(wide - normal, gain)
                found = self.page.evaluate("document.documentElement.scrollWidth")
                self.assertLessEqual(found, width)

    def test_a_diagram_has_the_colors_and_the_font_of_the_theme(self):
        gantt = "gantt\n title Plan\n section A\n One :2026-01-01, 90d\n Two :90d"
        blocks = [
            {"type": "diagram", "code": code, "size": size}
            for code, size in ((FLOW, "regular"), (gantt, "wide"), (FLOW, "full"))
        ]
        post = make_entry(
            Post, site=self.site, draft__title="Drawn", draft__content=showing(*blocks)
        )
        post.publish()
        self.page.add_init_script(
            "window.refused = [];"
            "addEventListener('securitypolicyviolation', (event) =>"
            " refused.push(event.violatedDirective));"
        )

        fonts = {"default": "Mulish, system-ui, sans-serif", "plain": "Georgia, serif"}
        for name, font in fonts.items():
            Site.objects.filter(pk=self.site.pk).update(theme=name)
            shown = {}
            for scheme, width in (("light", 390), ("dark", 1280)):
                with self.subTest(theme=name, scheme=scheme):
                    self.page.set_viewport_size({"width": width, "height": 800})
                    self.page.emulate_media(color_scheme=scheme)
                    self.page.goto(f"{self.blog}/{post.address}/")
                    drawing = self.page.locator(".diagram > svg").first
                    expect(drawing).to_have_css("font-family", font)
                    self.assertEqual(self.page.evaluate("refused"), [])
                    found = self.page.evaluate("document.documentElement.scrollWidth")
                    self.assertLessEqual(found, width)

                    label, box = drawing.locator("text").last, drawing.locator("rect").last
                    shown[scheme] = [
                        each.evaluate("(node) => getComputedStyle(node).fill")
                        for each in (label, box)
                    ]
                    self.assertNotEqual(*shown[scheme])
            # Both follow the scheme.
            for light, dark in zip(shown["light"], shown["dark"], strict=True):
                self.assertNotEqual(light, dark)

    def test_the_theme_fits_every_screen_and_scheme(self):
        image = Image.objects.create(site=self.site, file="images/x.jpg", width=1600, height=900)
        gallery = {"type": "gallery", "images": [{"image": image.pk}] * 3}
        wide = {"type": "image", "image": image.pk, "size": "wide"}
        post = make_entry(Post, site=self.site, draft__title="A day " + "x" * 80, slug="day")
        post.draft.content = showing(wide, gallery)
        post.draft.save()
        post.publish()
        post.set_tags(["T" * 60, "Sea"])
        paths = ("/", f"/{post.address}/", "/archive/", f"/tag/{'t' * 60}/", "/nothing/")

        page = self.page
        for width, scheme, background in (
            (390, "light", re.compile(r"^rgb\(255, 255, 255\)$")),
            (1200, "dark", re.compile(r"^oklch\(0\.21 ")),
        ):
            page.set_viewport_size({"width": width, "height": 800})
            page.emulate_media(color_scheme=scheme)
            for path in paths:
                with self.subTest(width=width, path=path):
                    page.goto(f"{self.blog}{path}")
                    expect(page.locator("body")).to_have_css("background-color", background)
                    found = page.evaluate("document.documentElement.scrollWidth")
                    self.assertLessEqual(found, width)

        # A wide image and a gallery leave the column of the text, and three photos share a row.
        page.goto(f"{self.blog}/{post.address}/")
        widths = "(nodes) => nodes.map((node) => Math.round(node.getBoundingClientRect().width))"
        self.assertEqual(page.locator("h1, figure").evaluate_all(widths), [720, 1020, 1020])
        tops = "(nodes) => new Set(nodes.map((node) => node.getBoundingClientRect().top)).size"
        self.assertEqual(page.locator(".gallery img").evaluate_all(tops), 1)

    def test_a_gallery_shows_squares_and_leaves_no_image_alone(self):
        admin = baker.make(User)
        baker.make(Membership, user=admin, site=self.site, role="admin")
        sizes = ((800, 400), (300, 900), (500, 500))
        shown = [
            stored_image(self.site, admin, image_file(size, red=number * 40)).pk
            for number, size in enumerate(sizes)
        ]
        places = """(nodes) => nodes.map((node) => {
            const { top, width, height } = node.getBoundingClientRect();
            return [Math.round(top), Math.round(width), Math.round(height)];
        })"""
        # How many images stand in each row.
        cases = {
            2: ([2], [2]),
            3: ([3], [3]),
            4: ([4], [2, 2]),
            5: ([3, 2], [3, 2]),
            7: ([4, 3], [3, 3, 1]),
        }
        for number, expected in cases.items():
            items = [{"image": shown[place % 3]} for place in range(number)]
            post = make_entry(Post, site=self.site, kind="photo")
            post.draft.content = showing({"type": "gallery", "images": items})
            post.draft.save()
            post.publish()
            for width, rows in zip((1200, 390), expected, strict=True):
                with self.subTest(images=number, width=width):
                    self.page.set_viewport_size({"width": width, "height": 800})
                    self.page.goto(f"{self.blog}/{post.address}/")
                    found = self.page.locator(".gallery img").evaluate_all(places)
                    self.assertEqual(list(Counter(top for top, *_ in found).values()), rows)
                    for _top, wide, high in found:
                        self.assertAlmostEqual(wide, high, delta=1)

    def test_the_preview_follows_the_choices(self):
        admin = baker.make(User)
        baker.make(Membership, user=admin, site=self.site, role="admin")
        self.sign_in(admin)

        page = self.page
        page.goto(self.url("/studio/sites/ada/settings/preview-images/"))
        section = page.get_by_role("main")
        example = section.get_by_role("img", name="Example of a preview image")
        expect(example).to_have_js_property("naturalWidth", 1200)
        lines = example.get_attribute("src") or ""

        section.get_by_text("Shapes", exact=True).click()
        expect(example).not_to_have_attribute("src", lines)
        shapes = example.get_attribute("src") or ""
        section.get_by_role("radio", name="Teal").check()
        expect(example).not_to_have_attribute("src", shapes)

        expect(section.get_by_label("Image", exact=True)).to_be_hidden()
        section.get_by_text("Your own image", exact=True).click()
        expect(section.get_by_text("Click here or drop an image.")).to_be_visible()
        background: FilePayload = {
            "name": "sea.jpg",
            "mimeType": "image/jpeg",
            "buffer": image_file((1300, 700)).read(),
        }
        section.get_by_label("Image", exact=True).set_input_files(background)
        expect(example).to_have_js_property("naturalWidth", 1200)

        section.get_by_role("button", name="Save the preview images").click()
        expect(page.get_by_role("status")).to_have_text("Saved.")
        self.site.refresh_from_db()
        self.assertEqual((self.site.card_style, self.site.card_palette), ("background", "teal"))
        self.assertIsNotNone(self.site.card_background)

    def test_the_preview_takes_a_dropped_image(self):
        path = Path(self.enterContext(TemporaryDirectory())) / "sea.jpg"
        path.write_bytes(image_file((1300, 700)).read())
        admin = baker.make(User)
        baker.make(Membership, user=admin, site=self.site, role="admin")
        self.sign_in(admin)

        page = self.page
        address = self.url("/studio/sites/ada/settings/preview-images/")
        page.goto(address)
        area = page.locator("[data-drop-area]")
        example = area.get_by_role("img", name="Example of a preview image")
        expect(example).to_have_js_property("naturalWidth", 1200)
        before = area.bounding_box()
        lines = example.get_attribute("src") or ""

        # A pattern takes no image, and the browser must not open the file.
        self.drag(area, path, "dragEnter", "dragOver", "drop")
        page.wait_for_timeout(300)
        self.assertEqual(page.url, address)
        expect(example).to_have_attribute("src", lines)

        page.get_by_text("Your own image", exact=True).click()
        expect(area).to_contain_text("Click here or drop an image.")
        self.drag(area, path, "dragEnter", "dragOver")
        expect(area).to_have_css("outline-style", "dashed")
        self.drag(area, path, "drop")
        expect(example).to_have_js_property("naturalWidth", 1200)
        expect(area).to_have_css("outline-style", "none")
        self.assertEqual(area.bounding_box(), before)

        with page.expect_file_chooser():
            area.click()

        page.get_by_role("button", name="Save the preview images").click()
        expect(page.get_by_role("status")).to_have_text("Saved.")
        self.site.refresh_from_db()
        self.assertIsNotNone(self.site.card_background)

    def test_a_photo_from_the_account_reaches_a_shared_link(self):
        self.site.card_photo = True
        self.site.save()
        author = baker.make(User)
        baker.make(Membership, user=author, site=self.site, role="author")
        post = make_entry(
            Post, site=self.site, draft__title="Fog", author=author, draft__content=written("Hello")
        )
        post.publish()
        self.sign_in(author)

        page = self.page
        link = page.locator('meta[property="og:image"]')
        page.goto(f"{self.blog}/{post.address}/")
        before = link.get_attribute("content") or ""

        page.goto(self.url("/studio/sites/ada/"))
        page.get_by_role("button", name="Account").click()
        page.get_by_role("link", name="Your profile").click()
        photo: FilePayload = {
            "name": "me.jpg",
            "mimeType": "image/jpeg",
            "buffer": image_file((600, 400)).read(),
        }
        page.locator("input[type=file]").set_input_files(photo)
        expect(page.locator("#photo img")).to_have_js_property("naturalWidth", 400)

        page.goto(f"{self.blog}/{post.address}/")
        expect(link).not_to_have_attribute("content", before)

        page.goto(self.url("/studio/profile/"))
        page.get_by_role("button", name="Delete the photo").click()
        expect(page.locator("#photo img")).to_have_count(0)
        page.goto(f"{self.blog}/{post.address}/")
        expect(link).to_have_attribute("content", before)

    def test_a_profile_reaches_the_blog(self):
        author = baker.make(User)
        baker.make(Membership, user=author, site=self.site, role="admin")
        post = make_entry(
            Post, site=self.site, draft__title="Fog", author=author, draft__content=written("Hello")
        )
        post.publish()
        self.sign_in(author)

        page = self.page
        page.goto(self.url("/studio/profile/"))
        page.get_by_label("Name", exact=True).fill("Ada Lovelace")
        page.get_by_role("button", name="Save", exact=True).click()
        expect(page.get_by_text("Saved.")).to_be_visible()
        links = page.get_by_role("region", name="Your links")
        links.get_by_text("New link").click()
        links.get_by_label("Address").fill("@ada.example")
        links.get_by_role("button", name="Add the link").click()
        expect(links.get_by_role("listitem")).to_contain_text("Bluesky")

        box = page.get_by_role("complementary", name="Author")
        page.goto(f"{self.blog}/{post.address}/")
        expect(box).to_have_count(0)

        page.goto(self.url("/studio/sites/ada/settings/look/"))
        section = page.get_by_role("region", name="Authors")
        section.get_by_role("checkbox").check()
        expect(page.get_by_text("Saved.")).to_be_visible()

        page.goto(f"{self.blog}/{post.address}/")
        expect(box).to_contain_text("Ada Lovelace")
        expect(box.get_by_role("link", name="Bluesky")).to_have_attribute(
            "href", "https://bsky.app/profile/ada.example"
        )
