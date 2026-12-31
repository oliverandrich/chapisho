# SPDX-License-Identifier: AGPL-3.0-or-later
"""The differences between two states of a post or page, for the page with its versions."""

import re
from dataclasses import dataclass
from itertools import groupby
from typing import Any

from django.utils.html import escape, format_html, format_html_join
from django.utils.safestring import SafeString, mark_safe
from django.utils.text import capfirst
from django.utils.translation import gettext as _
from reversion.models import Version

from chapisho import content, images
from chapisho.diff import Part, compare_blocks, mark_words
from chapisho.models import Entry, Post, Site
from chapisho.studio import blog_url
from chapisho.versions import present_state, present_tag_names, sorted_tags

# Two slashes begin the address of another host.
INNER_LINK = re.compile(r'href="/(?!/)')
# A longer run of equal blocks is folded, apart from the neighbours of a change.
SHOWN_RUN = 3


@dataclass
class State:
    """What a comparison looks at."""

    title: str
    excerpt: str
    text: dict
    address: str
    tags: list[str]
    reference: str
    share_title: str
    share_description: str
    card_image: int | None
    card_is_drawn: bool


@dataclass
class Section:
    """Neighbouring blocks of one kind."""

    kind: str
    blocks: list[Part]
    is_folded: bool = False


@dataclass
class Comparison:
    title: SafeString
    excerpt: SafeString
    sections: list[Section]
    # The label of each detail that differs, and its marked value.
    details: list[tuple[str, SafeString]]
    is_equal: bool


def state_of_version(entry: Entry, version: Version) -> State:
    tags = present_tag_names(version) if isinstance(entry, Post) else []
    return read_state(entry, version.field_dict, tags)


def state_of_entry(entry: Entry) -> State:
    """The state of the draft."""

    draft = entry.draft
    tags = [tag.name for tag in sorted_tags(draft)]
    return read_state(entry, present_state(draft) | {"slug": draft.slug}, tags)


def read_state(entry: Entry, held: dict[str, Any], tags: list[str]) -> State:
    reference = held.get("reference", "")
    if reference:
        reference = f"{Post.Reference(held['reference_kind']).label}: {reference}"
    return State(
        title=held["title"],
        excerpt=held["excerpt"],
        text=content.with_cover(held["content"], held["cover"]),
        address=f"/{entry.address_with(held['slug'])}/" if held["slug"] else "",
        tags=tags,
        reference=reference,
        share_title=held["share_title"],
        share_description=held["share_description"],
        card_image=held["card_image_id"],
        card_is_drawn=held["card_is_drawn"],
    )


def lead_to_blog(html: SafeString, blog: str | None) -> SafeString:
    """The HTML with links within the blog that lead there and not into the studio."""

    # The renderer escapes quotation marks in the text, so this finds attributes only.
    return mark_safe(INNER_LINK.sub(f'href="{escape(blog)}', html)) if blog else html


def compare(site: Site, old: State, new: State) -> Comparison:
    chosen = [each.card_image for each in (old, new) if each.card_image]
    cards = [content.with_cover({}, {"image": number}) for number in chosen]
    pictures = images.pictures(site, old.text, new.text, *cards)
    blog = blog_url(site, "/")

    gone = format_html("<p>{}</p>", capfirst(_("an image that no longer exists")))

    def blocks(state: State) -> list[content.RenderedBlock]:
        found = list(content.rendered_blocks(state.text, pictures))
        for block in found:
            html = lead_to_blog(block.html, blog)
            block.html = html + gone if block.lacks_image else html
        return found

    parts = compare_blocks(blocks(old), blocks(new))
    details = changed_details(old, new, pictures)
    is_same_text = all(part.kind == "same" for part in parts)
    is_same_head = (old.title, old.excerpt) == (new.title, new.excerpt)
    return Comparison(
        title=mark_words(escape(old.title), escape(new.title)),
        excerpt=mark_words(escape(old.excerpt), escape(new.excerpt)),
        sections=sections(parts),
        details=details,
        is_equal=is_same_text and is_same_head and not details,
    )


def sections(parts: list[Part]) -> list[Section]:
    """The blocks by kind. Of a long run of equal ones, only the neighbours of a change show."""

    runs = [Section(kind, list(run)) for kind, run in groupby(parts, lambda part: part.kind)]
    found = []
    for number, run in enumerate(runs):
        if run.kind != "same" or len(run.blocks) <= SHOWN_RUN:
            found.append(run)
            continue

        start = 1 if number > 0 else 0
        end = len(run.blocks) - (1 if number < len(runs) - 1 else 0)
        for blocks, is_folded in [
            (run.blocks[:start], False),
            (run.blocks[start:end], True),
            (run.blocks[end:], False),
        ]:
            if blocks:
                found.append(Section("same", blocks, is_folded))
    return found


def marks(removed: list[str], added: list[str]) -> SafeString:
    """Values that have no words to compare. An empty one is left out."""

    found = [("del", value) for value in removed] + [("ins", value) for value in added]
    shown = ((content.element(tag, value),) for tag, value in found if value)
    return format_html_join(" ", "{}", shown)


def changed_details(
    old: State, new: State, pictures: dict[int, content.Picture]
) -> list[tuple[str, SafeString]]:
    found = []
    if old.address != new.address:
        found.append((_("Address"), marks([old.address], [new.address])))
    if old.tags != new.tags:
        removed = [name for name in old.tags if name not in new.tags]
        added = [name for name in new.tags if name not in old.tags]
        found.append((_("Tags"), marks(removed, added)))
    if old.reference != new.reference:
        found.append((_("Reaction to another site"), marks([old.reference], [new.reference])))

    for label, before, after in [
        (_("title when shared"), old.share_title, new.share_title),
        (_("description when shared"), old.share_description, new.share_description),
    ]:
        if before != after:
            found.append((capfirst(label), mark_words(escape(before), escape(after))))

    if (old.card_image, old.card_is_drawn) != (new.card_image, new.card_is_drawn):
        cards = marks([card(old, pictures)], [card(new, pictures)])
        found.append((_("Preview image"), cards))
    return found


def card(state: State, pictures: dict[int, content.Picture]) -> str:
    if state.card_is_drawn:
        return _("Title card")
    if not state.card_image:
        return _("chosen automatically")

    picture = pictures.get(state.card_image)
    if picture is None:
        return _("an image that no longer exists")
    return format_html(
        '<img src="{}" alt="{}" width="{}" height="{}">',
        *(picture.src, picture.alt, str(picture.width), str(picture.height)),
    )
