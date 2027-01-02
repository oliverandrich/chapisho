# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the exports of Ghost and WordPress have in common.

ghost.py and wordpress.py read one of them each. They hand importing.py the same plain values and
the same problems, and turn the texts into blocks of the editor.
"""

import re
import zlib
from collections.abc import Iterator
from typing import Any, Protocol
from zipfile import BadZipFile, ZipFile

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import UploadedFile
from django.db import models
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from chapisho import content, custom_html, fragments
from chapisho.fragments import Node, element, link, paragraph, text

MAX_BYTES = 200 * 1024 * 1024
MAX_ENTRIES = 5000


class Problem(models.TextChoices):
    """What a person should look at after the import. Each one may come with some words."""

    IMAGE = "image", gettext_lazy("An image could not be loaded")
    LINK = "link", gettext_lazy("An image no longer links to this address")
    FILE = "file", gettext_lazy("The link still leads to a file on the old blog")
    EMBED = "embed", gettext_lazy("The link could not be embedded")
    LEFT_OUT = "left_out", gettext_lazy("A block was left out")
    SHORTCODE = "shortcode", gettext_lazy("A shortcode was removed")
    CODE = "code", gettext_lazy("Code from the settings of the post was left out")
    MEMBERS = "members", gettext_lazy("Only members could read it, so it is a draft")
    PRIVATE = "private", gettext_lazy("It was private or had a password, so it is a draft")
    FORMAT = (
        "format",
        gettext_lazy("Its text has an old format. Open and save it in Ghost, then import it again"),
    )
    TYPE = "type", gettext_lazy("Entries of a plugin were not imported")
    FAILED = "failed", gettext_lazy("It could not be imported")


class Files(Protocol):
    """What loads the files of the old blog and the pages of others."""

    def image(self, address: str, alt: str) -> int:
        """The number of the stored image, or 0."""
        ...

    def address(self, image: int) -> str: ...

    def preview(self, address: str) -> int:
        """The same for the image of a card, which comes from any site."""
        ...

    def embed(self, url: str) -> Node | None:
        """The block for a video or a post of a known site, or None."""
        ...


def unpack(upload: UploadedFile) -> list[bytes]:
    """The file itself, or what a ZIP file holds of an export.

    Ghost puts one JSON file beside much else. WordPress.com splits a large blog into several files.
    """

    upload.seek(0)
    if not upload.read(4).startswith(b"PK"):
        upload.seek(0)
        return [upload.read()]

    found, size = [], 0
    try:
        with ZipFile(upload) as archive:
            # macOS adds a file of its own beside each one.
            names = [
                name for name in archive.namelist() if not name.rpartition("/")[2].startswith("._")
            ]
            names.sort(key=lambda name: (name.count("/"), name))
            exports = [name for name in names if name.endswith(".json")]
            exports.sort(key=lambda name: not name.endswith("export.json"))
            for name in exports[:1] or [name for name in names if name.endswith(".xml")]:
                with archive.open(name) as file:
                    found.append(file.read(MAX_BYTES - size + 1))
                size += len(found[-1])
                if size > MAX_BYTES:
                    raise ValidationError(_("The export is too large."))
    except (BadZipFile, NotImplementedError, RuntimeError, OSError, EOFError, zlib.error) as error:
        raise ValueError("The archive is damaged.") from error
    return found


def storable(value: Any) -> Any:
    """The same without the characters that the database refuses."""

    if isinstance(value, str):
        return content.UNSTORABLE.sub("", value)
    if isinstance(value, dict):
        return {name: storable(each) for name, each in value.items()}
    return [storable(each) for each in value] if isinstance(value, list) else value


class Translator:
    """Turns one text into the editor's. `problems` names what a person should check."""

    # Finds images of the old blog in the code of a block for HTML.
    image_in_code: re.Pattern[str]

    def __init__(self, base: str, files: Files, data: dict[str, Any]) -> None:
        """`data` is the entry as read_entries() of the same module gave it."""

        # The address of the old blog.
        self.base = base.rstrip("/")
        self.files = files
        self.problems: list[tuple[str, str]] = []

    def translate(self, source: str) -> dict[str, Any]:
        """The content of the editor. Raises ValueError for a text that the old blog cannot have."""

        raise NotImplementedError

    def source(self, url: str) -> str:
        """The complete address of a file on the old blog, and of an image the largest copy."""

        raise NotImplementedError

    def own_html(self, html: str) -> str:
        """HTML inside of a block, whose links lead to the new blog instead of the old one."""

        raise NotImplementedError

    def problem(self, kind: Problem, words: str = "") -> None:
        found = (kind.value, words[:300])
        if found not in self.problems:
            self.problems.append(found)

    def load(self, url: str, alt: str) -> int:
        if not url:
            return 0
        address = self.source(url)
        number = self.files.image(address, alt)
        if not number:
            self.problem(Problem.IMAGE, address)
        return number

    def below(self, caption: str) -> Iterator[Node]:
        """The caption of a block that has none here."""

        if caption:
            yield paragraph(text(caption, fragments.FORMATS["em"]))

    def box(self, blocks: list[Node]) -> Iterator[Node]:
        if blocks:
            yield element("infobox", blocks, position="regular")

    def title(self, html: str, tag: str) -> Iterator[Node]:
        if words := fragments.words(html):
            yield fragments.heading(tag, [text(words)])

    def embedded(
        self, url: str, title: str = "", *, frame: str = "", height: int = 0
    ) -> Iterator[Node]:
        """A video or a post of a known site, the frame that the old blog stored, or a card."""

        if url and (found := self.files.embed(url)):
            yield found
        elif frame and content.find_video(frame, content.FRAME.key):
            yield {
                **{"type": "embed", "version": 1, "url": frame, "image": 0, "size": "regular"},
                **{"platform": content.FRAME.key, "title": title},
                **{"height": height, "narrowHeight": 0},
            }
        elif url:
            self.problem(Problem.EMBED, url)
            words = {"title": title, "description": "", "site": "", "image": 0}
            yield {"type": "bookmark", "version": 1, "url": url, **words}

    def custom(self, source: str) -> Iterator[Node]:
        """A block for HTML, or a table if there is nothing else."""

        if fragments.is_table(source):
            yield from fragments.read(self.own_html(source))
            return

        numbers = []

        def stored(match: re.Match[str]) -> str:
            address = self.source(match[0])
            if not address.startswith(f"{self.base}/"):
                return match[0]
            number = self.load(address, "")
            numbers.append(number)
            return self.files.address(number) if number else address

        source = self.own_html(self.image_in_code.sub(stored, source))
        if not source.strip():
            return
        if len(source) > custom_html.MAX_LENGTH:
            self.problem(Problem.LEFT_OUT, "html")
            return
        images = [{"image": number} for number in dict.fromkeys(numbers) if number]
        shown = {"html": source, "images": images, "size": "regular"}
        yield {"type": "html", "version": 1, **shown, "height": 0, "narrowHeight": 0}

    def file_link(self, url: str, words: str) -> Node:
        """A link, since the blog stores no files but images."""

        address = self.source(url)
        self.problem(Problem.FILE, address)
        return paragraph(link(address, [text(words or address.rpartition("/")[2])]))
