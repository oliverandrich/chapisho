# SPDX-License-Identifier: AGPL-3.0-or-later
"""A description and a credit that a photo brings along, and how search engines read the credit."""

import json
import struct
import time
import tracemalloc
import zlib
from typing import Any

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase
from model_bakery import baker
from PIL import Image as Pillow
from PIL.PngImagePlugin import PngInfo

from chapisho import images
from chapisho.models import Image, Site, User
from tests.test_blog import BlogCase
from tests.test_media import showing
from tests.utils import image_file, stored_image

XMP = """<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>
<x:xmpmeta xmlns:x="adobe:ns:meta/">
 <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
  xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:plus="http://ns.useplus.org/ldf/xmp/1.0/"
  xmlns:photoshop="http://ns.adobe.com/photoshop/1.0/"
  xmlns:xmpRights="http://ns.adobe.com/xap/1.0/rights/"
  xmlns:core="http://iptc.org/std/Iptc4xmpCore/1.0/xmlns/">
  <rdf:Description rdf:about="" {}>{}</rdf:Description>
 </rdf:RDF>
</x:xmpmeta>
<?xpacket end="w"?>"""
ALT = (
    '<core:AltTextAccessibility><rdf:Alt><rdf:li xml:lang="de">Küste</rdf:li>'
    '<rdf:li xml:lang="x-default">Coast\n at  six</rdf:li></rdf:Alt></core:AltTextAccessibility>'
)
CREATORS = (
    "<dc:creator><rdf:Seq><rdf:li> Jane </rdf:li><rdf:li>John</rdf:li></rdf:Seq></dc:creator>"
)
RIGHTS = '<dc:rights><rdf:Alt><rdf:li xml:lang="x-default">© Ada</rdf:li></rdf:Alt></dc:rights>'
CREDIT = "<photoshop:Credit>Agency &amp; Co</photoshop:Credit>"
STATEMENT = "<xmpRights:WebStatement>https://a.example/r</xmpRights:WebStatement>"
LICENSOR = (
    '<plus:Licensor><rdf:Seq><rdf:li rdf:parseType="Resource">'
    "<plus:LicensorURL>https://a.example/l</plus:LicensorURL></rdf:li></rdf:Seq></plus:Licensor>"
)


def packet(body: str = "", attributes: str = "") -> bytes:
    return XMP.format(attributes, body).encode()


def iptc(*fields: tuple[int, bytes], charset: bytes = b"") -> bytes:
    """The part of a JPEG that holds such fields, after its marker and length."""

    records = [(1, 90, charset)] if charset else []
    records += [(2, number, value) for number, value in fields]
    data = b"".join(
        struct.pack(">BBBH", 0x1C, record, number, len(value)) + value
        for record, number, value in records
    )
    block = b"8BIM" + struct.pack(">HHI", 0x0404, 0, len(data)) + data + b"\0" * (len(data) % 2)
    return b"Photoshop 3.0\0" + block


class ReadTest(SimpleTestCase):
    def texts(self, kind: str = "JPEG", **options: Any) -> dict[str, str]:
        return images.clean_upload(image_file(kind=kind, **options)).texts

    def with_iptc(self, *fields: tuple[int, bytes], charset: bytes = b"") -> dict[str, str]:
        data, part = image_file().read(), iptc(*fields, charset=charset)
        marked = b"\xff\xed" + struct.pack(">H", len(part) + 2) + part
        upload = SimpleUploadedFile("photo.jpg", data[:2] + marked + data[2:])
        return images.clean_upload(upload).texts

    def test_every_format_brings_its_texts(self):
        everything = packet(ALT + CREATORS + RIGHTS + CREDIT + STATEMENT)
        chunk = PngInfo()
        chunk.add_itxt("XML:com.adobe.xmp", everything.decode())
        for kind, options in (
            ("JPEG", {"xmp": everything}),
            ("WEBP", {"xmp": everything}),
            ("AVIF", {"xmp": everything}),
            ("PNG", {"pnginfo": chunk}),
        ):
            with self.subTest(kind):
                self.assertEqual(
                    self.texts(kind, **options),
                    {
                        "alt": "Coast at six",
                        "credit": "Agency & Co",
                        "credit_url": "https://a.example/r",
                    },
                )

    def test_the_best_credit_wins(self):
        for body, attributes, credit in (
            (CREATORS + RIGHTS, "", "Jane, John"),
            (RIGHTS, "", "© Ada"),
            (RIGHTS, 'photoshop:Credit="Jane"', "Jane"),
            ("<photoshop:Credit> </photoshop:Credit>" + RIGHTS, "", "© Ada"),
        ):
            with self.subTest(credit=credit, attributes=attributes):
                self.assertEqual(self.texts(xmp=packet(body, attributes))["credit"], credit)

    def test_a_credit_is_the_name_alone(self):
        for written, credit in (
            ("Photo: Jane", "Jane"),
            ("FOTO : Jane", "Jane"),
            ("Photography Club: Jane", "Photography Club: Jane"),
            ("Photo Jane", "Photo Jane"),
            ("Foto:", ""),
        ):
            with self.subTest(written):
                texts = self.texts(xmp=packet("", f'photoshop:Credit="{written}"'))
                self.assertEqual(texts.get("credit", ""), credit)

    def test_the_link_of_the_credit(self):
        for body, url in (
            (CREDIT + LICENSOR, "https://a.example/l"),
            (CREDIT + LICENSOR + STATEMENT, "https://a.example/r"),
            (CREDIT + STATEMENT.replace("https://a.example/r", "javascript:alert(1)"), ""),
            (CREDIT + STATEMENT.replace("/r", "/" + "r" * 1000), ""),
            # Nothing on the page would hold the link.
            (STATEMENT, ""),
        ):
            with self.subTest(url=url, body=body[:80]):
                self.assertEqual(self.texts(xmp=packet(body)).get("credit_url", ""), url)

    def test_older_programs(self):
        utf8 = b"\x1b%G"
        cases = (
            (self.with_iptc((80, "Jörg".encode()), charset=utf8), "Jörg"),
            (self.with_iptc((80, "Jörg".encode("latin-1"))), "Jörg"),
            (self.with_iptc((80, b"Jane"), (80, b"John")), "Jane, John"),
            (self.with_iptc((116, b"Ada"), (80, b"Jane"), (110, b"Agency")), "Agency"),
            (self.with_iptc((110, b""), (80, b"Jane")), "Jane"),
        )
        for texts, credit in cases:
            with self.subTest(credit):
                self.assertEqual(texts, {"credit": credit})

        for tag in (0x013B, 0x8298):
            exif = Pillow.Exif()
            # Many programs write UTF-8, although Exif knows ASCII alone.
            exif[tag] = "Jörg".encode()
            with self.subTest(tag=tag):
                self.assertEqual(self.texts(exif=exif), {"credit": "Jörg"})

    def test_a_copyright_of_the_photographer_and_the_editor(self):
        for value, credit in ((b"Jane\0Ada\0", "Jane, Ada"), (b" \0Ada\0", "Ada")):
            exif = Pillow.Exif()
            exif[0x8298] = value
            with self.subTest(credit):
                self.assertEqual(self.texts(exif=exif), {"credit": credit})

    def png(self, *chunks: tuple[bytes, bytes]) -> bytes:
        """A PNG with more chunks behind its pixels."""

        data = image_file(kind="PNG").read()
        added = b"".join(
            struct.pack(">I", len(body)) + name + body + struct.pack(">I", zlib.crc32(name + body))
            for name, body in chunks
        )
        # The last chunk has twelve bytes.
        return data[:-12] + added + data[-12:]

    def test_a_png_may_hold_its_texts_behind_the_pixels(self):
        body = b"XML:com.adobe.xmp\0\0\0\0\0" + packet(CREDIT)
        upload = SimpleUploadedFile("photo.png", self.png((b"iTXt", body)))
        self.assertEqual(images.clean_upload(upload).texts, {"credit": "Agency & Co"})

    def test_a_damaged_png_is_still_refused(self):
        data = bytearray(self.png())
        start = data.index(b"IDAT") + 4
        length = struct.unpack(">I", data[start - 8 : start - 4])[0]
        # The checksum of the chunk fits, so only decoding notices.
        data[start] ^= 0xFF
        checksum = zlib.crc32(data[start - 4 : start + length])
        data[start + length : start + length + 4] = struct.pack(">I", checksum)
        with self.assertRaises(ValidationError):
            images.clean_upload(SimpleUploadedFile("photo.png", bytes(data)))

    def test_a_caption_is_no_description(self):
        exif = Pillow.Exif()
        exif[0x010E] = "OLYMPUS DIGITAL CAMERA"
        body = '<dc:description><rdf:Alt><rdf:li xml:lang="x-default">A day</rdf:li></rdf:Alt>'
        xmp = packet(body + "</dc:description>")
        self.assertEqual(self.texts(exif=exif, xmp=xmp), {})
        self.assertEqual(self.texts(), {})

    def test_broken_metadata_costs_no_image(self):
        bomb = '<!DOCTYPE x [<!ENTITY a "aaaaaaaaaa">'
        bomb += "".join(
            f'<!ENTITY {b} "{f"&{a};" * 10}">' for a, b in zip("abcdefg", "bcdefgh", strict=True)
        )
        entity = CREDIT.replace("Agency &amp; Co", "&h;")
        exif = Pillow.Exif()
        exif[0x013B] = "Jane"
        for name, xmp in (
            ("cut", packet(CREDIT)[:-80]),
            ("none", b"\xff\xfe\x00"),
            ("bomb", f"{bomb}]>{packet(entity).decode().partition('?>')[2]}".encode()),
            ("encoding", b'<?xml version="1.0" encoding="x-none"?><a/>'),
        ):
            with self.subTest(name):
                tracemalloc.start()
                # What another part of the file says still counts.
                self.assertEqual(self.texts(xmp=xmp, exif=exif), {"credit": "Jane"})
                self.assertLess(tracemalloc.get_traced_memory()[1], 5_000_000)
                tracemalloc.stop()

    def test_nested_metadata_is_read_fast(self):
        depth = 30_000
        nested = "<dc:creator>" * depth + "Jane" + "</dc:creator>" * depth
        chunk = PngInfo()
        chunk.add_itxt("XML:com.adobe.xmp", packet(nested).decode())
        start = time.process_time()
        self.texts("PNG", pnginfo=chunk)
        self.assertLess(time.process_time() - start, 2)

    def test_texts_fit_into_the_database(self):
        # Two characters each, which Unicode cannot join.
        dotted = "q\u0323"
        for text in ("Jane ", dotted):
            with self.subTest(text):
                body = CREDIT.replace("Agency", text * 200) + ALT.replace("Coast", text * 1000)
                texts = self.texts("WEBP", xmp=packet(body))
                self.assertLessEqual(len(texts["credit"]), 200)
                self.assertLessEqual(len(texts["alt"]), 1000)


class PageTest(BlogCase):
    def test_an_upload_stores_the_texts(self):
        upload = image_file(xmp=packet(ALT + CREDIT + STATEMENT))
        image = stored_image(self.site, baker.make(User), upload)
        image.refresh_from_db()
        self.assertEqual((image.alt, image.credit), ("Coast at six", "Agency & Co"))
        self.assertEqual(image.credit_url, "https://a.example/r")
        self.assertNotIn(b"Agency", image.file.read())

    def credited(self, path: str) -> list[dict]:
        html = self.get(path).content.decode()
        found = html.partition('<script type="application/ld+json">')[2].partition("</script>")[0]
        return json.loads(found) if found else []

    def test_a_page_names_the_credits_of_its_images(self):
        values = {"site": self.site, "width": 40, "height": 30}
        credit = "</script><b>Jane"
        cover, shown, plain = (
            Image.objects.create(file=f"images/{name}.jpg", credit=text, **values)
            for name, text in (("a", "Ada"), ("b", credit), ("c", ""))
        )
        Site.objects.filter(pk=self.site.pk).update(shows_covers=True)
        blocks = ({"type": "image", "image": image.pk} for image in (shown, plain, shown))
        post = self.published(draft__cover={"image": cover.pk, "caption": ""})
        post.draft.content = showing(*blocks)
        post.draft.save()
        post.publish()

        found = self.credited(f"/{post.address}/")
        self.assertEqual([each["creditText"] for each in found], ["Ada", credit])
        self.assertEqual(found[1]["contentUrl"], f"http://ada.example{shown.file.url}")
        self.assertEqual(found[1]["@type"], "ImageObject")

    def test_a_page_without_credits_says_nothing(self):
        self.published()
        self.assertEqual(self.credited("/"), [])
