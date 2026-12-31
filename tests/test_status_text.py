# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a post looks like on Mastodon, for each kind."""

from typing import Any

from chapisho.models import Post
from chapisho.status_text import compose, cut, hashtag, weight
from tests.entries import make_entry
from tests.test_writing import WritingCase

URL = "https://ada.example/fog-abcd/"
PAGE = "https://other.example/a-page/"
STATUS = "https://social.example/@eve/123"


def text(words: str, **more: Any) -> dict:
    return {"type": "text", "text": words} | more


def block(kind: str, *children: dict, **more: Any) -> dict:
    return {"type": kind, "children": list(children)} | more


def paragraph(words: str) -> dict:
    return block("paragraph", text(words))


def state(*blocks: dict) -> dict:
    return {"root": {"type": "root", "children": list(blocks)}}


class ComposeCase(WritingCase):
    def compose(self, *blocks: dict, tags: tuple[str, ...] = (), own: str = "", **fields: Any):
        post = make_entry(Post, site=self.site, draft__content=state(*blocks), **fields)
        return compose(post, url=URL, tags=tags, own=own, is_public=False)


class KindTest(ComposeCase):
    def test_an_article(self):
        found = self.compose(
            paragraph("It was grey. The sea was gone."),
            draft__title="Fog",
            tags=("Street Photography",),
        )
        expected = f"Fog\n\nIt was grey. The sea was gone.\n\n{URL}\n\n#StreetPhotography"
        self.assertEqual(found.text, expected)

        found = self.compose(
            paragraph("It was grey."), draft__title="Fog", draft__excerpt="About the sea"
        )
        self.assertEqual(found.text, f"Fog\n\nAbout the sea\n\n{URL}")

    def test_a_long_article_fits(self):
        found = self.compose(
            paragraph("One sentence. " * 60), draft__title="T" * 250, tags=("a",) * 3
        )
        self.assertLessEqual(weight(found.text), 500)
        self.assertIn(URL, found.text)

    def test_a_short_note_stands_alone(self):
        found = self.compose(paragraph("One"), paragraph("Two"), kind="note", tags=("sea",))
        self.assertEqual(found.text, "One\n\nTwo\n\n#sea")

    def test_a_long_note_is_cut_and_leads_to_the_blog(self):
        found = self.compose(paragraph("A sentence of mine. " * 40), kind="note")
        self.assertTrue(found.text.endswith(f"of mine.\n\n{URL}"), found.text)
        self.assertLessEqual(weight(found.text), 500)

    def test_a_long_note_about_another_page_leads_to_both(self):
        found = self.compose(paragraph("A sentence. " * 60), kind="note", reference=PAGE)
        self.assertTrue(found.text.endswith(f"\n\n{PAGE}\n{URL}"), found.text)

    def test_a_note_with_more_than_words_leads_to_the_blog(self):
        code = {"type": "html", "html": "<p>Mine</p>"}
        found = self.compose(paragraph("One"), code, kind="note")
        self.assertIn(URL, found.text)

    def test_links_and_lists_in_a_note(self):
        link = block("link", text("a page"), url=PAGE)
        shown = block("link", text("other.example/a-page/"), url=PAGE)
        listing = block("list", block("listitem", text("Tea")), listType="bullet", tag="ul")
        found = self.compose(
            block("paragraph", text("See "), link), block("paragraph", shown), listing, kind="note"
        )
        self.assertEqual(found.text, f"See a page ({PAGE})\n\n{PAGE}\n\n• Tea")

    def test_code_keeps_its_lines_and_leads_to_the_blog(self):
        code = block("code", text("if a:"), {"type": "linebreak"}, text("b()"))
        found = self.compose(paragraph("One"), code, kind="note")
        self.assertEqual(found.text, f"One\n\nif a:\nb()\n\n{URL}")

    def test_a_quote_names_its_source(self):
        quote = block("quote-container", paragraph("Wise."), block("quote-source", text("Eve")))
        found = self.compose(quote, paragraph("Yes"), kind="note")
        self.assertEqual(found.text, "Wise.\n\n\u2014 Eve\n\nYes")

    def test_photos_bring_their_images(self):
        images = [{"type": "image", "image": number} for number in range(1, 7)]
        found = self.compose(paragraph("At sea"), *images, kind="photo")
        self.assertEqual(found.images, [1, 2, 3, 4])
        self.assertEqual(found.text, f"At sea\n\n{URL}")

        note = self.compose(paragraph("At sea"), *images[:2], kind="note")
        self.assertEqual((note.images, note.text), ([1, 2], "At sea"))
        self.assertIn(URL, self.compose(paragraph("At sea"), *images, kind="note").text)
        # An article shows the card of its page.
        self.assertEqual(self.compose(*images, kind="article").images, [])

    def test_a_link_leads_to_the_other_page(self):
        fields: Any = {"kind": "link", "draft__title": "A page", "reference": PAGE}
        found = self.compose(paragraph("Worth it."), **fields)
        self.assertEqual(found.text, f"Worth it.\n\n{PAGE}")
        self.assertEqual(self.compose(**fields).text, f"A page\n\n{PAGE}")

    def test_a_link_with_more_on_the_blog_leads_there_too(self):
        fields: Any = {"kind": "link", "draft__title": "A page", "reference": PAGE}
        both = f"\n\n{PAGE}\n{URL}"
        found = self.compose(paragraph("Worth it. " * 60), **fields)
        self.assertTrue(found.text.endswith(f"Worth it.{both}"), found.text)
        self.assertLessEqual(weight(found.text), 500)
        # The status of a link shows no images, so that the card of the other page appears.
        for more in ({"type": "image", "image": 1}, block("code", text("a = 1"))):
            with self.subTest(more["type"]):
                found = self.compose(paragraph("Worth it."), more, **fields)
                self.assertTrue(found.text.endswith(both), found.text)
                self.assertEqual(found.images, [])
        found = self.compose(paragraph("Worth it."), own="Look", **fields)
        self.assertEqual(found.text, f"Look{both}")

    def test_an_answer(self):
        fields: Any = {"kind": "note", "reference_kind": "reply"}
        found = self.compose(paragraph("Yes"), reference=STATUS, **fields)
        self.assertEqual(found.answers, STATUS)
        self.assertEqual(found.text, "@eve@social.example Yes")

        # The page of another site is no status.
        found = self.compose(paragraph("Yes"), reference=PAGE, **fields)
        self.assertEqual((found.answers, found.text), ("", f"Yes\n\n{PAGE}"))
        found = self.compose(
            paragraph("Good"), reference=STATUS, kind="note", reference_kind="like"
        )
        self.assertEqual((found.answers, found.text), ("", f"Good\n\n{STATUS}"))

    def test_a_text_of_ones_own(self):
        found = self.compose(
            paragraph("One"), draft__title="Fog", own="  Read this\n\n#now ", tags=("a",)
        )
        self.assertEqual(found.text, f"Read this\n\n#now\n\n{URL}")
        found = self.compose(paragraph("One"), draft__title="Fog", own=f"Read {URL} now")
        self.assertEqual(found.text, f"Read {URL} now")

    def test_the_automatic_text_calls_nobody(self):
        found = self.compose(
            paragraph("Use @media or ask @bob@social.example, a@b.example"), kind="note"
        )
        self.assertNotIn("@media", found.text)
        self.assertIn("@\u2060media", found.text)
        self.assertIn("@bob@social.example", found.text)
        self.assertIn("a@b.example", found.text)
        self.assertIn("@media", self.compose(kind="note", own="@media").text)


class PartsTest(WritingCase):
    def test_hashtags(self):
        for name, expected in (
            ("Street Photography", "#StreetPhotography"),
            ("python", "#python"),
            ("C++", "#C"),
            ("e-mail", "#EMail"),
            ("Büro", "#Büro"),
            # Mastodon knows no tag of digits alone.
            ("2026", ""),
            ("++", ""),
        ):
            with self.subTest(name):
                self.assertEqual(hashtag(name), expected)

    def test_an_address_counts_the_same_whatever_its_length(self):
        self.assertEqual(weight("https://a.example/" + "x" * 300), 23)
        self.assertEqual(weight("a https://a.io b"), 27)

    def test_a_text_is_cut_where_it_makes_sense(self):
        self.assertEqual(cut("One. Two.", 20), "One. Two.")
        self.assertEqual(cut("One two. Three four", 14), "One two.")
        self.assertEqual(cut("One. Two three four five", 18), "One. Two three…")
        self.assertEqual(cut("x" * 50, 10), "x" * 9 + "…")
        self.assertEqual(cut("One two", 0), "")
        # Short addresses count more than their letters.
        many = " ".join(["http://a.io"] * 20)
        self.assertLessEqual(weight(cut(many, 100)), 100)
