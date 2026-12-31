# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which image stands for a page of a blog, on other sites and in the lists of the studio.

cards.py draws the one for other sites.
"""

from collections.abc import Callable, Iterable
from dataclasses import replace

from django.http import HttpResponse
from django.shortcuts import redirect
from django.utils.cache import patch_cache_control
from django.utils.translation import gettext as _

from chapisho import cards, content
from chapisho.cards import Card
from chapisho.images import DAMAGED, picture
from chapisho.models import Entry, Image, Post, PostDetails, Series, Site, Tag, Text, User

ONE_YEAR = 60 * 60 * 24 * 365


def titled_card(site: Site, title: str, seed: str, author: User | None = None) -> Card:
    """A drawn card in the style of the site, with the photo of the author if it shows them."""

    style = Site.CardStyle(site.card_style)
    background = ""
    if style == Site.CardStyle.BACKGROUND:
        if site.card_background:
            background = str(site.card_background.file.name)
        else:
            # Somebody deleted the image outside the studio.
            style = Site.CardStyle.LINES

    return Card(
        title=title,
        # The start page has the name as its title.
        label=site.name if site.card_label and title != site.name else "",
        seed=seed,
        style=style.value,
        palette=site.card_palette,
        background=background,
        photo=(author.photo.name or "") if author and site.card_photo else "",
        alt=title or site.name,
    )


def site_card(site: Site) -> Card:
    return titled_card(site, site.name, site.slug)


def tag_card(site: Site, tag: Tag) -> Card:
    return titled_card(site, tag.name, tag.slug)


def series_card(site: Site, series: Series) -> Card:
    return titled_card(site, series.name, series.slug)


def author_card(site: Site, author: User) -> Card:
    return titled_card(site, author.name, str(author.slug), author)


def example_card(site: Site) -> Card:
    """The card of the newest post with a title, for the settings.

    It shows where a photo would be, also if the author has none.
    """

    posts = Post.objects.filter(site=site).public().exclude(title="")
    if post := posts.order_by("-published_at", "-pk").first():
        title = post.share_title or post.title
        card = titled_card(site, title, post.code, post.author)
    else:
        card = titled_card(site, _("The first walk of the year"), "example")

    if site.card_photo and not card.photo:
        return replace(card, photo=cards.SILHOUETTE)
    return card


def entry_card(site: Site, entry: Entry) -> Card:
    """What somebody chose, the first image that readers see, or else a card with the title."""

    return card_for(site, entry, entry)


def draft_card(site: Site, entry: Entry) -> Card:
    """The same for the draft."""

    return card_for(site, entry, entry.draft)


def card_for(site: Site, entry: Entry, text: Text) -> Card:
    title, state = text.title, text.shown_content
    if entry.is_start_page:
        # The title is a name for the studio, such as "Start". The page does not show it.
        title = site.name
    title = text.share_title or title or content.excerpt(state, 120)
    if isinstance(text, PostDetails):
        title = title or text.reference_name
    # A page has no code, but its number stays too.
    seed = entry.code if isinstance(entry, Post) else f"page-{entry.pk}"
    card = titled_card(site, title, seed, entry.author)

    if text.card_is_drawn:
        return card

    shown = list(content.shown_image_ids(state))
    if image := text.card_image:
        # It may be the preview of a video in the text.
        alt = dict(reversed(shown)).get(image.pk) or image.alt or card.alt
        return replace(card, image=str(image.file.name), photo="", alt=alt)

    found = Image.objects.filter(
        site=site, width__gte=cards.MIN_WIDTH, height__gte=cards.MIN_HEIGHT
    ).in_bulk([number for number, _title in shown])
    for number, title in shown:
        if image := found.get(number):
            return replace(card, image=str(image.file.name), photo="", alt=title or image.alt)
    return card


def thumbnails(site: Site, entries: Iterable[Entry]) -> dict[int, content.Picture]:
    """The image to recognise each entry by in the studio, with the number of the entry as key.

    It is chosen as for the card of the draft. Small images count too, and an entry with
    a drawn card shows its first image.
    """

    candidates = {}
    for entry in entries:
        draft = entry.draft
        numbers = [number for number, _title in content.shown_image_ids(draft.shown_content)]
        if draft.card_image_id and not draft.card_is_drawn:
            numbers.insert(0, draft.card_image_id)
        candidates[entry.pk] = numbers

    found = Image.objects.filter(site=site).in_bulk(set().union(*candidates.values()))
    return {
        pk: picture(image)
        for pk, numbers in candidates.items()
        if (image := next(filter(None, map(found.get, numbers)), None))
    }


def made(card: Card, make: Callable[[Card], bytes]) -> bytes:
    """What `make` returns for the card, or for a simpler one if a file of it is lost or damaged."""

    simpler = replace(card, image="", photo="")
    for each in (card, simpler):
        try:
            return make(each)
        except DAMAGED:
            continue
    return make(replace(simpler, style="lines", background=""))


def card_response(card: Card, key: str, address: str) -> HttpResponse:
    """The image, or a redirect to `address` if `key` belongs to an earlier one."""

    if key != card.key:
        return redirect(address)

    response = HttpResponse(made(card, cards.stored), content_type="image/jpeg")
    patch_cache_control(response, public=True, max_age=ONE_YEAR, immutable=True)
    return response
