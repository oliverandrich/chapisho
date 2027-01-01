# SPDX-License-Identifier: AGPL-3.0-or-later
"""The description and the credit that somebody wrote into an image file.

Photo programs write XMP, older ones IPTC, and cameras Exif. The meaning of a field counts first:
a credit names the source as its owner wants it, a creator and a copyright come after it. Among
fields of the same meaning, XMP counts before IPTC, and IPTC before Exif, which a camera fills in
on its own.
"""

import re
from collections.abc import Callable
from xml.etree import ElementTree

from django.core.exceptions import ValidationError
from PIL import IptcImagePlugin, ImageFile

from chapisho import content
from chapisho.models import Image

# A JPEG holds 64 KB of XMP, other formats any amount.
MAX_XMP = 1024 * 1024

RDF = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"
LANGUAGE = "{http://www.w3.org/XML/1998/namespace}lang"
DUBLIN_CORE = "{http://purl.org/dc/elements/1.1/}"
PHOTO = re.compile(r"^(?:photo|foto)\s*:\s*", re.IGNORECASE)
XMP_CREDIT = "{http://ns.adobe.com/photoshop/1.0/}Credit"
XMP_ALT = "{http://iptc.org/std/Iptc4xmpCore/1.0/xmlns/}AltTextAccessibility"
XMP_LINKS = (
    "{http://ns.adobe.com/xap/1.0/rights/}WebStatement",
    "{http://ns.useplus.org/ldf/xmp/1.0/}LicensorURL",
)
IPTC_CREDIT, IPTC_CREATOR, IPTC_RIGHTS = (2, 110), (2, 80), (2, 116)
EXIF_CREATOR, EXIF_RIGHTS = 0x013B, 0x8298

# The values of each field that a source holds.
type Fields = dict[str, list[str]]


class Builder(ElementTree.TreeBuilder):
    def doctype(self, name: str, pubid: str | None, system: str | None) -> None:
        """XMP has none. One could define entities that grow without end."""

        raise ValueError("The XMP has a document type.")


def read_texts(image: ImageFile.ImageFile) -> dict[str, str]:
    """The fields of an `Image` that the file fills. Never raises, since the image may be fine."""

    sources = [_attempt(read, image) for read in (_xmp, _iptc, _exif)]

    def first(*names: str, length: int) -> str:
        for name in names:
            for source in sources:
                values = [value.strip() for value in source.get(name, [])]
                # Only creators are several. Other fields repeat one text in several languages.
                text = ", ".join(filter(None, values if name == "creator" else values[:1]))
                # The theme puts the word before the name.
                if line := content.fitting_line(PHOTO.sub("", text), length):
                    return line
        return ""

    texts = {
        "alt": first("alt", length=content.COVER_TEXT_LENGTH),
        "credit": first("credit", "creator", "rights", length=Image.CREDIT_LENGTH),
    }
    # Nothing on a page would hold the link without a text.
    if texts["credit"]:
        texts["credit_url"] = next(filter(_is_link, sources[0].get("links", [])), "")
    return {name: text for name, text in texts.items() if text}


def _attempt(read: Callable[[ImageFile.ImageFile], Fields], image: ImageFile.ImageFile) -> Fields:
    try:
        return read(image)
    except Exception:
        # Damaged or hostile metadata fails in many ways, and the other sources still count.
        return {}


def _is_link(url: str) -> bool:
    try:
        content.check_page_url(url)
    except ValidationError:
        return False
    return len(url) <= Image.CREDIT_URL_LENGTH


def _xmp(image: ImageFile.ImageFile) -> Fields:
    packet = image.info.get("xmp", b"")
    if not packet or len(packet) > MAX_XMP:
        return {}

    parser = ElementTree.XMLParser(target=Builder())
    root = ElementTree.fromstring(packet.rstrip(b"\0 "), parser)
    return {
        "alt": _xmp_values(root, XMP_ALT),
        "credit": _xmp_values(root, XMP_CREDIT),
        "creator": _xmp_values(root, f"{DUBLIN_CORE}creator"),
        "rights": _xmp_values(root, f"{DUBLIN_CORE}rights"),
        "links": [url.strip() for name in XMP_LINKS for url in _xmp_values(root, name)[:1]],
    }


def _xmp_values(root: ElementTree.Element, name: str) -> list[str]:
    """The values of a property, which is an attribute, an element or a list in an element.

    Only the first one counts, so that nested ones take no longer to read.
    """

    for element in root.iter():
        if name in element.attrib:
            return [element.attrib[name]]
        if element.tag == name:
            # Of several languages, the default one is the first of the list.
            items = sorted(
                element.iter(f"{RDF}li"), key=lambda item: item.get(LANGUAGE) != "x-default"
            )
            return [item.text or "" for item in items or [element]]
    return []


def _iptc(image: ImageFile.ImageFile) -> Fields:
    found = IptcImagePlugin.getiptcinfo(image) or {}

    def values(key: tuple[int, int]) -> list[str]:
        value = found.get(key, [])
        # Pillow gives None for an empty field.
        return [_decoded(each) for each in (value if isinstance(value, list) else [value]) if each]

    return {
        "credit": values(IPTC_CREDIT),
        "creator": values(IPTC_CREATOR),
        "rights": values(IPTC_RIGHTS),
    }


def _exif(image: ImageFile.ImageFile) -> Fields:
    exif = image.getexif()

    def values(tag: int) -> list[str]:
        value = exif.get(tag, "")
        # Pillow reads Latin-1.
        text = _decoded(value.encode("latin-1") if isinstance(value, str) else value)
        # A copyright may name the photographer and, after a zero byte, the editor.
        return [", ".join(filter(None, map(str.strip, text.split("\0"))))]

    return {"creator": values(EXIF_CREATOR), "rights": values(EXIF_RIGHTS)}


def _decoded(value: bytes) -> str:
    """Few programs name their encoding. Text in Latin-1 is hardly ever valid UTF-8."""

    value = value.rstrip(b"\0 ")
    try:
        return value.decode()
    except UnicodeDecodeError:
        return value.decode("latin-1")
