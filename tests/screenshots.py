# SPDX-License-Identifier: AGPL-3.0-or-later
"""Takes the pictures of the product site from a demo blog. Run with `mise run screenshots`.

The test runner does not collect this module, since its name does not start with `test`.
Every text, name and picture is invented here.
Each view is taken in light and dark, as docs/assets/shots/<name>-<scheme>.webp.
"""

import io
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest import mock
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.tasks import TaskResultStatus
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from django_periodic_tasks.models import ScheduledTask
from django_tasks_db.models import DBTaskResult
from PIL import Image as Pillow
from playwright.sync_api import FloatRect, Locator, ViewportSize, expect
from playwright.sync_api import Page as BrowserPage

from chapisho import backups, connections, site_icon, theme_uploads
from chapisho.invitations import invite
from chapisho.models import (
    Domain,
    EntryVersion,
    Folder,
    Image,
    Link,
    MastodonAccount,
    MastodonStatus,
    Membership,
    Mention,
    Page,
    Post,
    ProfileLink,
    Series,
    Site,
    Tag,
    User,
    status_source,
)
from chapisho.photo import change_photo
from chapisho.reactions import collect_reactions
from chapisho.tasks import StaleTaskError
from chapisho.versions import record
from tests.browser import BrowserTestCase
from tests.entries import make_entry, update_draft
from tests.test_table import ROW, cell, table
from tests.test_content import document, node, paragraph, text
from tests.test_theme_docs import first_theme
from tests.test_theme_uploads import zipped
from tests.utils import stored_image

SHOTS = Path(__file__).resolve().parents[1] / "docs" / "assets" / "shots"
# The landing page shows these far below their size, see `shot` in site-theme/home.html.
SMALLER = {"editor": (960, 1440), "photos-theme": (960,), "phone-post": (390,)}
WIDE = ViewportSize(width=1440, height=900)
# The site shows these pictures in half its width, so their text has to be larger.
HALF = ViewportSize(width=960, height=600)
DESK = ViewportSize(width=1200, height=750)
PHONE = ViewportSize(width=390, height=844)
# Three of these stand side by side.
CARD = ViewportSize(width=480, height=560)

# Pictures below the fold load lazily and stay incomplete. page.wait_for_function() would need
# eval(), which the policy of a blog refuses.
PICTURES_LOADED = """() => Promise.all([
    document.fonts.ready,
    ...[...document.images]
        .filter((image) => image.checkVisibility()
            && image.getBoundingClientRect().top < innerHeight)
        .filter((image) => !image.complete)
        .map((image) => new Promise((resolve) => image.addEventListener("load", resolve))),
])"""

# The test server has another port each time, which no blog of a reader has.
REAL_ADDRESSES = """() => {
    const texts = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    while (texts.nextNode()) {
        const text = texts.currentNode;
        const shown = text.data
            .replace(/http:\\/\\/tide\\.localhost:\\d+/g, "https://tide.example")
            .replace(/tide\\.localhost/g, "tide.example");
        if (shown !== text.data) text.data = shown;
    }
}"""


def lighthouse(w: int, h: int) -> str:
    return f"""<defs><linearGradient id="g" x2="0" y2="1"><stop stop-color="#27235c"/>
      <stop offset=".6" stop-color="#c2477f"/><stop offset="1" stop-color="#f9b17a"/>
      </linearGradient></defs><rect width="{w}" height="{h}" fill="url(#g)"/>
      <path d="M{w * 0.7} {h * 0.3}L0 {h * 0.1}V{h * 0.38}Z" fill="#ffe8b8" opacity=".45"/>
      <path d="M0 {h * 0.78}H{w}V{h}H0Z" fill="#1b1b45"/>
      <path d="M{w * 0.5} {h * 0.82}Q{w * 0.7} {h * 0.66} {w} {h * 0.74}V{h}H{w * 0.4}Z"
        fill="#0f0f2b"/>
      <path d="M{w * 0.675} {h * 0.35}H{w * 0.725}L{w * 0.74} {h * 0.74}H{w * 0.66}Z"
        fill="#fdf3e7"/>
      <path d="M{w * 0.672} {h * 0.46}H{w * 0.728}L{w * 0.732} {h * 0.56}H{w * 0.668}Z"
        fill="#c6005c"/>
      <rect x="{w * 0.682}" y="{h * 0.27}" width="{w * 0.036}" height="{h * 0.08}" fill="#ffd166"/>
      <path d="M{w * 0.675} {h * 0.27}L{w * 0.7} {h * 0.2}L{w * 0.725} {h * 0.27}Z"
        fill="#0f0f2b"/>"""


def mudflat(w: int, h: int) -> str:
    pools = "".join(
        f'<ellipse cx="{w * x}" cy="{h * y}" rx="{w * r}" ry="{h * r * 0.22}" fill="#cfe8ee"/>'
        for x, y, r in ((0.2, 0.62, 0.13), (0.62, 0.7, 0.2), (0.32, 0.85, 0.24), (0.88, 0.9, 0.16))
    )
    return f"""<rect width="{w}" height="{h}" fill="#dfeef0"/>
      <circle cx="{w * 0.28}" cy="{h * 0.26}" r="{h * 0.09}" fill="#fff"/>
      <path d="M0 {h * 0.46}H{w}V{h}H0Z" fill="#8d9b8a"/>
      <path d="M0 {h * 0.46}H{w}V{h * 0.5}H0Z" fill="#5f7f86"/>{pools}
      <path d="M{w * 0.74} {h * 0.62}V{h * 0.36}M{w * 0.8} {h * 0.6}V{h * 0.38}
        M{w * 0.86} {h * 0.58}V{h * 0.4}" stroke="#3a4640" stroke-width="{w * 0.008}"/>"""


def boats(w: int, h: int) -> str:
    fleet = "".join(
        f'<path d="M{w * x} {h * y}h{w * 0.2}l-{w * 0.03} {h * 0.09}h-{w * 0.14}Z" fill="{c}"/>'
        f'<path d="M{w * (x + 0.1)} {h * y}v-{h * 0.3}l{w * 0.08} {h * 0.25}Z" fill="#fff7ea"/>'
        for x, y, c in ((0.08, 0.6, "#c6005c"), (0.4, 0.7, "#f2a33a"), (0.7, 0.58, "#23395b"))
    )
    return f"""<rect width="{w}" height="{h}" fill="#9ad1d4"/>
      <path d="M0 {h * 0.6}Q{w * 0.25} {h * 0.56} {w * 0.5} {h * 0.6}T{w} {h * 0.6}V{h}H0Z"
        fill="#2a7f8e"/>{fleet}
      <path d="M0 {h * 0.84}Q{w * 0.25} {h * 0.79} {w * 0.5} {h * 0.84}T{w} {h * 0.84}V{h}H0Z"
        fill="#1f6472"/>"""


def huts(w: int, h: int) -> str:
    row = "".join(
        f'<path d="M{w * x} {h * 0.76}V{h * 0.46}L{w * (x + 0.085)} {h * 0.32}'
        f'L{w * (x + 0.17)} {h * 0.46}V{h * 0.76}Z" fill="{c}"/>'
        f'<rect x="{w * (x + 0.055)}" y="{h * 0.54}" width="{w * 0.06}" height="{h * 0.22}"'
        ' fill="#fff7ea"/>'
        for x, c in ((0.06, "#e4572e"), (0.29, "#f2c14e"), (0.52, "#3a7ca5"), (0.75, "#c6005c"))
    )
    return f"""<rect width="{w}" height="{h}" fill="#f7dcc4"/>
      <path d="M0 {h * 0.72}H{w}V{h}H0Z" fill="#e2b98a"/>{row}"""


def kettle(w: int, h: int) -> str:
    x = w / 2
    return f"""<rect width="{w}" height="{h}" fill="#24344d"/>
      <path d="M0 {h * 0.78}H{w}V{h}H0Z" fill="#8a5a3b"/>
      <path d="M{x - h * 0.24} {h * 0.78}Q{x - h * 0.28} {h * 0.42} {x} {h * 0.42}
        T{x + h * 0.24} {h * 0.78}Z" fill="#f2a33a"/>
      <path d="M{x + h * 0.2} {h * 0.62}L{x + h * 0.38} {h * 0.48}" stroke="#f2a33a"
        stroke-width="{h * 0.06}"/>
      <path d="M{x - h * 0.17} {h * 0.45}Q{x} {h * 0.18} {x + h * 0.17} {h * 0.45}" fill="none"
        stroke="#fff7ea" stroke-width="{h * 0.03}"/>
      <path d="M{x + h * 0.4} {h * 0.4}q{h * 0.06} -{h * 0.07} 0 -{h * 0.14}t0 -{h * 0.14}"
        fill="none" stroke="#fff7ea" stroke-width="{h * 0.02}" stroke-linecap="round"/>"""


def buoy(w: int, h: int) -> str:
    return f"""<rect width="{w}" height="{h}" fill="#f3e9dc"/>
      <path d="M0 {h * 0.66}Q{w * 0.25} {h * 0.6} {w * 0.5} {h * 0.66}T{w} {h * 0.66}V{h}H0Z"
        fill="#3a7ca5"/>
      <path d="M{w * 0.44} {h * 0.26}H{w * 0.56}L{w * 0.6} {h * 0.68}H{w * 0.4}Z" fill="#c6005c"/>
      <path d="M{w * 0.427} {h * 0.4}H{w * 0.573}L{w * 0.584} {h * 0.52}H{w * 0.416}Z"
        fill="#fff7ea"/><circle cx="{w * 0.5}" cy="{h * 0.21}" r="{h * 0.05}" fill="#23395b"/>
      <path d="M0 {h * 0.74}Q{w * 0.25} {h * 0.69} {w * 0.5} {h * 0.74}T{w} {h * 0.74}V{h}H0Z"
        fill="#2b6286"/>"""


def moonrise(w: int, h: int) -> str:
    glints = "".join(
        f'<rect x="{w * (0.5 - r / 2)}" y="{h * y}" width="{w * r}" height="{h * 0.02}"'
        f' rx="{h * 0.01}" fill="#ffe8b8"/>'
        for y, r in ((0.66, 0.2), (0.73, 0.14), (0.8, 0.22), (0.88, 0.1))
    )
    return f"""<rect width="{w}" height="{h}" fill="#1d2b53"/>
      <circle cx="{w * 0.5}" cy="{h * 0.4}" r="{h * 0.17}" fill="#ffe8b8"/>
      <path d="M0 {h * 0.6}H{w}V{h}H0Z" fill="#111a36"/>{glints}"""


def island(w: int, h: int) -> str:
    return f"""<rect width="{w}" height="{h}" fill="#ffd9a0"/>
      <circle cx="{w * 0.62}" cy="{h * 0.5}" r="{h * 0.16}" fill="#f0643c"/>
      <path d="M{w * 0.2} {h * 0.62}Q{w * 0.45} {h * 0.34} {w * 0.8} {h * 0.62}Z" fill="#5b2a4e"/>
      <path d="M0 {h * 0.62}H{w}V{h}H0Z" fill="#c2477f"/>
      <path d="M0 {h * 0.78}H{w}V{h}H0Z" fill="#9c3268"/>"""


def rope(w: int, h: int) -> str:
    rings = "".join(
        f'<circle cx="{w * 0.5}" cy="{h * 0.52}" r="{h * r}" fill="none" stroke="{c}"'
        f' stroke-width="{h * 0.055}"/>'
        for r, c in ((0.08, "#c98f4e"), (0.15, "#e8bd7d"), (0.22, "#c98f4e"), (0.29, "#e8bd7d"))
    )
    return f'<rect width="{w}" height="{h}" fill="#2a7f8e"/>{rings}'


def hull(w: int, h: int) -> str:
    ribs = "".join(
        f'<path d="M{w * x} {h * 0.5}Q{w * (x + 0.01)} {h * 0.66} {w * (x + 0.03)} {h * 0.75}"'
        f' fill="none" stroke="#a8652f" stroke-width="{h * 0.012}"/>'
        for x in (0.3, 0.38, 0.46, 0.54, 0.62)
    )
    return f"""<rect width="{w}" height="{h}" fill="#dbe7e4"/>
      <path d="M0 {h * 0.24}L{w * 0.5} {h * 0.04}L{w} {h * 0.24}V0H0Z" fill="#1f5f66"/>
      <path d="M{w * 0.08} {h * 0.2}V{h * 0.86}M{w * 0.92} {h * 0.2}V{h * 0.86}" stroke="#1f5f66"
        stroke-width="{w * 0.02}"/>
      <path d="M0 {h * 0.84}H{w}V{h}H0Z" fill="#b9a58a"/>
      <path d="M{w * 0.14} {h * 0.42}Q{w * 0.5} {h * 0.54} {w * 0.86} {h * 0.4}
        Q{w * 0.8} {h * 0.76} {w * 0.66} {h * 0.76}H{w * 0.3}Q{w * 0.2} {h * 0.7} {w * 0.14}
        {h * 0.42}Z" fill="#d08a4a"/>{ribs}
      <path d="M{w * 0.34} {h * 0.76}L{w * 0.3} {h * 0.86}H{w * 0.38}ZM{w * 0.62} {h * 0.76}
        L{w * 0.58} {h * 0.86}H{w * 0.66}Z" fill="#5a4632"/>"""


def anchor(w: int, h: int) -> str:
    x = w / 2
    return f"""<rect width="{w}" height="{h}" fill="#0f766e"/>
      <g fill="none" stroke="#fff" stroke-width="{h * 0.06}" stroke-linecap="round">
      <circle cx="{x}" cy="{h * 0.24}" r="{h * 0.07}"/><path d="M{x} {h * 0.31}V{h * 0.8}
        M{x - h * 0.13} {h * 0.42}H{x + h * 0.13}M{x - h * 0.27} {h * 0.58}
        Q{x - h * 0.22} {h * 0.8} {x} {h * 0.8}T{x + h * 0.27} {h * 0.58}"/></g>"""


def portrait(w: int, h: int) -> str:
    x = w / 2
    return f"""<rect width="{w}" height="{h}" fill="#ffd166"/>
      <path d="M{x - h * 0.36} {h}Q{x - h * 0.34} {h * 0.7} {x} {h * 0.7}T{x + h * 0.36} {h}Z"
        fill="#23395b"/>
      <path d="M{x - h * 0.07} {h * 0.56}H{x + h * 0.07}V{h * 0.72}Q{x} {h * 0.8}
        {x - h * 0.07} {h * 0.72}Z" fill="#d99a6c"/>
      <circle cx="{x}" cy="{h * 0.42}" r="{h * 0.18}" fill="#e8b083"/>
      <path d="M{x - h * 0.2} {h * 0.4}Q{x - h * 0.2} {h * 0.18} {x} {h * 0.18}
        T{x + h * 0.2} {h * 0.4}Z" fill="#c6005c"/>
      <circle cx="{x}" cy="{h * 0.17}" r="{h * 0.035}" fill="#fff7ea"/>"""


ALTS = {
    lighthouse: "A lighthouse with a red band at dusk, its beam over the sea",
    mudflat: "Mudflats at low tide with pools and three posts",
    boats: "Three small sailing boats on a green sea",
    huts: "Four coloured beach huts in a row",
    kettle: "An orange kettle on a wooden table",
    buoy: "A red and white buoy in calm water",
    moonrise: "The moon above a dark sea",
    island: "An island in front of the setting sun",
    rope: "A coiled rope on a green deck",
}


@override_settings(ROOT_URLCONF="chapisho.urls")
class Screenshots(BrowserTestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        media = override_settings(MEDIA_ROOT=directory.name)
        media.enable()
        self.addCleanup(media.disable)

        super().setUp()
        SHOTS.mkdir(parents=True, exist_ok=True)
        self.robin = User.objects.create(username="robin", name="Robin Vale")
        self.site = self.make_site("Low Tide", "tide")
        self.canvas = self.browser.new_page()
        self.pictures = {art: self.draw(art) for art in ALTS}
        self.write_posts()

        self.set_icon(self.site, lighthouse)
        self.diary = self.make_site(
            "Robin Vale", "robin", "I repair boats, walk a lot and write some of it down."
        )
        self.set_icon(self.diary, portrait)
        self.yard = self.make_site("Vale Boatyard", "yard", "Wooden boats, built and repaired.")
        self.set_icon(self.yard, anchor)

    def set_icon(self, site: Site, art: Any) -> None:
        picture = self.pictures.get(art) or self.draw(art, site)
        with picture.file.open() as file:
            site_icon.change(site, ContentFile(site_icon.square(file.read())))

    def make_site(
        self,
        name: str,
        slug: str,
        words: str = "Walks, boats and weather from a small harbour town.",
    ) -> Site:
        site = Site.objects.create(
            name=name, slug=slug, shows_covers=True, description=document(paragraph(words))
        )
        Domain.objects.create(site=site, host=f"{slug}.localhost", is_primary=True)
        Membership.objects.create(user=self.robin, site=site, role=Membership.Role.ADMIN)
        lists = (("Posts", "/"), ("Photos", "/photos/"), ("Archive", "/archive/"))
        for position, (title, url) in enumerate(lists):
            Link.objects.create(site=site, place="menu", position=position, title=title, url=url)
        return site

    def draw(self, art: Any, site: Site | None = None) -> Image:
        w, h = 1600, 1000
        self.canvas.set_viewport_size(ViewportSize(width=w, height=h))
        self.canvas.set_content(
            f'<body style="margin:0"><svg xmlns="http://www.w3.org/2000/svg" width="{w}" '
            f'height="{h}" style="display:block">{art(w, h)}</svg>'
        )
        upload = SimpleUploadedFile(f"{art.__name__}.png", self.canvas.screenshot())

        image = stored_image(site or self.site, self.robin, upload)
        Image.objects.filter(pk=image.pk).update(alt=ALTS.get(art, ""))
        return image

    def write_posts(self) -> None:
        shown = {art: {"type": "image", "image": each.pk} for art, each in self.pictures.items()}
        self.lamp = self.write(
            "The lamp room is open on Sundays",
            1,
            paragraph(
                "The stairs are narrow, and somebody has painted the whole handrail white. "
                "At the top, Ida unlocks a small door and says what she says to everyone: "
                "mind your head, then look left."
            ),
            node("heading", text("What the light does"), tag="h2"),
            paragraph(
                "It turns once every nine seconds. The lens weighs more than my car, and a child "
                "could move it with one finger."
            ),
            node(
                "infobox",
                node("paragraph", text("Going there", 1)),
                paragraph("Sundays from two to five, from Easter until October. Bring a jacket."),
            ),
            cover={"image": self.pictures[lighthouse].pk},
            tags=("Walks",),
        )
        self.write(
            "",
            2,
            paragraph("Fog until noon. The ferry sounded its horn, and a dog answered."),
            kind=Post.Kind.NOTE,
        )
        self.write("Huts, repainted", 4, shown[huts], kind=Post.Kind.PHOTO, tags=("Town",))
        self.write(
            "What the mud keeps",
            7,
            paragraph(
                "Twice a day the harbour empties, and for a few hours you can walk where the "
                "boats were. I found a spoon, two marbles and most of a chair."
            ),
            cover={"image": self.pictures[mudflat].pk},
            tags=("Walks",),
        )
        self.write("Regatta, slowly", 9, shown[boats], kind=Post.Kind.PHOTO, tags=("Boats",))
        self.write(
            "Tea for a north-easter",
            12,
            paragraph("Black, strong, and in the pot that does not drip."),
            shown[kettle],
            tags=("Town",),
        )
        for days, (title, art) in enumerate(
            (("Number nine", buoy), ("Ten past six", moonrise), ("Out there", island)), start=15
        ):
            self.write(title, days, shown[art], kind=Post.Kind.PHOTO)
        gallery = [{"image": self.pictures[art].pk} for art in (rope, lighthouse, mudflat)]
        self.write(
            "Three from the pier", 20, {"type": "gallery", "images": gallery}, tags=("Boats",)
        )

        self.waiting = make_entry(
            Post,
            site=self.site,
            author=self.robin,
            draft__title="A short history of our ferry",
            draft__content=document(
                paragraph(
                    "The first ferry was a rowing boat, and its timetable was a bell on a post. "
                    "If you rang it twice, you had a horse with you."
                ),
                paragraph(
                    "Today it takes eleven minutes. The bell hangs in the ticket office, and "
                    "nobody is allowed to ring it."
                ),
                node("paragraph"),
            ),
        )
        self.waiting.draft.tags.set(Tag.objects.filter(name__in=("Boats", "Town")))

    def write(
        self,
        title: str,
        days: int,
        *blocks: dict[str, Any],
        kind: str = Post.Kind.ARTICLE,
        tags: tuple[str, ...] = (),
        site: Site | None = None,
        **details: Any,
    ) -> Post:
        site = site or self.site
        found = [
            Tag.objects.get_or_create(site=site, name=name, slug=name.lower())[0] for name in tags
        ]
        post = make_entry(
            Post,
            site=site,
            author=self.robin,
            kind=kind,
            published_at=timezone.now() - timedelta(days=days),
            draft__title=title,
            draft__content=document(*blocks),
            # The studio leaves out what nobody has written in.
            draft__revision=1,
            **{f"draft__{name}": value for name, value in details.items()},
        )
        post.draft.tags.set(found)
        post.publish()
        update_draft(post, updated_at=post.published_at)
        return post

    def fill_blogs(self) -> None:
        """A personal blog, one of a company and one with photos, each with its own look."""

        self.write(
            "",
            0,
            paragraph("Coffee on the pier, and the first swallow of the year above it."),
            kind=Post.Kind.NOTE,
            site=self.diary,
        )
        self.write(
            "Why I still write letters",
            2,
            paragraph("My aunt has no phone. She has a drawer full of stamps, and opinions."),
            site=self.diary,
        )
        self.write(
            "",
            3,
            paragraph("Who else counts the steps of every lighthouse? 199 today."),
            kind=Post.Kind.NOTE,
            site=self.diary,
        )
        Site.objects.filter(pk=self.diary.pk).update(theme="microblog")

        hull_image = self.draw(hull, self.yard)
        self.write(
            "The Marlene is back in the water",
            1,
            {"type": "image", "image": hull_image.pk},
            paragraph("Eleven weeks, 64 new planks and one very patient owner."),
            kind=Post.Kind.PHOTO,
            site=self.yard,
            tags=("Repairs",),
        )
        self.write(
            "Open workshop on 14 March",
            6,
            paragraph("We show how a plank is bent. Coffee is free, and children are welcome."),
            site=self.yard,
            tags=("Dates",),
        )
        accent = {"default": {"accent": "#0f766e"}}
        Site.objects.filter(pk=self.yard.pk).update(theme_settings=accent)

        Post.objects.filter(site=self.site).exclude(kind=Post.Kind.PHOTO).delete()
        Site.objects.filter(pk=self.site.pk).update(theme="photos")

    def rewrite_lamp(self) -> None:
        """A second draft of the published post, for the comparison."""

        now = timezone.now()
        reasons = EntryVersion.Reason
        record(self.lamp, reasons.PUBLISHED, now - timedelta(days=1), self.robin)

        draft = self.lamp.draft
        draft.title = "The lamp room opens on Saturdays too"
        blocks = draft.content["root"]["children"]
        blocks[0] = paragraph(
            "The stairs are narrow, and somebody has painted the whole handrail red. "
            "At the top, Ida unlocks a small door and says what she says to everyone: "
            "mind your head, then look left. Look right as well."
        )
        draft.save()
        record(draft, reasons.WRITING, now - timedelta(hours=2), self.robin)

    def add_reactions(self) -> None:
        now = timezone.now()
        server = "social.example"
        # The blog shows the numbers and the link to Mastodon only for a shared post.
        shared = MastodonStatus.objects.create(
            site=self.site,
            post=self.lamp,
            server=server,
            username="tide",
            status_id="100",
            url=f"https://{server}/@tide/100",
        )
        replies = (
            (
                "Ida Brandt",
                "ida",
                "Tell them to bring good shoes. The stairs are steep near the top.",
                "",
            ),
            ("Low Tide", "tide", "Thank you, we will put that on the sign.", "1"),
            ("Mateo Ruiz", "mateo", "Nine seconds! I have counted eight for thirty years.", ""),
        )
        for number, (name, person, words, answered) in enumerate(replies, start=1):
            address = f"https://{server}/@{person}"
            Mention.objects.create(
                site=self.site,
                post=self.lamp,
                origin=Mention.Origin.MASTODON,
                kind=Mention.Kind.REPLY,
                status=Mention.Status.SHOWN,
                source=status_source(server, str(number)),
                answers=status_source(server, answered) if answered else "",
                url=f"{address}/{number}",
                host=server,
                person=f"@{person}@{server}",
                is_own=person == "tide",
                author_name=name,
                author_url=address,
                text=words,
                published_at=now - timedelta(hours=9 - number * 2),
            )
        for number in range(3, 12):
            Mention.objects.create(
                site=self.site,
                post=self.lamp,
                origin=Mention.Origin.MASTODON,
                kind=Mention.Kind.LIKE if number % 3 else Mention.Kind.REPOST,
                status=Mention.Status.SHOWN,
                source=f"{shared.source}/people#{number}",
                host=server,
                person=f"@{number}@{server}",
                published_at=now,
            )

    def shoot(self, page: BrowserPage, name: str, clip: FloatRect | None = None) -> None:
        for scheme in ("light", "dark"):
            page.emulate_media(color_scheme=scheme, reduced_motion="reduce")
            page.evaluate(PICTURES_LOADED)
            image = Pillow.open(io.BytesIO(page.screenshot(animations="disabled", clip=clip)))
            image = image.convert("RGB")
            image.save(SHOTS / f"{name}-{scheme}.webp", quality=86, method=6)

            for width in SMALLER.get(name, ()):
                size = (width, round(image.height * width / image.width))
                small = image.resize(size, Pillow.Resampling.LANCZOS)
                small.save(SHOTS / f"{name}-{scheme}-{width}.webp", quality=86, method=6)

    def blog(self, path: str = "/", slug: str = "tide") -> str:
        port = urlsplit(self.live_server_url).port
        return f"http://{slug}.localhost:{port}{path}"

    def studio(self, viewport: ViewportSize) -> BrowserPage:
        page = self.new_page(viewport=viewport, device_scale_factor=2)
        name = settings.SESSION_COOKIE_NAME
        self.sign_in(self.robin)
        value = self.client.cookies[name].value
        page.context.add_cookies([{"name": name, "value": value, "url": self.live_server_url}])
        return page

    def blocks(self) -> dict[str, dict[str, Any]]:
        """One of each block. Everything of another site lies here already, so nothing loads."""

        def points(tag: str, *lines: str) -> dict[str, Any]:
            items = [node("listitem", text(line), value=n) for n, line in enumerate(lines, 1)]
            return node("list", *items, tag=tag, listType="number" if tag == "ol" else "bullet")

        code = (
            "def next_ferry(now):",
            "    for departure in TIMETABLE:",
            "        if departure > now:",
            "            return departure",
        )
        lines = [text(code[0])]
        for line in code[1:]:
            lines += [{"type": "linebreak"}, text(line)]
        mermaid = (
            "flowchart LR\n    A[Bell] --> B{Fog?}\n    B -->|No| C[Ferry]\n    B -->|Yes| D[Tea]"
        )
        html = (
            "<style>\n  progress { width: 100%; accent-color: teal }\n</style>\n"
            "<p>Money for the new bell: 340 of 500 euros</p>\n"
            '<progress value="340" max="500"></progress>'
        )
        return {
            "image": {
                "type": "image",
                "image": self.pictures[lighthouse].pk,
                "caption": "The lamp, an hour after sunset",
            },
            "gallery": {
                "type": "gallery",
                "images": [{"image": self.pictures[art].pk} for art in (rope, boats, huts)],
                "caption": "A morning at the harbour",
            },
            "embed": {
                "type": "embed",
                "url": "https://video.example/w/mLbXjpfSQ1qS1p8HgkV1hB",
                "platform": "peertube",
                "title": "The ferry in a north-easter",
                "image": self.pictures[boats].pk,
            },
            "social-post": {
                "type": "social-post",
                "url": "https://social.example/@ida/1",
                "provider": "mastodon",
                "name": "Ida Brandt",
                "handle": "@ida@social.example",
                "published": "2026-11-08T17:40:00Z",
                "parts": [
                    {"text": "Low water at five, and the whole harbour smells of tea. ", "url": ""},
                    {"text": "#LowTide", "url": "https://social.example/tags/LowTide"},
                ],
                "avatar": self.pictures[buoy].pk,
                "images": [{"image": self.pictures[mudflat].pk}],
            },
            "link-card": {
                "type": "bookmark",
                "url": "https://tides.example/harbour",
                "title": "Tide tables for the harbour",
                "description": "High and low water for every day of the year.",
                "site": "Tides and Winds",
                "image": self.pictures[mudflat].pk,
            },
            "quote": node(
                "quote-container",
                paragraph("The sea does not wait, but it does come back."),
                node("quote-source", text("Ida Brandt, keeper of the lamp")),
            ),
            "info-box": node(
                "infobox",
                node("paragraph", text("Going there", 1)),
                paragraph("Sundays from two to five, from Easter until October. Bring a jacket."),
            ),
            "list": points("ul", "A torch", "Good shoes", "Something warm to drink"),
            "numbered-list": points(
                "ol", "Ring the bell twice.", "Wait on the left.", "Pay on the boat."
            ),
            "table": table(
                [
                    cell("Tide", header=ROW),
                    cell("Time", header=ROW),
                    cell("Metres", header=ROW, align="right"),
                ],
                [cell("High"), cell("06:12"), cell("3.4", align="right")],
                [cell("Low"), cell("12:25"), cell("0.6", align="right")],
            ),
            "code": node("code", *lines, language="python"),
            "diagram": {"type": "diagram", "code": mermaid, "caption": "How the ferry decides"},
            "html": {"type": "html", "html": html, "images": [], "size": "regular"},
            "series": {"type": "series"},
            "divider": {"type": "horizontalrule"},
        }

    def test_blocks(self):
        """Each block in the editor with its bar, for docs/guide/blocks.md and embeds.md."""

        series = Series.objects.create(site=self.site, name="Harbour history", slug="history")
        for days, title in ((30, "The bell on the post"), (29, "A horse called Anchor")):
            self.write(title, days, paragraph("Long ago."), series=series)

        page = self.studio(ViewportSize(width=1200, height=1400))
        for name, block in self.blocks().items():
            with self.subTest(block=name):
                # Short enough to end beside the bar of the block.
                around = (paragraph("The lamp still works."), paragraph("It shines until dawn."))
                post = make_entry(
                    Post,
                    site=self.site,
                    author=self.robin,
                    draft__title="A walk to the lamp",
                    draft__content=document(around[0], block, around[1]),
                    draft__series=series if name == "series" else None,
                )
                page.goto(f"{self.live_server_url}/studio/sites/tide/posts/{post.pk}/")

                shown = page.locator("#text > :nth-child(2)")
                expect(shown).to_be_visible()
                # A selected divider looks like an empty field.
                if name != "divider":
                    shown.click(position={"x": 12, "y": 12})
                # The server draws diagrams and renders HTML, and the block grows with the result.
                page.wait_for_load_state("networkidle")
                self.shoot(page, f"block-{name}", self.surroundings(page))

    def test_slash_menu(self):
        """The whole menu, which docs/guide/writing.md shows above its table."""

        post = make_entry(
            Post,
            site=self.site,
            author=self.robin,
            draft__title="A walk to the lamp",
            draft__content=document(paragraph("The lamp still works."), node("paragraph")),
        )
        page = self.studio(ViewportSize(width=1200, height=1400))
        page.goto(f"{self.live_server_url}/studio/sites/tide/posts/{post.pk}/")

        page.locator("#text p").last.click()
        page.keyboard.type("/")
        menu = page.get_by_role("listbox", name="Insert a block")
        expect(menu).to_be_visible()

        line, listed = page.locator("#text p").first.bounding_box(), menu.bounding_box()
        assert line and listed
        top, bottom = line["y"] - 16, listed["y"] + listed["height"] + 24
        clip = FloatRect(x=line["x"] - 32, y=top, width=line["width"] + 64, height=bottom - top)
        self.shoot(page, "slash-menu", clip)

    def test_format_bar(self):
        """The bar above selected words, which docs/guide/writing.md shows above its table."""

        words = "It turns once every nine seconds, and you can see it from the pier."
        post = make_entry(
            Post,
            site=self.site,
            author=self.robin,
            draft__title="A walk to the lamp",
            draft__content=document(
                paragraph("The lamp still works."),
                paragraph(words),
                paragraph("It shines until dawn."),
            ),
        )
        page = self.studio(ViewportSize(width=1200, height=1400))
        page.goto(f"{self.live_server_url}/studio/sites/tide/posts/{post.pk}/")

        # Far enough to the right that the bar leaves the line above readable.
        page.get_by_text(words).dblclick(position={"x": 405, "y": 12})
        for _ in " it from":
            page.keyboard.press("Shift+ArrowRight")
        expect(page.get_by_role("button", name="Bold")).to_be_visible()
        self.shoot(page, "format-bar", self.surroundings(page))

    def test_images(self):
        """The media page, an image and its large view, as docs/guide/images.md shows them."""

        for name, arts in (("Harbour", (boats, buoy, rope)), ("Town", (huts, kettle))):
            folder = Folder.objects.create(site=self.site, name=name)
            pictures = [self.pictures[art].pk for art in arts]
            Image.objects.filter(pk__in=pictures).update(folder=folder)
        Image.objects.filter(pk=self.pictures[lighthouse].pk).update(credit="Ida Brandt")

        page = self.studio(DESK)
        page.goto(f"{self.live_server_url}/studio/sites/tide/media/")
        self.shoot(page, "media")

        # High enough for all places that use the image.
        page.set_viewport_size(ViewportSize(width=1200, height=800))
        page.locator(f"#image-{self.pictures[lighthouse].pk} a").click()
        expect(page.locator("#image").get_by_label("Description")).to_be_visible()
        self.shoot(page, "image-dialog")

        Image.objects.filter(pk=self.pictures[huts].pk).update(alt="")
        block = {"type": "image", "image": self.pictures[huts].pk}
        post = make_entry(
            Post,
            site=self.site,
            author=self.robin,
            draft__title="A walk to the lamp",
            draft__content=document(
                paragraph("The lamp still works."), block, paragraph("It shines until dawn.")
            ),
        )
        page.set_viewport_size(ViewportSize(width=1200, height=1400))
        page.goto(f"{self.live_server_url}/studio/sites/tide/posts/{post.pk}/")
        expect(page.get_by_role("button", name="Alt text missing")).to_be_visible()
        self.shoot(page, "alt-text-missing", self.surroundings(page))

        page.set_viewport_size(DESK)
        page.goto(self.blog())
        page.get_by_role("link", name="Three from the pier").first.click()
        page.locator(".h-entry img").nth(1).click()
        expect(page.locator("dialog.lightbox")).to_be_visible()
        self.shoot(page, "large-view")

    def test_waiting_frame(self):
        """A frame that no reader has loaded yet, which docs/guide/embeds.md shows."""

        frame = {
            "type": "embed",
            "platform": "frame",
            "url": "https://maps.example/embed/harbour",
            "title": "The harbour and its three piers",
            "height": 320,
        }
        lines = [paragraph("The lamp still works."), paragraph("It shines until dawn.")]
        post = self.write("A walk to the lamp", 0, lines[0], frame, lines[1])
        page = self.new_page(viewport=DESK, device_scale_factor=2)
        page.goto(self.blog(f"/{post.address}/"))
        expect(page.locator(".video.frame").get_by_role("button")).to_be_visible()

        first, last = (page.get_by_text(words) for words in ("The lamp still", "It shines until"))
        first.scroll_into_view_if_needed()
        start, end = first.bounding_box(), last.bounding_box()
        assert start and end
        top, bottom = start["y"] - 16, end["y"] + end["height"] + 16
        clip = FloatRect(x=start["x"] - 32, y=top, width=start["width"] + 64, height=bottom - top)
        self.shoot(page, "waiting-frame", clip)

    def test_organising(self):
        """A tag, a series and the archive, as docs/guide/organising.md shows them."""

        about = document(paragraph("On foot around the harbour, mostly at low tide."))
        Tag.objects.filter(site=self.site, name="Walks").update(description=about)
        series = Series.objects.create(
            site=self.site,
            name="Harbour history",
            slug="history",
            description=document(paragraph("How a bell on a post became a ferry.")),
        )
        titles = ("The bell on the post", "A horse called Anchor", "The first engine")
        for days, title in zip((33, 30, 26), titles, strict=True):
            self.write(title, days, paragraph("Long ago."), series=series)

        page = self.studio(ViewportSize(width=1200, height=860))
        page.goto(f"{self.live_server_url}/studio/sites/tide/series/{series.pk}/")
        expect(page.get_by_role("heading", name="Posts of the series")).to_be_visible()
        page.evaluate(REAL_ADDRESSES)
        self.shoot(page, "series")

        blog = self.new_page(viewport=DESK, device_scale_factor=2)
        blog.goto(self.blog("/tag/walks/"))
        self.shoot(blog, "tag")
        blog.goto(self.blog("/archive/"))
        self.shoot(blog, "archive")

    def test_settings(self):
        """The settings of a blog, as docs/guide/look.md shows them."""

        pages = {
            title: make_entry(
                Page,
                site=self.site,
                author=self.robin,
                draft__title=title,
                draft__content=document(paragraph("Written in the harbour.")),
                draft__revision=1,
            )
            for title in ("About", "Imprint")
        }
        for each in pages.values():
            each.publish()
        Link.objects.create(site=self.site, place="menu", position=3, page=pages["About"])
        Link.objects.create(site=self.site, place="footer", page=pages["Imprint"])
        social = (("mastodon", "https://social.example/@robin"), ("feed", "/feed.xml"))
        for position, (service, url) in enumerate(social):
            Link.objects.create(
                site=self.site, place="social", position=position, service=service, url=url
            )

        page = self.studio(DESK)
        shown = (("site", 920), ("look", 880), ("menu", 960), ("card", 900))
        for name, height in shown:
            with self.subTest(page=name):
                page.set_viewport_size(ViewportSize(width=1200, height=height))
                page.goto(f"{self.live_server_url}{reverse(f'{name}_settings', args=['tide'])}")
                # The server draws the card and links the preview after the page.
                page.wait_for_load_state("networkidle")
                self.shoot(page, f"settings-{name}")

    def test_mastodon(self):
        """The studio with a connected account, as docs/guide/reactions.md shows it."""

        server = "social.example"
        MastodonAccount.objects.create(
            site=self.site, server=server, username="tide", url=f"https://{server}/@tide"
        )
        # The server would be asked otherwise.
        self.enterContext(mock.patch.object(connections, "allows_credit", return_value=False))
        self.add_waiting_reactions(server)
        page = self.studio(ViewportSize(width=1200, height=800))

        page.goto(f"{self.live_server_url}{reverse('mastodon_settings', args=['tide'])}")
        page.wait_for_load_state("networkidle")
        page.evaluate(REAL_ADDRESSES)
        self.shoot(page, "mastodon-settings")

        page.goto(f"{self.live_server_url}{reverse('mentions', args=['tide'])}")
        expect(page.get_by_text("Nine seconds!")).to_be_visible()
        self.shoot(page, "reactions-waiting")

        page.get_by_role("button", name="Answer", exact=True).first.click()
        page.get_by_role("textbox", name="Answer @").fill(
            "Thank you, we will put that on the sign."
        )
        page.wait_for_load_state("networkidle")
        self.shoot(page, "reactions-answer")

        page.set_viewport_size(ViewportSize(width=1200, height=1400))
        page.goto(f"{self.live_server_url}/studio/sites/tide/posts/{self.waiting.pk}/")
        page.get_by_role("banner").get_by_role("button", name="Details").click()
        section = page.get_by_role("region", name="Mastodon")
        expect(section.get_by_text("/ 500")).to_be_visible()
        page.evaluate(REAL_ADDRESSES)
        # The bar with the buttons covers the end of the panel.
        section.evaluate("(section) => section.scrollIntoView({ block: 'center' })")
        area = section.bounding_box()
        assert area
        clip = FloatRect(
            x=area["x"] - 20, y=area["y"], width=area["width"] + 40, height=area["height"] + 16
        )
        self.shoot(page, "mastodon-details", clip)

    def test_team(self):
        """The team, a profile and an author on the blog, for docs/guide/team.md."""

        people = (
            ("ida", "Ida Brandt", Membership.Role.EDITOR),
            ("mateo", "Mateo Ruiz", Membership.Role.AUTHOR),
            ("noor", "Noor Haddad", Membership.Role.CONTRIBUTOR),
        )
        for username, name, role in people:
            user = User.objects.create(username=username, name=name)
            Membership.objects.create(user=user, site=self.site, role=role)
        invite(
            site=self.site,
            role=Membership.Role.AUTHOR,
            invited_by=self.robin,
            note="Jonas, for the harbour photos",
        )
        self.introduce_robin()
        page = self.studio(ViewportSize(width=1200, height=800))

        page.goto(f"{self.live_server_url}{reverse('team', args=['tide'])}")
        expect(page.get_by_text("Jonas, for the harbour photos")).to_be_visible()
        self.shoot(page, "team")

        page.set_viewport_size(ViewportSize(width=1200, height=1800))
        page.goto(f"{self.live_server_url}{reverse('profile')}")
        expect(page.get_by_role("heading", name="Verified links on Mastodon")).to_be_visible()
        page.evaluate(REAL_ADDRESSES)
        photo = page.get_by_role("region", name="Your photo")
        about = page.get_by_role("button", name="Save", exact=True)
        self.shoot(page, "profile", self.between(photo, about))
        links = page.get_by_role("region", name="Your links")
        last = page.get_by_role("link", name="Open your profile on Mastodon")
        self.shoot(page, "profile-mastodon", self.between(links, last))

        blog = self.new_page(viewport=HALF, device_scale_factor=3)
        blog.goto(self.blog())
        blog.get_by_role("link", name="The lamp room is open on Sundays").first.click()
        author = blog.get_by_role("complementary", name="Author")
        author.evaluate("(aside) => aside.scrollIntoView({ block: 'center' })")
        self.shoot(blog, "author")

    def test_administration(self):
        """The pages of superadmins, for docs/operate/administration.md."""

        now = timezone.now()
        other = self.make_site("Night Trains", "trains")
        people = (
            ("ida", "Ida Brandt", {"is_superuser": True}, {self.site: "admin", other: "editor"}),
            ("mateo", "Mateo Ruiz", {}, {self.site: "author"}),
            ("noor", "Noor Haddad", {"is_active": False}, {other: "contributor"}),
            ("sam", "Sam Okafor", {}, {other: "admin"}),
        )
        for days, (username, name, fields, roles) in enumerate(people, start=1):
            last = now - timedelta(days=days, hours=days * 3)
            user = User.objects.create(username=username, name=name, last_login=last, **fields)
            for site, role in roles.items():
                Membership.objects.create(user=user, site=site, role=role)
        # Before studio() signs them in.
        self.robin.is_superuser = True
        self.robin.save(update_fields=["is_superuser"])
        ScheduledTask.objects.update(last_run_at=now - timedelta(minutes=1))
        self.add_failures()
        # High enough for the end of the sidebar, where these pages are.
        page = self.studio(ViewportSize(width=1200, height=920))

        # The sidebar shows the blog used last.
        page.goto(f"{self.live_server_url}/studio/sites/tide/")
        page.goto(f"{self.live_server_url}{reverse('accounts')}")
        # The last row, so the panel covers no other.
        page.get_by_role("button", name="Change the account of Sam Okafor").click()
        expect(page.get_by_role("button", name="Make a superadmin")).to_be_visible()
        self.shoot(page, "accounts")

        page.goto(f"{self.live_server_url}{reverse('background_tasks')}")
        page.get_by_role("button", name="Change the times of “Back up the database”").click()
        expect(page.get_by_role("button", name="Save the times")).to_be_visible()
        self.shoot(page, "regular-tasks")

        page.set_viewport_size(ViewportSize(width=1200, height=480))
        page.goto(f"{self.live_server_url}{reverse('task_failures')}")
        expect(page.get_by_text("No space left on device").first).to_be_visible()
        self.shoot(page, "failures")

    def add_failures(self) -> None:
        full = "pg_dump: error: could not write to file: No space left on device"
        failures = (
            (backups.write_backup, backups.BackupError, full),
            (collect_reactions, StaleTaskError, "RUNNING for more than 60 minutes"),
        )
        for days, (task, error, reason) in enumerate(failures, start=1):
            path = f"{error.__module__}.{error.__name__}"
            DBTaskResult.objects.create(
                task_path=task.module_path,
                args_kwargs={"args": [], "kwargs": {}},
                backend_name="default",
                status=TaskResultStatus.FAILED,
                run_after=timezone.now(),
                finished_at=timezone.now() - timedelta(days=days),
                exception_class_path=path,
                traceback=f"{path}: {reason}",
            )

    def introduce_robin(self) -> None:
        Site.objects.filter(pk=self.site.pk).update(shows_authors=True)
        User.objects.filter(pk=self.robin.pk).update(
            slug="robin-vale", bio="Walks the coast and repairs old boats."
        )
        links = (("https://social.example/@robin", "mastodon"), ("https://vale.example", "website"))
        for position, (url, service) in enumerate(links):
            ProfileLink.objects.create(user=self.robin, url=url, service=service, position=position)
        with self.pictures[island].file.open() as file:
            change_photo(self.robin, ContentFile(site_icon.square(file.read())))

    def between(self, first: Locator, last: Locator) -> FloatRect:
        """The part of a narrow page from one element to another, with some room around it."""

        start, end = first.bounding_box(), last.bounding_box()
        assert start and end
        top = start["y"] - 16
        return FloatRect(
            x=start["x"] - 32,
            y=top,
            width=start["width"] + 64,
            height=end["y"] + end["height"] + 24 - top,
        )

    def test_access(self):
        """Who can read a post or a blog, for docs/guide/access.md."""

        page = self.studio(ViewportSize(width=1200, height=1500))
        page.goto(f"{self.live_server_url}/studio/sites/tide/posts/{self.waiting.pk}/")
        page.get_by_role("banner").get_by_role("button", name="Details").click()
        page.get_by_text("Visibility & password").click()
        page.get_by_label("Who can read the post").select_option("unlisted")
        part = page.locator("details", has=page.get_by_label("Who can read the post")).last
        expect(part.get_by_role("textbox", name="Password")).to_be_visible()
        page.wait_for_load_state("networkidle")
        part.evaluate("(details) => details.scrollIntoView({ block: 'center' })")
        area = part.bounding_box()
        assert area
        clip = FloatRect(
            x=area["x"] - 20, y=area["y"], width=area["width"] + 40, height=area["height"] + 16
        )
        self.shoot(page, "visibility", clip)

        page.set_viewport_size(ViewportSize(width=1200, height=800))
        for name, route in (("password", "access_settings"), ("ai-bots", "ai_settings")):
            page.goto(f"{self.live_server_url}{reverse(route, args=['tide'])}")
            page.wait_for_load_state("networkidle")
            self.shoot(page, f"settings-{name}")

        # For docs/reference/ai-bots.md, with the choice that only this one offers.
        Site.objects.filter(pk=self.site.pk).update(ai_bots=Site.AIBots.BLOCK)
        page.reload()
        expect(page.get_by_label("Let AI assistants read a page")).to_be_visible()
        self.shoot(page, "settings-ai-bots-block")

        Site.objects.filter(pk=self.site.pk).update(password=make_password("harbour"))
        blog = self.new_page(viewport=HALF, device_scale_factor=3)
        blog.goto(self.blog())
        expect(blog.get_by_role("heading", name="This blog needs a password")).to_be_visible()
        self.shoot(blog, "password-form")

    def add_waiting_reactions(self, server: str) -> None:
        now = timezone.now()
        replies = (
            ("Mateo Ruiz", "mateo", "Nine seconds! I have counted eight for thirty years."),
            ("Ida Brandt", "ida", "Tell them to bring good shoes. The stairs are steep."),
        )
        for number, (name, person, words) in enumerate(replies, start=1):
            Mention.objects.create(
                site=self.site,
                post=self.lamp,
                origin=Mention.Origin.MASTODON,
                kind=Mention.Kind.REPLY,
                status=Mention.Status.WAITING,
                source=status_source(server, str(number)),
                url=f"https://{server}/@{person}/{number}",
                host=server,
                person=f"@{person}@{server}",
                author_name=name,
                text=words,
                published_at=now,
            )
        Mention.objects.create(
            site=self.site,
            post=self.lamp,
            origin=Mention.Origin.WEBMENTION,
            status=Mention.Status.WAITING,
            source="https://lights.example/north/",
            url="https://lights.example/north/",
            host="lights.example",
            author_name="Noor Haddad",
            title="Every lighthouse that lets you in",
            published_at=now,
        )

    def surroundings(self, page: BrowserPage) -> FloatRect:
        """The middle block of a text with the lines above and below it."""

        first, block, last = (
            page.locator(f"#text > :nth-child({number})").bounding_box() for number in (1, 2, 3)
        )
        assert first and block and last
        top, bottom = first["y"] - 16, last["y"] + last["height"] + 16
        return FloatRect(x=block["x"] - 32, y=top, width=block["width"] + 64, height=bottom - top)

    def test_studio(self):
        page = self.studio(WIDE)
        page.goto(f"{self.live_server_url}/studio/sites/tide/posts/")

        page.set_viewport_size(DESK)
        page.get_by_role("button", name="More kinds of posts").click()
        expect(page.locator("#kinds")).to_be_visible()
        # The head of the list beside the sidebar, or the menu would be too small to read.
        area = page.locator("#content").bounding_box()
        assert area
        self.shoot(page, "kinds", FloatRect(x=area["x"], y=48, width=area["width"], height=300))
        page.keyboard.press("Escape")

        self.rewrite_lamp()
        page.goto(f"{self.live_server_url}/studio/sites/tide/posts/{self.lamp.pk}/versions/")
        page.get_by_role("navigation", name="All versions").get_by_role("link").first.click()
        page.locator("a[href*='compare=before']").click()
        page.wait_for_url("**compare=before*")
        self.shoot(page, "versions")
        page.set_viewport_size(WIDE)

        page.goto(f"{self.live_server_url}/studio/sites/tide/posts/{self.waiting.pk}/")
        page.get_by_role("banner").get_by_role("button", name="Details").click()
        page.locator("#text p").last.click()
        page.keyboard.type("/")
        expect(page.get_by_role("listbox", name="Insert a block")).to_be_visible()
        self.shoot(page, "editor")

    def test_blogs(self):
        """Three blogs of one installation."""

        self.fill_blogs()
        reader = self.new_page(viewport=CARD, device_scale_factor=2)
        for slug in ("robin", "yard", "tide"):
            reader.goto(self.blog(slug=slug))
            self.shoot(reader, f"blog-{slug}")

    def test_blog(self):
        self.add_reactions()
        page = self.new_page(viewport=HALF, device_scale_factor=3)
        page.goto(self.blog())
        self.shoot(page, "blog")
        page.get_by_role("link", name="The lamp room is open on Sundays").first.click()
        reactions = page.get_by_role("region", name="Reactions")
        reactions.evaluate("(section) => section.scrollIntoView({ block: 'center' })")
        self.shoot(page, "reactions")

        phone = self.new_page(viewport=PHONE, device_scale_factor=2)
        phone.goto(self.blog())
        self.shoot(phone, "phone-blog")
        phone.goto(self.blog("/photos/"))
        self.shoot(phone, "phone-photos")
        phone.goto(self.blog())
        phone.get_by_role("link", name="The lamp room is open on Sundays").first.click()
        self.shoot(phone, "phone-post")

        for theme in ("microblog", "plain"):
            Site.objects.filter(pk=self.site.pk).update(theme=theme)
            page.goto(self.blog())
            self.shoot(page, theme)

        # A blog with this theme is mostly about photos.
        Post.objects.filter(site=self.site).exclude(kind=Post.Kind.PHOTO).delete()
        Site.objects.filter(pk=self.site.pk).update(theme="photos")
        page.goto(self.blog())
        self.shoot(page, "photos-theme")

    def test_first_theme(self):
        """The theme that the guide for authors of themes builds."""

        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        with override_settings(THEMES_ROOT=Path(directory.name) / "themes"):
            uploaded = theme_uploads.store(self.site, zipped(first_theme()))
            Site.objects.filter(pk=self.site.pk).update(theme=uploaded.name)
            page = self.new_page(viewport=HALF, device_scale_factor=2)
            page.goto(self.blog())
            self.shoot(page, "first-theme")
