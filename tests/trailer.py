# SPDX-License-Identifier: AGPL-3.0-or-later
"""Records the trailer of the product site from a demo blog. Run with `mise run trailer`.

It needs ffmpeg. A browser shows each step, and ffmpeg joins the pictures to
docs/assets/trailer.mp4. site-theme/home.html names the length, which the command prints.
"""

import io
import shutil
import subprocess
from base64 import b64encode
from dataclasses import dataclass
from datetime import timedelta
from functools import cache
from typing import Any
from unittest import mock

from PIL import Image as Pillow
from PIL import ImageDraw
from playwright.sync_api import Locator, ViewportSize, expect
from playwright.sync_api import Page as BrowserPage

from chapisho import connections
from chapisho.models import Mention, Post

# The module, since an imported class would belong to the tests of this file.
from tests import screenshots
from tests.entries import make_entry
from tests.test_content import document, node

ASSETS = screenshots.SHOTS.parent
VIDEO = ASSETS / "trailer.mp4"
FONT = ASSETS / "fonts" / "ibm-plex-sans-latin-wght-normal.woff2"

# The trailer is 4:5, which fills most of a phone.
WIDTH, HEIGHT = 1080, 1350
RATE = 30
MARGIN = 60
CAPTION = 170
CAPTIONS = {"replies": "Replies from Mastodon", "blogs": "All from one installation"}

DESK = ViewportSize(width=680, height=870)
READER = ViewportSize(width=550, height=704)
PHONE = ViewportSize(width=390, height=800)
BLOGS = (
    ("robin", "Robin Vale", "robinvale.example"),
    ("yard", "Vale Boatyard", "boatyard.example"),
    ("tide", "Low Tide", "lowtide.example"),
)

# The colors and inks of the landing page.
BACKDROP = """
body { width: 1080px; height: 1350px; position: relative; overflow: hidden;
  color: #fff; background: #c6005c; }
i { position: absolute; border-radius: 50%; }
i:nth-of-type(1) { width: 560px; height: 560px; right: -200px; top: -180px; background: #f2643d; }
i:nth-of-type(2) { width: 620px; height: 620px; left: -260px; bottom: -260px;
  background: #7c8fe0; mix-blend-mode: multiply; }
i:nth-of-type(3) { inset: 0; border-radius: 0; background: #ffd166; opacity: 0.75;
  mask: radial-gradient(circle, #000 0 3px, transparent 3.5px) 0 0 / 18px 18px,
    linear-gradient(200deg, #000, transparent 45%);
  mask-composite: intersect; }
h1 { height: 170px; display: grid; place-items: center; position: relative;
  font-size: 58px; line-height: 1; letter-spacing: -0.025em; }
div { position: absolute; top: 50%; left: 84px; translate: 0 -50%; font-size: 46px; }
div b { font-size: 132px; letter-spacing: -0.025em; line-height: 1.04; }
div s { display: inline-block; width: 32px; height: 32px; margin-left: 13px; border-radius: 50%;
  background: #fff; box-shadow: 0 0 0 13px #ffffff40; }
p { margin-top: 44px; line-height: 1.35; }
p + p { margin-top: 12px; font-weight: 700; }
"""
END = "<div><b>chapisho<s></s></b><p>Open source, on your own server.</p><p>chapisho.org</p></div>"

# The space around the window holds its shadow.
WINDOW = """
body { padding: 60px; }
section { width: 580px; border-radius: 18px; overflow: hidden; background: #e4e4e7;
  box-shadow: 0 0 0 2px #18181b26, 0 18px 48px #0009; }
header { height: 58px; display: flex; gap: 9px; align-items: center; padding: 0 18px; }
i { width: 14px; height: 14px; border-radius: 50%; background: #a1a1aa; }
b { flex: 1; margin-left: 10px; padding: 6px 16px; border-radius: 99px; background: #fff;
  color: #18181b; font-size: 23px; font-weight: 600; line-height: 1.2; }
img { display: block; width: 100%; }
"""


@dataclass
class Frame:
    scene: str
    picture: bytes
    viewport: ViewportSize
    seconds: float
    tap: tuple[float, float] | None
    # A blog in the window of a browser, which lies over the picture.
    window: Pillow.Image | None


def data_url(kind: str, content: bytes) -> str:
    return f"data:{kind};base64,{b64encode(content).decode()}"


@cache
def rounded(size: tuple[int, int], radius: int) -> Pillow.Image:
    """A mask with round corners, drawn larger so that they become smooth."""

    mask = Pillow.new("L", (size[0] * 2, size[1] * 2), 0)
    box = (0, 0, size[0] * 2 - 1, size[1] * 2 - 1)
    ImageDraw.Draw(mask).rounded_rectangle(box, radius * 2, fill=255)
    return mask.resize(size)


def with_tap(image: Pillow.Image, place: tuple[float, float], progress: float) -> Pillow.Image:
    """The finger on a button. It appears, and gets smaller when it presses."""

    image = image.copy()
    x, y = place
    radius = 26 if progress < 0.75 else 20
    strength = min(1, progress * 4)
    ImageDraw.Draw(image, "RGBA").ellipse(
        (x - radius, y - radius, x + radius, y + radius),
        fill=(24, 24, 27, int(110 * strength)),
        outline=(255, 255, 255, int(255 * strength)),
        width=4,
    )
    return image


def with_window(image: Pillow.Image, window: Pillow.Image, progress: float = 1) -> Pillow.Image:
    """The window in the lower right corner. It comes in from below."""

    image = image.copy()
    hidden = (1 - progress) ** 3 * window.height
    place = (WIDTH - window.width + 30, round(HEIGHT - window.height + 30 + hidden))
    image.paste(window, place, window)
    return image


class Film:
    """Sends the pictures to ffmpeg."""

    def __init__(self) -> None:
        source = f"-f rawvideo -pix_fmt rgb24 -s {WIDTH}x{HEIGHT} -r {RATE} -i -"
        # Git keeps every version of the file, so it should be small.
        quality = "-preset veryslow -tune animation -crf 28"
        target = f"-c:v libx264 {quality} -pix_fmt yuv420p -movflags +faststart"
        command = ["ffmpeg", "-y", "-loglevel", "error", *source.split(), *target.split(), VIDEO]
        self.process = subprocess.Popen(command, stdin=subprocess.PIPE)
        self.count = 0
        self.due = 0.0
        self.last: Pillow.Image | None = None

    def add(self, image: Pillow.Image) -> None:
        assert self.process.stdin
        self.process.stdin.write(image.tobytes())
        self.count += 1
        self.last = image

    def fade_to(self, image: Pillow.Image) -> None:
        if start := self.last:
            for step in range(1, 9):
                self.add(Pillow.blend(start, image, step / 9))

    def hold(
        self, image: Pillow.Image, seconds: float, tap: tuple[float, float] | None = None
    ) -> None:
        # What rounding leaves over counts for the next picture.
        self.due += seconds * RATE
        count = int(self.due)
        self.due -= count

        for step in range(count):
            self.add(with_tap(image, tap, step / count) if tap else image)
        self.last = image

    def close(self) -> None:
        self.process.communicate()
        assert self.process.returncode == 0, "ffmpeg failed"


class Trailer(screenshots.Screenshots):
    def setUp(self):
        assert shutil.which("ffmpeg"), "The trailer needs ffmpeg."
        super().setUp()

        # The form for replies asks no other server.
        self.enterContext(mock.patch.object(connections, "allows_credit", return_value=False))
        self.frames: list[Frame] = []
        self.scene = ""
        self.window: Pillow.Image | None = None

    def test_trailer(self):
        self.add_replies()
        post = make_entry(
            Post,
            site=self.site,
            author=self.robin,
            draft__title="",
            draft__content=document(node("paragraph")),
        )
        studio = self.studio(DESK)
        reader = self.view(READER)

        self.write_post(studio, post)
        self.publish_post(studio, post)
        self.read_post(reader, post)
        self.show_replies(reader)
        self.switch_blogs(studio)

        self.join()

    def add_replies(self) -> None:
        """More replies, so that the page is long enough to scroll to them."""

        self.add_reactions()
        reply = Mention.objects.get(author_name="Mateo Ruiz")
        for name, person, words in (
            ("Nora Lindt", "nora", "My grandfather painted that handrail. Twice."),
            ("Tom Okafor", "tom", "We are coming on Sunday, with good shoes."),
        ):
            reply.pk = None
            reply.source += person
            reply.author_name, reply.text = name, words
            reply.person = f"@{person}@social.example"
            reply.author_url = f"https://social.example/@{person}"
            reply.published_at += timedelta(minutes=40)
            reply.save()

    # What the trailer shows.

    def write_post(self, page: BrowserPage, post: Post) -> None:
        self.scene = "write"
        page.goto(f"{self.live_server_url}/studio/sites/tide/posts/{post.pk}/")
        self.settle(page)
        page.locator("[data-title]").first.click()
        page.keyboard.type("Hello, harbour")
        page.locator("#text p").last.click()

        # The first picture already shows some words.
        page.keyboard.type("The first ligh")
        for letter in "t of the year, seen from the pier.":
            page.keyboard.type(letter)
            self.show(page, 0.045)
        self.show(page, 0.2)
        page.keyboard.press("Enter")
        self.show(page, 0.35)

        page.keyboard.type("/")
        expect(page.get_by_role("listbox", name="Insert a block")).to_be_visible()
        self.show(page, 1.3)
        page.keyboard.press("Enter")
        self.tap(page, page.locator("#text").get_by_role("button", name="From the media"), 0.7)
        picture = page.locator("dialog[open]").get_by_role("button", name="lighthouse")
        self.tap(page, picture, 1)

        expect(page.locator("dialog[open]")).to_have_count(0)
        expect(page.locator("#text img")).to_be_visible()
        # The tools of the image follow it.
        page.wait_for_timeout(1200)
        self.show(page, 1.4)

    def publish_post(self, page: BrowserPage, post: Post) -> None:
        self.scene = "publish"
        # The editor saves before it publishes.
        page.wait_for_timeout(2500)
        banner = page.get_by_role("banner")
        self.tap(page, banner.get_by_role("button", name="Publish"), 0.7)
        # The details slide in.
        page.wait_for_timeout(600)
        self.tap(page, page.get_by_role("button", name="Publish", exact=True).last, 1.1)

        expect(page.get_by_text("Published.", exact=True)).to_be_visible()
        page.wait_for_timeout(600)
        self.show(page, 0.9)
        post.refresh_from_db()

    def read_post(self, page: BrowserPage, post: Post) -> None:
        page.goto(self.blog(f"/{post.address}/"))
        self.show(page, 0.9)
        self.scroll(page, 220, 0.9)
        self.show(page, 0.8)

        self.scene = "home"
        page.goto(self.blog())
        self.show(page, 1)
        self.scroll(page, 420, 1.2)
        self.show(page, 1)

        self.scene = "phone"
        phone = self.view(PHONE)
        phone.goto(self.blog(f"/{post.address}/"))
        self.show(phone, 2.2)

    def show_replies(self, page: BrowserPage) -> None:
        self.scene = "replies"
        page.goto(self.blog(f"/{self.lamp.address}/"))
        reactions = page.get_by_role("region", name="Reactions")
        reactions.evaluate("(element) => element.scrollIntoView({block: 'start'})")
        self.show(page, 3.6)

    def switch_blogs(self, page: BrowserPage) -> None:
        """The studio stays, and each blog appears in a window of its own."""

        self.scene = "blogs"
        self.fill_blogs()
        reader = self.view(screenshots.CARD)
        switcher = page.locator("#site-switcher")
        page.goto(f"{self.live_server_url}/studio/sites/tide/")
        self.open_menu(page)
        self.tap(page, switcher, 0.8)

        for slug, name, address in BLOGS:
            page.wait_for_timeout(250)
            self.tap(page, page.locator("#sites").get_by_role("link", name=name), 0.8)
            page.wait_for_url(f"**/sites/{slug}/**")

            # A click closes the menu. Open again, it marks the blog, and the trailer stays calm.
            expect(switcher).not_to_be_visible()
            self.open_menu(page)
            switcher.click()
            page.wait_for_timeout(250)

            reader.goto(self.blog(slug=slug))
            self.settle(reader)
            self.window = self.draw_window(address, reader.screenshot(animations="disabled"))
            self.show(page, 2)

    # How it records.

    def view(self, viewport: ViewportSize) -> BrowserPage:
        return self.new_page(viewport=viewport, device_scale_factor=2, color_scheme="light")

    def settle(self, page: BrowserPage) -> None:
        page.wait_for_load_state("networkidle")
        page.evaluate(screenshots.PICTURES_LOADED)
        page.evaluate(screenshots.REAL_ADDRESSES)

    def open_menu(self, page: BrowserPage) -> None:
        self.settle(page)
        page.get_by_role("button", name="Menu", exact=True).click()
        expect(page.locator("#site-switcher")).to_be_visible()
        page.wait_for_timeout(350)

    def show(
        self, page: BrowserPage, seconds: float, tap: tuple[float, float] | None = None
    ) -> None:
        # Single letters and steps of scrolling follow each other without a request.
        if seconds > 0.1:
            self.settle(page)

        picture = page.screenshot(animations="disabled", caret="initial")
        viewport = page.viewport_size
        assert viewport
        self.frames.append(Frame(self.scene, picture, viewport, seconds, tap, self.window))

    def tap(self, page: BrowserPage, target: Locator, seconds: float) -> None:
        expect(target).to_be_visible()
        target.scroll_into_view_if_needed()
        self.settle(page)
        box = target.bounding_box()
        assert box
        center = (box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        self.show(page, seconds, center)
        target.click()

    def scroll(self, page: BrowserPage, distance: int, seconds: float) -> None:
        end = page.evaluate("document.documentElement.scrollHeight - innerHeight")
        distance = min(distance, end)
        # A few pixels look like a mistake.
        if distance < 40:
            return

        steps = int(seconds * RATE)
        for step in range(1, steps + 1):
            part = step / steps
            top = distance * part * part * (3 - 2 * part)
            page.evaluate("(top) => scrollTo({top, behavior: 'instant'})", top)
            self.show(page, 1 / RATE)

    # How it joins the pictures.

    def render(self, css: str, body: str, width: int, height: int) -> Pillow.Image:
        font = data_url("font/woff2", FONT.read_bytes())
        self.canvas.set_viewport_size({"width": width, "height": height})
        self.canvas.set_content(
            f"<!doctype html><style>@font-face {{ font-family: Plex; src: url({font});"
            " font-weight: 100 700; } * { box-sizing: border-box; margin: 0; }"
            f" body {{ font-family: Plex; }} {css}</style>{body}"
        )
        self.canvas.evaluate(screenshots.PICTURES_LOADED)
        return Pillow.open(io.BytesIO(self.canvas.screenshot(omit_background=True)))

    def draw_window(self, address: str, picture: bytes) -> Pillow.Image:
        header = f"<header><i></i><i></i><i></i><b>{address}</b></header>"
        body = f'<section>{header}<img src="{data_url("image/png", picture)}"></section>'
        height = 58 + 580 * screenshots.CARD["height"] // screenshots.CARD["width"]
        return self.render(WINDOW, body, 700, height + 120).convert("RGBA")

    def backdrop(self, body: str) -> Pillow.Image:
        return self.render(BACKDROP, f"<i></i><i></i><i></i>{body}", WIDTH, HEIGHT).convert("RGB")

    def compose(self, frame: Frame, backdrop: Pillow.Image) -> tuple[Pillow.Image, Any]:
        """The picture on its backdrop, and the place of the finger there."""

        top = CAPTION if frame.scene in CAPTIONS else MARGIN
        picture = Pillow.open(io.BytesIO(frame.picture)).convert("RGB")
        scale = min((WIDTH - 2 * MARGIN) / picture.width, (HEIGHT - MARGIN - top) / picture.height)
        size = (round(picture.width * scale), round(picture.height * scale))
        left = (WIDTH - size[0]) // 2

        image = backdrop.copy()
        on_phone = frame.scene == "phone"
        if on_phone:
            case = (left - 16, top - 16, left + size[0] + 16, top + size[1] + 16)
            ImageDraw.Draw(image).rounded_rectangle(case, 60, fill="#18181b")
        mask = rounded(size, 44 if on_phone else 22)
        image.paste(picture.resize(size, Pillow.Resampling.LANCZOS), (left, top), mask)

        tap = None
        if frame.tap:
            factor = size[0] / frame.viewport["width"]
            tap = (left + frame.tap[0] * factor, top + frame.tap[1] * factor)
        return image, tap

    def join(self) -> None:
        film = Film()
        scene, window, backdrop = None, None, None
        for frame in self.frames:
            if frame.scene != scene:
                caption = CAPTIONS.get(frame.scene, "")
                backdrop = self.backdrop(f"<h1>{caption}</h1>")
            assert backdrop
            image, tap = self.compose(frame, backdrop)
            if frame.scene != scene:
                film.fade_to(image)
                scene = frame.scene

            if frame.window:
                if frame.window is not window:
                    below = with_window(image, window) if window else image
                    for step in range(1, 13):
                        film.add(with_window(below, frame.window, step / 12))
                window = frame.window
                image = with_window(image, window)
            film.hold(image, frame.seconds, tap)

        end = self.backdrop(END)
        film.fade_to(end)
        film.hold(end, 3.4)
        film.close()
        print(f"{VIDEO.name}: {film.count / RATE:.0f} seconds, {VIDEO.stat().st_size // 1024} KB")
