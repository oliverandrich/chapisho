# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which image stands for a page of a blog on other sites. cards.py draws it."""

from dataclasses import replace

from django.http import HttpResponse
from django.shortcuts import redirect
from django.utils.cache import patch_cache_control

from chapisho import cards, content
from chapisho.cards import Card
from chapisho.images import DAMAGED
from chapisho.models import Entry, Image, Post, Site, Tag

ONE_YEAR = 60 * 60 * 24 * 365


def site_card(site: Site) -> Card:
    return Card(title=site.name, seed=site.slug, alt=site.name)


def tag_card(tag: Tag) -> Card:
    return Card(title=tag.name, label=tag.site.name, seed=tag.slug, alt=tag.name)


def entry_card(entry: Entry) -> Card:
    """The first image that readers see in the post or page, or else a card with its title."""

    title = entry.public_title or content.excerpt(entry.public_content, 120)
    if isinstance(entry, Post):
        title = title or entry.reference_name
    # A page has no code, but its number stays too.
    seed = entry.code if isinstance(entry, Post) else f"page-{entry.pk}"
    card = Card(title=title, label=entry.site.name, seed=seed, alt=title or entry.site.name)

    shown = list(content.shown_image_ids(entry.public_content))
    found = Image.objects.filter(
        site=entry.site_id, width__gte=cards.MIN_WIDTH, height__gte=cards.MIN_HEIGHT
    ).in_bulk([number for number, _alt in shown])
    for number, alt in shown:
        if image := found.get(number):
            return replace(card, image=str(image.file.name), alt=alt)
    return card


def card_response(card: Card, key: str, address: str) -> HttpResponse:
    """The image, or a redirect to `address` if `key` belongs to an earlier one."""

    if key != card.key:
        return redirect(address)

    try:
        data = cards.stored(card)
    except DAMAGED:
        # Its file is lost or damaged.
        data = cards.stored(replace(card, image=""))

    response = HttpResponse(data, content_type="image/jpeg")
    patch_cache_control(response, public=True, max_age=ONE_YEAR, immutable=True)
    return response
