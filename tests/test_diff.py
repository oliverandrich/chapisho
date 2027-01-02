# SPDX-License-Identifier: AGPL-3.0-or-later
"""The differences between two states of an entry."""

from unittest import mock

from django.test import SimpleTestCase
from django.utils.safestring import mark_safe

from tests.entries import update_draft
from chapisho import content
from chapisho.comparison import compare, read_state, sections
from chapisho.content import RenderedBlock
from chapisho.diff import Part, compare_blocks, mark_words
from chapisho.models import Tag
from chapisho.versions import present_state, versions
from tests.test_history import HistoryCase
from tests.test_media import showing, single
from tests.test_writing import Role, written
from tests.utils import image_file, stored_image


def block(html: str, *, is_text: bool = True, key: str = "") -> RenderedBlock:
    return RenderedBlock(mark_safe(html), is_text, key or html, lacks_image=False)


def texts(*lines: str) -> list[RenderedBlock]:
    return [block(f"<p>{line}</p>") for line in lines]


class WordsTest(SimpleTestCase):
    def check(self, old: str, new: str, expected: str):
        self.assertEqual(mark_words(mark_safe(old), mark_safe(new)), expected)

    def test_words_that_changed(self):
        self.check(
            "<p>The red boat sails.</p>",
            "<p>The blue boat sails.</p>",
            "<p>The <del>red</del> <ins>blue</ins> boat sails.</p>",
        )
        self.check("<p>One two</p>", "<p>One two three</p>", "<p>One two <ins>three</ins></p>")
        self.check("<p>One two three</p>", "<p>One three</p>", "<p>One <del>two</del> three</p>")

    def test_neighbours_share_a_mark(self):
        self.check(
            "<p>One of them stays</p>",
            "<p>Two or more of them stays</p>",
            "<p><del>One</del> <ins>Two or more</ins> of them stays</p>",
        )

    def test_a_mark_ends_where_an_element_does(self):
        self.check(
            "<p>One two</p>",
            '<p>One <a href="https://x.example/">new link</a> here two</p>',
            '<p>One <a href="https://x.example/"><ins>new link</ins></a> <ins>here</ins> two</p>',
        )

    def test_the_cells_of_a_table(self):
        self.check(
            "<table><tr><td>a</td><td>b c</td></tr></table>",
            "<table><tr><td>a</td><td>b d</td></tr><tr><td>e</td></tr></table>",
            "<table><tr><td>a</td><td>b <del>c</del> <ins>d</ins></td></tr>"
            "<tr><td><ins>e</ins></td></tr></table>",
        )

    def test_characters_with_a_meaning_in_html_stay_whole(self):
        self.check(
            "<p>a &lt;b&gt; &amp; c</p>",
            "<p>a &lt;b&gt; &amp; d</p>",
            "<p>a &lt;b&gt; &amp; <del>c</del> <ins>d</ins></p>",
        )

    def test_words_of_a_removed_line_stand_apart(self):
        self.check(
            "<ul><li>One</li><li>Two</li></ul>",
            "<ul><li>One</li></ul>",
            "<ul><li>One<br><del>Two</del></li></ul>",
        )

    def test_removed_words_stay_in_their_line(self):
        self.check(
            "<ul><li>One</li><li>Two three</li></ul>",
            "<ul><li>One</li><li>three</li></ul>",
            "<ul><li>One</li><li><del>Two</del> three</li></ul>",
        )

    def test_removed_words_stay_out_of_a_link(self):
        link = '<a href="https://x.example/">link</a>'
        self.check(f"<p>{link} gone</p>", f"<p>{link}</p>", f"<p>{link} <del>gone</del></p>")
        self.check(
            f"<p>One gone {link}</p>",
            f"<p>{link}</p>",
            f"<p><del>One gone</del> {link}</p>",
        )


class BlocksTest(SimpleTestCase):
    def kinds(self, old, new):
        return [part.kind for part in compare_blocks(old, new)]

    def test_equal_added_and_removed(self):
        self.assertEqual(self.kinds(texts("A b c"), texts("A b c")), ["same"])
        self.assertEqual(self.kinds(texts("A"), texts("A", "New")), ["same", "added"])
        self.assertEqual(self.kinds(texts("A", "Old"), texts("A")), ["same", "removed"])

    def test_similar_texts_are_compared_and_others_replaced(self):
        old = texts("The red boat sails on the sea", "Something else entirely")
        new = texts("An inserted line", "The blue boat sails on the sea", "Nothing alike here")
        self.assertEqual(self.kinds(old, new), ["added", "changed", "removed", "added"])

    def test_blocks_without_words_are_replaced(self):
        old = [block("<figure>one two three</figure>", is_text=False)]
        new = [block("<figure>one two four</figure>", is_text=False)]
        self.assertEqual(self.kinds(old, new), ["removed", "added"])

    def test_the_same_words_in_another_format(self):
        (part,) = compare_blocks(texts("One two"), texts("One <strong>two</strong>"))
        self.assertEqual((part.kind, part.html), ("restyled", "<p>One <strong>two</strong></p>"))

    def test_the_address_of_a_link(self):
        old = texts('See <a href="https://a.example/">this</a> today')
        (part,) = compare_blocks(old, texts('See <a href="https://b.example/">this</a> today'))
        self.assertEqual(part.kind, "changed")
        self.assertEqual(
            (part.old_links, part.new_links), (["https://a.example/"], ["https://b.example/"])
        )

        (part,) = compare_blocks(old, texts('See <a href="https://b.example/">this</a> now'))
        self.assertIn("<ins>now</ins>", part.html)
        self.assertEqual(part.new_links, ["https://b.example/"])

    def test_a_key_decides_whether_two_blocks_are_equal(self):
        old = [block("<svg></svg>", is_text=False, key="graph")]
        new = [block("<pre>graph</pre>", is_text=False, key="graph")]
        self.assertEqual(self.kinds(old, new), ["same"])

    def test_a_long_text_takes_no_long_time(self):
        old = texts(*(f"Line {n} with words {n * 7} and {n * 3}" for n in range(1500)))
        new = texts(*(f"Row {n} has words {n * 5} or {n * 2}" for n in range(1500)))
        self.assertTrue(compare_blocks(old, new))


class ComparisonTest(HistoryCase):
    def compare(self, entry, version, basis):
        return self.client.get(self.version_url(entry, version), {"compare": basis})

    def test_with_the_version_before(self):
        post, published, draft = self.two_versions(self.sign_in(Role.AUTHOR))
        response = self.compare(post, draft, "before")
        self.assertContains(response, "<del>Hello</del> <ins>Second</ins>", html=False)
        self.assertNotContains(response, "Third text")
        # The next version in the timeline opens in the same way.
        self.assertContains(response, f'href="{self.version_url(post, published)}?compare=before"')

        response = self.compare(post, published, "before")
        self.assertContains(response, "This is the first version.")

    def test_with_the_present_state(self):
        post, published, _draft = self.two_versions(self.sign_in(Role.AUTHOR))
        response = self.compare(post, published, "present")
        self.assertContains(response, "<del>Hello</del> <ins>Third</ins>", html=False)

    def test_an_equal_paragraph_stays_html(self):
        post = self.old(self.sign_in(Role.AUTHOR))
        text = written("Text")
        self.save(post, title="New", content=text)
        response = self.compare(post, versions(post)[0], "present")
        self.assertContains(response, "<p>Text</p>")

    def test_equal_states(self):
        post = self.draft(self.sign_in(Role.AUTHOR))
        self.act(post, "publish", slug="hello")
        response = self.compare(post, versions(post)[0], "present")
        self.assertContains(response, "There are no differences.")

    def test_an_unknown_basis_shows_the_text(self):
        post, _published, draft = self.two_versions(self.sign_in(Role.AUTHOR))
        response = self.compare(post, draft, "nonsense")
        self.assertContains(response, "Second text")
        self.assertNotContains(response, "<ins>")

    def test_the_details(self):
        author = self.sign_in(Role.AUTHOR)
        image = stored_image(self.site, author, image_file((1200, 630)))
        post = self.draft(author)
        old = {"tags": "Sea, Sun", "share_title": "Look", "card_image": image.pk}
        self.act(post, "publish", slug="hello", **old)
        self.act(post, "publish", slug="hello", tags="Sea, Tea", share_title="See")
        response = self.compare(post, versions(post)[0], "before")
        self.assertContains(response, "<del>Sun</del>")
        self.assertContains(response, "<ins>Tea</ins>")
        self.assertNotContains(response, "<ins>Sea</ins>")
        self.assertContains(response, "<del>Look</del> <ins>See</ins>")
        self.assertContains(response, "Preview image")

        # A new name of a tag is no change of the post.
        Tag.objects.filter(name="Tea").update(name="Coffee")
        response = self.compare(post, versions(post)[0], "present")
        self.assertContains(response, "There are no differences.")

    def test_what_the_editor_adds_to_its_json_is_no_change(self):
        post = self.draft(self.sign_in(Role.AUTHOR))
        self.act(post, "publish", slug="hello")
        text = written("Text")
        text["root"]["children"][0]["textFormat"] = 0
        self.save(type(post).objects.get(pk=post.pk), title="Hello", content=text)
        response = self.compare(post, versions(post)[0], "present")
        self.assertContains(response, "There are no differences.")

    def test_no_field_of_a_version_is_left_out(self):
        post = self.old(self.sign_in(Role.AUTHOR), slug="hello")
        self.save(post, title="New")
        version = versions(post)[0]
        others = {
            "content": written("Other"),
            "cover": {"image": 999},
            "card_image_id": 999,
            "card_is_drawn": True,
            "reference_kind": "like",
        }
        held = version.field_dict | {"reference": "https://bob.example/"}
        old = read_state(post, held, [])
        for name in present_state(post):
            with self.subTest(name):
                new = read_state(post, held | {name: others.get(name, "other")}, [])
                self.assertFalse(compare(self.site, old, new).is_equal)

    def test_a_long_run_of_equal_blocks_is_folded(self):
        same, new = [Part("same", mark_safe("<p>x</p>"))], [Part("added", mark_safe("<p>y</p>"))]
        found = sections(same * 6 + new + same * 2 + new + same * 5)
        shown = [(each.kind, len(each.blocks), each.is_folded) for each in found]
        self.assertEqual(
            shown,
            [
                *(("same", 5, True), ("same", 1, False), ("added", 1, False)),
                *(("same", 2, False), ("added", 1, False)),
                *(("same", 1, False), ("same", 4, True)),
            ],
        )

    def test_values_that_come_or_go(self):
        author = self.sign_in(Role.AUTHOR)
        post = self.draft(author)
        self.act(post, "publish", slug="hello", card_is_drawn="on")
        reference = {"reference": "https://bob.example/", "reference_kind": "reply"}
        self.act(post, "publish", slug="hello", **reference)
        response = self.compare(post, versions(post)[0], "before")
        self.assertContains(response, "<del>Title card</del> <ins>chosen automatically</ins>")
        self.assertRegex(response.text, r"<ins>[^<]*: https://bob\.example/</ins>")

    def test_an_image_of_the_text_that_is_gone(self):
        author = self.sign_in(Role.AUTHOR)
        image = stored_image(self.site, author, image_file())
        text = written("Text")
        post = self.old(author)
        update_draft(post, content=single(image))
        self.save(post, title="Hello", content=text)
        image.delete()
        response = self.compare(post, versions(post)[0], "present")
        self.assertNotContains(response, "There are no differences.")
        self.assertContains(response, "An image that no longer exists")
        self.assertContains(response, "An image of this version no longer exists.")

    def test_the_drawing_of_a_diagram_is_no_change(self):
        diagram = {"type": "diagram", "code": "graph TD; A-->B"}
        text = showing(diagram)
        drawn = [mark_safe("<svg></svg>"), mark_safe("")]
        with mock.patch("chapisho.content.Diagrams.draw", side_effect=drawn):
            (old,), (new,) = (list(content.rendered_blocks(text, {})) for _state in range(2))
        self.assertNotEqual(old.html, new.html)
        self.assertEqual(old.key, new.key)

    def test_a_changed_link_shows_both_addresses(self):
        post = self.draft(self.sign_in(Role.AUTHOR))
        for host in ("a", "b"):
            words = [{"type": "text", "text": "this"}]
            link = {"type": "link", "url": f"https://{host}.example/", "children": words}
            text = showing({"type": "paragraph", "children": [link]})
            update_draft(post, content=text)
            self.act(post, "publish", slug="hello")
        response = self.compare(post, versions(post)[0], "before")
        self.assertContains(response, "<del>https://a.example/</del> <ins>https://b.example/</ins>")

    def test_a_preview_image_that_is_gone(self):
        author = self.sign_in(Role.AUTHOR)
        image = stored_image(self.site, author, image_file((1200, 630)))
        post = self.draft(author)
        self.act(post, "publish", slug="hello", card_image=image.pk)
        image.delete()
        response = self.compare(post, versions(post)[0], "present")
        self.assertContains(response, "<del>an image that no longer exists</del>")
