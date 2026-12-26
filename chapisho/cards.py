# SPDX-License-Identifier: AGPL-3.0-or-later
"""The image that other sites show with a link: a crop of an image, or a drawn card.

A card has the title on a pattern. The pattern comes from a seed, so every entry has its own.
"""

import colorsys
import hashlib
import io
import json
import math
import random
import re
import unicodedata
from collections.abc import Callable, Iterator, Sequence
from dataclasses import astuple, dataclass
from datetime import datetime
from functools import cache
from pathlib import Path
from typing import cast

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from PIL import Image as Pillow
from PIL import ImageChops, ImageCms, ImageDraw, ImageFilter, ImageFont, ImageOps

from chapisho import theme
from chapisho.images import DECODING

# Goes into every address, so a change of the drawing replaces the stored files.
VERSION = 1
SIZE = WIDTH, HEIGHT = 1200, 630
# An image that is smaller would be blurred.
MIN_WIDTH, MIN_HEIGHT = 600, 315
# Everything is drawn larger, which smooths the edges.
SCALE = 2
MARGIN = 72
FOLDER = "cards"

FONT = theme.THEMES / theme.DEFAULT / "assets/mulish"
BLACK, WHITE = (24, 24, 27), (255, 255, 255)
# No stored photo has this name.
SILHOUETTE = "silhouette"

Color = tuple[int, int, int]


@dataclass(frozen=True)
class Card:
    """Everything that decides how the image looks."""

    title: str = ""
    # The small line above, such as the name of the site.
    label: str = ""
    seed: str = ""
    style: str = "lines"
    palette: str = "pink"
    # The name of a stored file that is cropped, and gets no words.
    image: str = ""
    # What stands behind the words in the style "background": the name of a stored file,
    # or the file itself for a preview.
    background: str | bytes = ""
    # The name of the stored photo of the author, for the corner, or SILHOUETTE.
    photo: str = ""
    # What the image shows, for people who cannot see it. It changes no pixel.
    alt: str = ""

    @property
    def key(self) -> str:
        """Changes with the image, so that nobody shows an outdated copy."""

        parts = [VERSION, *astuple(self)[:-1]]
        return hashlib.sha256(json.dumps(parts).encode()).hexdigest()[:24]


@dataclass(frozen=True)
class Palette:
    """`hue` is the main colour. The other two are neighbours that go well with it."""

    hue: int
    second: int
    third: int
    saturation: float = 0.75

    def color(self, hue: int, lightness: float, saturation: float | None = None) -> Color:
        strength = self.saturation if saturation is None else saturation * self.saturation / 0.75
        parts = colorsys.hls_to_rgb(hue % 360 / 360, lightness, min(1, strength))
        red, green, blue = (round(part * 255) for part in parts)
        return red, green, blue


PALETTES = {
    "pink": Palette(330, 262, 43),
    "red": Palette(2, 330, 38),
    "orange": Palette(22, 345, 200),
    "green": Palette(150, 190, 48),
    "teal": Palette(178, 215, 40),
    "blue": Palette(217, 262, 43),
    "violet": Palette(262, 217, 330),
    "grey": Palette(220, 220, 220, saturation=0.1),
}


class Canvas:
    """An enlarged image whose methods take the coordinates of the finished one."""

    def __init__(self, color: Color):
        self.image = Pillow.new("RGB", (WIDTH * SCALE, HEIGHT * SCALE), color)
        self.draw = ImageDraw.Draw(self.image)

    def polygon(self, points: Sequence[tuple[float, float]], color: Color) -> None:
        self.draw.polygon([(x * SCALE, y * SCALE) for x, y in points], fill=color)

    def line(self, points: Sequence[tuple[float, float]], color: Color, width: int) -> None:
        self.draw.line([(x * SCALE, y * SCALE) for x, y in points], color, width, joint="curve")

    def box(self, shape: str, box: tuple[float, float, float, float], color: Color) -> None:
        # Both ends belong to the shape.
        left, top, right, bottom = (side * SCALE for side in box)
        getattr(self.draw, shape)((left, top, right - 1, bottom - 1), fill=color)

    def cover(self, color: Color, mask: Pillow.Image) -> None:
        self.image.paste(color, (0, 0), mask.resize(self.image.size, Pillow.Resampling.BICUBIC))


# --- Words ------------------------------------------------------------------------------------


@cache
def alphabets() -> list[tuple[list[range], Path]]:
    """The files of the font with the characters in each, as its stylesheet names them."""

    found = []
    for block in re.findall(r"@font-face \{(.*?)\}", (FONT / "mulish.css").read_text(), re.DOTALL):
        if "font-style: normal" not in block:
            continue
        file = re.search(r'url\("([^"]+)"\)', block)
        assert file is not None
        ranges = [
            range(int(start, 16), int(end or start, 16) + 1)
            for start, end in re.findall(r"U\+([0-9A-F]+)(?:-([0-9A-F]+))?", block)
        ]
        found.append((ranges, FONT / file[1]))

    # Most words need this file alone.
    return sorted(found, key=lambda each: "-latin-wght" not in each[1].name)


@cache
def font(file: Path, size: int, weight: int) -> ImageFont.FreeTypeFont:
    loaded = ImageFont.truetype(file, size * SCALE)
    loaded.set_variation_by_axes([weight])
    return loaded


def file_with(character: str) -> Path | None:
    code = ord(character)
    for ranges, file in alphabets():
        if any(code in each for each in ranges):
            return file
    return None


def drawable(text: str) -> str:
    """The text without the characters that the font lacks, or "" if it would lose a word.

    An emoji may go. A title in Japanese would leave nothing but its digits.
    """

    text = " ".join(unicodedata.normalize("NFC", text).split())
    if any(each.isalnum() and file_with(each) is None for each in text):
        return ""
    return " ".join("".join(each for each in text if file_with(each)).split())


def runs(text: str, size: int, weight: int) -> Iterator[tuple[str, ImageFont.FreeTypeFont]]:
    """The parts of a text that one file of the font holds."""

    part, current = "", None
    for character in text:
        file = file_with(character)
        # A blank does not end a run.
        if file != current and part and not character.isspace():
            assert current is not None
            yield part, font(current, size, weight)
            part = ""
        if not character.isspace() or current is None:
            current = file
        part += character
    if part and current:
        yield part, font(current, size, weight)


def text_width(text: str, size: int, weight: int) -> float:
    return sum(each.getlength(part) for part, each in runs(text, size, weight)) / SCALE


def write(canvas: Canvas, text: str, at: tuple[float, float], size: int, weight: int, color: Color):
    x, y = at[0] * SCALE, at[1] * SCALE
    for part, each in runs(text, size, weight):
        canvas.draw.text((x, y), part, font=each, fill=color)
        x += each.getlength(part)


def wrap(text: str, width: int, size: int, weight: int) -> list[str]:
    lines = [""]
    for word in text.split():
        longer = f"{lines[-1]} {word}".strip()
        if not lines[-1] or text_width(longer, size, weight) <= width:
            lines[-1] = longer
        else:
            lines.append(word)
    return lines


def shortened(text: str, width: int, size: int, weight: int) -> str:
    """The text, with an ellipsis for what does not fit."""

    if text_width(text, size, weight) <= width:
        return text

    while text and text_width(f"{text} …", size, weight) > width:
        text = text[:-1]
    return f"{text.rstrip()} …"


def fit(text: str, width: int, height: int) -> tuple[list[str], int]:
    """The lines of a title and the largest size at which they fit."""

    smallest = 44
    for size in range(92, smallest - 1, -4):
        lines = wrap(text, width, size, 900)
        fits = all(text_width(line, size, 900) <= width for line in lines)
        if fits and len(lines) * size * LINE_HEIGHT <= height:
            return lines, size

    # A word may be wider than the card, and a title longer.
    lines = []
    for line in wrap(text, width, smallest, 900):
        while text_width(line, smallest, 900) > width:
            cut = next(
                end
                for end in range(len(line), 0, -1)
                if text_width(line[:end], smallest, 900) <= width
            )
            lines.append(line[:cut])
            line = line[cut:]
        lines.append(line)

    room = int(height / (smallest * LINE_HEIGHT))
    if len(lines) > room:
        rest = " ".join(lines[room - 1 :])
        lines = [*lines[: room - 1], shortened(rest, width, smallest, 900)]
    return lines, smallest


LINE_HEIGHT = 1.1


def write_words(canvas: Canvas, card: Card, width: int, title: Color, label: Color) -> None:
    # A photo ends further down than the label.
    room, height = (width, 390) if not card.photo else (min(width, 860), 340)
    write(canvas, shortened(drawable(card.label), room, 28, 700), (MARGIN, 62), 28, 700, label)

    text = drawable(card.title)
    if not text:
        return
    lines, size = fit(text, width, height)
    y = HEIGHT - MARGIN - len(lines) * size * LINE_HEIGHT
    for line in lines:
        write(canvas, line, (MARGIN, y), size, 900, title)
        y += size * LINE_HEIGHT


PHOTO = 132


def draw_photo(canvas: Canvas, card: Card, ring: Color) -> None:
    """The author in a circle at the top right."""

    if card.photo:
        middle = (WIDTH - MARGIN - PHOTO / 2, 52 + PHOTO / 2)
        draw_disc(canvas, middle, PHOTO + 10, ring)
        paste_photo(canvas, card.photo, middle, PHOTO)


def draw_disc(canvas: Canvas, middle: tuple[float, float], width: float, color: Color) -> None:
    x, y = middle[0] - width / 2, middle[1] - width / 2
    canvas.box("ellipse", (x, y, x + width, y + width), color)


def paste_photo(canvas: Canvas, name: str, middle: tuple[float, float], width: int) -> None:
    size = (width * SCALE, width * SCALE)
    circle = Pillow.new("L", size, 0)
    ImageDraw.Draw(circle).ellipse((0, 0, size[0] - 1, size[1] - 1), fill=255)
    corner = (round((middle[0] - width / 2) * SCALE), round((middle[1] - width / 2) * SCALE))
    photo = silhouette(size[0]) if name == SILHOUETTE else cropped(name, size)
    canvas.image.paste(photo, corner, circle)


def silhouette(side: int) -> Pillow.Image:
    """The outline of a person, which stands for a photo that nobody uploaded."""

    image = Pillow.new("RGB", (side, side), (212, 212, 216))
    draw, unit = ImageDraw.Draw(image), side / 80
    for box in ((26, 17, 54, 45), (13, 51, 67, 105)):
        draw.ellipse([unit * each for each in box], fill=(113, 113, 122))
    return image


# --- Patterns ---------------------------------------------------------------------------------


def wave(source: random.Random, parts: int = 5) -> Callable[[float], float]:
    """A smooth random line between -1 and 1."""

    waves = [
        (source.uniform(0.6, 4.5), source.uniform(0, math.tau), source.uniform(0.3, 1))
        for _part in range(parts)
    ]
    return lambda x: sum(a * math.sin(x * f * math.tau + p) for f, p, a in waves) / parts


def mix(first: Color, second: Color, share: float) -> Color:
    red, green, blue = (round(a + (b - a) * share) for a, b in zip(first, second, strict=True))
    return red, green, blue


def draw_lines(card: Card) -> Canvas:
    """Mountains of glowing lines in the dark."""

    source, palette = random.Random(card.seed), PALETTES[card.palette]
    dark = palette.color(palette.second, 0.06, 0.25)
    light, bright = palette.color(palette.hue, 0.84, 1), palette.color(palette.hue, 0.6, 0.8)
    deep = palette.color(palette.second, 0.5, 0.65)
    canvas = Canvas(dark)

    peaks = [
        (source.uniform(0.5, 0.98), source.uniform(0.05, 0.13), source.uniform(0.5, 1))
        for _peak in range(4)
    ]
    count = 30
    for number in range(count):
        depth = number / (count - 1)
        rough, fine = wave(source, 6), wave(source)
        height = 0.45 + 0.8 * math.sin(math.pi * min(1, depth * 1.05))

        points = []
        for x in range(0, WIDTH + 1, 4):
            place = x / WIDTH
            rise = sum(
                size
                * math.exp(
                    -(((place - middle - 0.05 * math.sin(number * 0.35 + middle * 9)) / width) ** 2)
                )
                for middle, width, size in peaks
            )
            top = rise * (70 + 55 * abs(rough(place * 2.2)) + 26 * fine(place * 5)) * height
            points.append((x, 175 + depth * 500 - top - 4 * rough(place)))

        # The ground of a line hides the lines behind it.
        canvas.polygon([*points, (WIDTH, HEIGHT), (0, HEIGHT)], dark)
        color = mix(light, mix(bright, deep, depth), min(1, 0.25 + depth))
        canvas.line(points, color, 2 * SCALE + 1)

    # The lines fade out behind the words.
    fade = Pillow.new("L", (WIDTH, 1))
    fade.putdata(
        [round(255 * max(0, min(1, 1.55 - 1.75 * x / WIDTH)) ** 1.1) for x in range(WIDTH)]
    )
    canvas.cover(dark, fade)
    draw_photo(canvas, card, light)
    write_words(canvas, card, 780, WHITE, palette.color(palette.hue, 0.75, 0.86))
    return canvas


def luminance(color: Color) -> float:
    """The relative luminance of WCAG 2.2, between 0 and 1."""

    parts = [part / 255 for part in color]
    red, green, blue = (p / 12.92 if p <= 0.04045 else ((p + 0.055) / 1.055) ** 2.4 for p in parts)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def below_white(color: Color) -> Color:
    """The color, or a darker one on which white words are readable."""

    # Green and yellow are much lighter than blue of the same lightness.
    while luminance(color) > 0.2:
        color = mix(color, (0, 0, 0), 0.05)
    return color


def draw_gradient(card: Card) -> Canvas:
    """Flowing colours with a fine grain."""

    source, palette = random.Random(card.seed), PALETTES[card.palette]
    colors = [
        palette.color(palette.hue, 0.38, 0.8),
        palette.color(palette.hue, 0.46),
        palette.color(palette.hue + 18, 0.45, 0.8),
        palette.color(palette.second, 0.46, 0.75),
        palette.color(palette.second, 0.3, 0.7),
        palette.color(palette.second - 18, 0.18, 0.5),
    ]
    colors = [below_white(color) for color in colors]
    source.shuffle(colors)

    # Blurred while it is small, which takes a fraction of the time.
    small = Pillow.new("RGB", (300, 158), palette.color(palette.second, 0.22, 0.65))
    for color in colors + colors[:3]:
        x, y = source.uniform(-20, 320), source.uniform(-20, 180)
        radius = source.uniform(50, 110)
        spot = Pillow.new("L", small.size, 0)
        ImageDraw.Draw(spot).ellipse(
            (x - radius, y - radius * 0.8, x + radius, y + radius * 0.8), fill=235
        )
        small.paste(color, (0, 0), spot.filter(ImageFilter.GaussianBlur(34)))
    large = small.resize(SIZE, Pillow.Resampling.BICUBIC)

    grain = Pillow.frombytes("L", SIZE, source.randbytes(WIDTH * HEIGHT))
    grain = grain.point([112 + value // 8 for value in range(256)]).convert("RGB")
    large = ImageChops.overlay(large, grain)

    canvas = Canvas(BLACK)
    canvas.image.paste(large.resize(canvas.image.size, Pillow.Resampling.BICUBIC))

    folds, line = Pillow.new("L", SIZE, 0), wave(source)
    pen = ImageDraw.Draw(folds)
    for number in range(26):
        points = [
            (x, HEIGHT * 0.12 + number * 11 + 120 * line(x / WIDTH * 0.8) + x * 0.28)
            for x in range(-10, WIDTH + 20, 10)
        ]
        pen.line(points, fill=round(70 * (1 - number / 26)), width=1)
    canvas.cover(WHITE, folds)
    draw_photo(canvas, card, WHITE)
    write_words(canvas, card, 1000, WHITE, WHITE)
    return canvas


TILE = 105


def draw_shapes(card: Card) -> Canvas:
    """Geometric tiles beside the title, on a light ground."""

    source, palette = random.Random(card.seed), PALETTES[card.palette]
    colors = [
        palette.color(palette.hue, 0.41, 0.77),
        palette.color(palette.hue, 0.7, 0.8),
        BLACK,
        palette.color(palette.third, 0.56, 0.9),
        palette.color(palette.hue, 0.93, 0.8),
        palette.color(palette.second, 0.64, 0.8),
    ]
    canvas = Canvas(palette.color(palette.third, 0.97, 0.35))

    for column in range(4):
        for row in range(HEIGHT // TILE):
            draw_tile(canvas, source, WIDTH - (4 - column) * TILE, row * TILE, colors)
    if card.photo:
        # It takes the place of four tiles.
        canvas.box("rectangle", (WIDTH - 2 * TILE, 0, WIDTH, 2 * TILE), colors[4])
        paste_photo(canvas, card.photo, (WIDTH - TILE, TILE), 2 * TILE - 24)
    write_words(canvas, card, 660, BLACK, palette.color(palette.hue, 0.38, 0.77))
    return canvas


def draw_tile(canvas: Canvas, source: random.Random, x: int, y: int, colors: list[Color]) -> None:
    ground, color = source.sample(colors, 2)
    square = (x, y, x + TILE, y + TILE)
    canvas.box("rectangle", square, ground)

    match source.choice(["quarter", "quarter", "arc", "circle", "triangle", "stripes"]):
        case "quarter" | "arc" as shape:
            # A disc around one corner, of which the tile shows a quarter.
            corner = source.randrange(4)
            start = (0, 90, 180, 270)[corner]
            middle = ((x, y), (x + TILE, y), (x + TILE, y + TILE), (x, y + TILE))[corner]
            for radius, each in ((TILE, color), (TILE // 2, ground)):
                left, top = middle[0] - radius, middle[1] - radius
                box = [side * SCALE for side in (left, top, left + 2 * radius, top + 2 * radius)]
                canvas.draw.pieslice(box, start, start + 90, fill=each)
                if shape == "quarter":
                    break
        case "circle":
            inset = TILE * 0.18
            canvas.box("ellipse", (x + inset, y + inset, x + TILE - inset, y + TILE - inset), color)
        case "triangle":
            corners = [(x, y), (x + TILE, y), (x + TILE, y + TILE), (x, y + TILE)]
            del corners[source.randrange(4)]
            canvas.polygon(corners, color)
        case "stripes":
            for number in range(4):
                top = y + number * TILE / 4
                canvas.box("rectangle", (x, top, x + TILE, top + TILE / 8), color)


def draw_background(card: Card) -> Canvas:
    """The words on an image of the site, which is darker behind them."""

    canvas = Canvas(BLACK)
    canvas.image.paste(cropped(card.background, canvas.image.size))
    shade = Pillow.new("L", (1, HEIGHT))
    shade.putdata([round(110 + 100 * min(1, y / HEIGHT * 1.4)) for y in range(HEIGHT)])
    canvas.cover((0, 0, 0), shade)
    draw_photo(canvas, card, WHITE)
    write_words(canvas, card, 1000, WHITE, WHITE)
    return canvas


STYLES: dict[str, Callable[[Card], Canvas]] = {
    "lines": draw_lines,
    "gradient": draw_gradient,
    "shapes": draw_shapes,
    "background": draw_background,
}


# --- Files ------------------------------------------------------------------------------------


def cropped(source: str | bytes, size: tuple[int, int]) -> Pillow.Image:
    """The middle of an image, given by the name of its file or by its content.

    Raises an error of images.DAMAGED if the file is damaged.
    """

    opened = io.BytesIO(source) if isinstance(source, bytes) else default_storage.open(source)
    with opened as file, Pillow.open(file) as image:
        # Decoding a JPEG at half its size saves most of the time.
        image.draft("RGB", size)
        # The first frame of an animation. Transparent parts get a white ground.
        flat = Pillow.new("RGB", image.size, WHITE)
        flat.paste(in_srgb(image), mask=image.convert("RGBA").getchannel("A"))
        # Heads are above the middle more often than below.
        return ImageOps.fit(flat, size, centering=(0.5, 0.4))


def in_srgb(image: Pillow.Image) -> Pillow.Image:
    """The image in the colours that everybody shows. A photo of a phone often has others."""

    # A damaged file must not look like a damaged profile.
    image.load()
    if not (profile := image.info.get("icc_profile")):
        return image.convert("RGB")

    try:
        source = ImageCms.ImageCmsProfile(io.BytesIO(profile))
        target = ImageCms.createProfile("sRGB")
        converted = ImageCms.profileToProfile(image, source, target, outputMode="RGB")
    except OSError, ImageCms.PyCMSError:
        return image.convert("RGB")
    return cast(Pillow.Image, converted)


def render(card: Card) -> bytes:
    """The image as a JPEG, which every site can show."""

    with DECODING:
        if card.image:
            image = cropped(card.image, SIZE)
        else:
            large = STYLES[card.style](card).image
            image = large.resize(SIZE, Pillow.Resampling.LANCZOS)

        return jpeg(image)


def jpeg(image: Pillow.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=85, optimize=True, progressive=True)
    return buffer.getvalue()


def stored(card: Card) -> bytes:
    """The image from its file, or drawn. tasks.py deletes old files, which come back here."""

    folder = folder_with_photo(card.photo) if card.photo else FOLDER
    name = f"{folder}/{card.key}.jpg"
    try:
        with default_storage.open(name) as file:
            return file.read()
    except FileNotFoundError:
        data = render(card)

    default_storage.save(name, ContentFile(data))
    return data


def folder_with_photo(photo: str) -> str:
    """The cards with a photo have a folder of their own, so that they go with the photo."""

    return f"{FOLDER}/{Path(photo).stem}"


def delete_with_photo(photo: str) -> None:
    delete_older(folder_with_photo(photo))


def delete_older(folder: str = FOLDER, limit: datetime | None = None) -> None:
    """Delete the files in a folder and below that are older than `limit`, or all of them."""

    try:
        folders, files = default_storage.listdir(folder)
    except FileNotFoundError:
        return

    for each in folders:
        delete_older(f"{folder}/{each}", limit)
    for each in files:
        name = f"{folder}/{each}"
        if limit is None or default_storage.get_modified_time(name) < limit:
            default_storage.delete(name)
