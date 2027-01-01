# SPDX-License-Identifier: AGPL-3.0-or-later
"""Uploaded images: what is admitted, how it is stored and what a page gets to show it."""

import hashlib
import io
import struct
import threading
import unicodedata
from dataclasses import dataclass, replace
from typing import Any, cast

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile, File
from django.core.files.uploadedfile import UploadedFile
from django.db import IntegrityError, connection, transaction
from django.http import Http404, HttpRequest, JsonResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST
from PIL import Image as Pillow
from PIL import ImageCms, ImageOps, ImageSequence
from pictures.utils import reconstruct

from chapisho import content
from chapisho.image_texts import read_texts
from chapisho.models import Image, ImageFile, Site
from chapisho.rights import Access, Right, site_view

MAX_BYTES = 25 * 1024 * 1024
# Decoding takes four bytes of memory for each. Phones reach 50 megapixels.
MAX_PIXELS = 60_000_000
# The longest side of a stored image. The widest variant has 2400 pixels.
MAX_SIDE = 2560

# The formats of Pillow that are admitted, how each one is stored, and its file extension.
# No SVG, which can hold scripts.
FORMATS = {
    "JPEG": ("JPEG", "jpg"),
    # A JPEG with a second picture, such as for the depth. The JPEG plugin opens it.
    "MPO": ("JPEG", "jpg"),
    "PNG": ("PNG", "png"),
    "WEBP": ("WEBP", "webp"),
    "AVIF": ("AVIF", "avif"),
    "GIF": ("GIF", "gif"),
}
ANIMATED = ("PNG", "WEBP", "AVIF", "GIF")

# What Pillow raises for damaged files, depending on the format and the place of the damage.
DAMAGED = (
    ArithmeticError,
    OSError,
    SyntaxError,
    ValueError,
    EOFError,
    IndexError,
    RuntimeError,
    struct.error,
    Pillow.DecompressionBombError,
)

# An image of MAX_PIXELS takes several hundred megabytes, so a process decodes only two at once.
DECODING = threading.BoundedSemaphore(2)

GIF_IMAGE, GIF_EXTENSION, GIF_END = 0x2C, 0x21, 0x3B
GIF_FRAME_CONTROL = 0xF9
GIF_REPETITION = (b"NETSCAPE2.0", b"ANIMEXTS1.0")


@dataclass(frozen=True)
class CleanImage:
    # Named, since Django reads the size of a file without a name as none.
    file: ContentFile
    is_animated: bool
    # The description and the credit that the file held.
    texts: dict[str, str]

    @property
    def size(self) -> tuple[int, int]:
        with Pillow.open(io.BytesIO(self.file.read())) as image:
            self.file.seek(0)
            return image.size


def clean_upload(upload: UploadedFile) -> CleanImage:
    """The image without its metadata. Raises ValidationError for anything but an image.

    The metadata of a photo names the place and the camera. The colour profile stays, and `texts`
    holds the description and the credit.
    """

    if (upload.size or 0) > MAX_BYTES:
        limit = MAX_BYTES // (1024 * 1024)
        raise ValidationError(_("The image is larger than %(limit)d MB.") % {"limit": limit})

    try:
        return _clean(upload)
    except DAMAGED as error:
        raise unusable() from error


def unusable() -> ValidationError:
    return ValidationError(
        _("This is no image that a blog can show. JPEG, PNG, WebP, AVIF and GIF work.")
    )


def _clean(upload: UploadedFile) -> CleanImage:
    upload.seek(0)
    source: Any = upload
    # Opening reads only the header, so the size is known before anything is decoded.
    with DECODING, Pillow.open(source, formats=("JPEG", *ANIMATED)) as image:
        kind, extension = FORMATS[str(image.format)]
        frames = getattr(image, "n_frames", 1) if kind in ANIMATED else 1
        if image.width * image.height * frames > MAX_PIXELS:
            raise ValidationError(_("The image has too many pixels."))

        if kind == "PNG":
            # It may hold texts behind its pixels. Damaged pixels raise only the first time.
            image.load()
        # The next steps drop them.
        texts = read_texts(image)
        if frames == 1:
            data = _still(image, kind)
        elif max(image.size) > MAX_SIDE:
            raise ValidationError(
                _("An animation can have up to %(limit)d pixels on each side.")
                % {"limit": MAX_SIDE}
            )
        elif kind == "GIF":
            # A second encoding would cost colours.
            upload.seek(0)
            data = strip_gif(upload.read())
        else:
            data = _animation(image, kind)
    return CleanImage(ContentFile(data, f"image.{extension}"), is_animated=frames > 1, texts=texts)


def _still(image: Pillow.Image, kind: str) -> bytes:
    # A JPEG can be decoded at a half or a quarter of its size, which saves most of the memory.
    image.draft(image.mode, (MAX_SIDE, MAX_SIDE))
    ImageOps.exif_transpose(image, in_place=True)
    profile, transparency = image.info.get("icc_profile"), image.info.get("transparency")
    image.info.clear()

    if image.mode.startswith("I"):
        # 16 bits, which convert() cuts off instead of scaling.
        grey = image.point(lambda value: value / 256).convert("L")
        if transparency is not None:
            opacity = [255] * 2**16
            opacity[transparency] = 0
            grey.putalpha(image.convert("I").point(opacity, "L"))
        image = grey
    elif transparency is not None:
        image.info["transparency"] = transparency

    # Neither scaling nor a colour profile works on a palette or keeps a transparent colour.
    is_large = max(image.size) > MAX_SIDE
    if (is_large or profile) and (image.mode == "P" or "transparency" in image.info):
        image = image.convert("RGBA")
    if is_large:
        image.thumbnail((MAX_SIDE, MAX_SIDE))
    if not _is_usable(profile, image.mode):
        profile = None

    options: dict[str, Any] = {} if kind in {"PNG", "GIF"} else {"quality": 90}
    buffer = io.BytesIO()
    image.save(buffer, kind, icc_profile=profile, exif=b"", **options)
    return buffer.getvalue()


def _animation(image: Pillow.Image, kind: str) -> bytes:
    loop, profile = image.info.get("loop", 0), image.info.get("icc_profile")
    frames, durations = [], []
    for frame in ImageSequence.Iterator(image):
        upright = ImageOps.exif_transpose(frame)
        # Only a decoded frame knows its duration.
        durations.append(round(frame.info.get("duration", 0)))
        if "transparency" in upright.info:
            upright = upright.convert("RGBA")
        upright.info.clear()
        frames.append(upright)

    # A PNG may begin with a picture for programs that show no animation.
    if image.info.get("default_image"):
        del frames[0], durations[0]

    options: dict[str, Any] = {"loop": loop, "duration": durations, "icc_profile": profile}
    buffer = io.BytesIO()
    frames[0].save(buffer, kind, save_all=True, append_images=frames[1:], exif=b"", **options)
    return buffer.getvalue()


def strip_gif(data: bytes) -> bytes:
    """The animation without comments, XMP and everything behind its end."""

    def table(flags: int) -> int:
        return 3 * 2 ** ((flags & 7) + 1) if flags & 0x80 else 0

    def skip_blocks(position: int) -> int:
        while data[position]:
            position += data[position] + 1
        return position + 1

    position = 13 + table(data[10])
    kept = [data[:position]]
    while data[position] != GIF_END:
        start = position
        if data[position] == GIF_IMAGE:
            position = skip_blocks(position + 11 + table(data[position + 9]))
            is_needed = True
        elif data[position] == GIF_EXTENSION:
            label, position = data[position + 1], skip_blocks(position + 2)
            is_repetition = label == 0xFF and data[start + 3 : start + 14] in GIF_REPETITION
            is_needed = label == GIF_FRAME_CONTROL or is_repetition
        else:
            raise ValueError("Unknown block in a GIF.")
        if is_needed:
            kept.append(data[start:position])

    return b"".join([*kept, bytes([GIF_END])])


def _is_usable(profile: bytes | None, mode: str) -> bool:
    """Whether django-pictures can convert an image with this profile to sRGB."""

    if not profile:
        return False

    try:
        source = ImageCms.ImageCmsProfile(io.BytesIO(profile))
        ImageCms.buildTransform(source, ImageCms.createProfile("sRGB"), mode, "RGBA")
    except OSError, ImageCms.PyCMSError:
        return False
    return True


def fingerprint(file: File) -> str:
    """The same for every copy of a stored image. Its metadata is gone, so it changes nothing."""

    file.seek(0)
    return hashlib.file_digest(file, "sha256").hexdigest()


def store(
    access: Access, upload: UploadedFile, *, alt: str = "", is_fetched: bool = False
) -> Image:
    """Save an uploaded image, or return the one that is already there.

    `alt` describes an image whose file does not do so itself. `is_fetched` tells that it comes
    from another site and nobody uploaded it.
    """

    cleaned = clean_upload(upload)
    if alt:
        cleaned = replace(cleaned, texts={"alt": alt} | cleaned.texts)
    return store_clean(access, cleaned, upload.name or "", is_fetched=is_fetched)


def store_clean(
    access: Access, cleaned: CleanImage, name: str, *, is_fetched: bool = False
) -> Image:
    """The stored image. A task adds the variants of a new one after the transaction."""

    image = Image(
        site=access.site,
        uploaded_by_id=access.user_id,
        # macOS writes an umlaut as two characters, and a search types one.
        name=unicodedata.normalize("NFC", name)[-100:],
        is_animated=cleaned.is_animated,
        fingerprint=fingerprint(cleaned.file),
        is_fetched=is_fetched,
        **cleaned.texts,
    )
    try:
        with transaction.atomic():
            if known := _known(access, image.fingerprint):
                if known.is_fetched and (known.unused_since or not is_fetched):
                    _claim(known, image)
                if known.trashed_at:
                    # An upload brings it back from the trash with its texts.
                    known.trashed_at = None
                    known.save(update_fields=["trashed_at"])
                return _filled(access, known, cleaned.texts)
            image.file.save(str(cleaned.file.name), cleaned.file)
    except BaseException:
        # Without its row, nothing would ever delete the file.
        if image.file.name:
            image.file.storage.delete(image.file.name)
        raise
    return image


def _known(access: Access, key: str) -> Image | None:
    """The oldest image with this fingerprint, until the transaction ends the only one."""

    # Two uploads of the same image at once would not see each other.
    with connection.cursor() as cursor:
        lock = "SELECT pg_advisory_xact_lock(hashtextextended(%s, %s))"
        cursor.execute(lock, [key, access.site.pk])
    # Somebody else may have uploaded it too. That must not tell anything about a draft.
    found = access.images_with_trash().filter(fingerprint=key).order_by("pk")
    # Nobody deletes or describes it meanwhile.
    for image in found.select_for_update(of=("self",), no_key=True):
        if image.file.storage.exists(str(image.file.name)):
            return image
    return None


def _claim(known: Image, image: Image) -> None:
    """Note that a fetched image is wanted again. An upload of it makes it one of the media."""

    known.unused_since = None
    if not image.is_fetched:
        known.is_fetched = False
        known.name = image.name
        known.created_at = timezone.now()
    known.save(update_fields=["unused_since", "is_fetched", "name", "created_at"])


def _filled(access: Access, image: Image, texts: dict[str, str]) -> Image:
    """The image with those texts that it lacks, if the account may change them."""

    # Here, since media.py imports this module.
    from chapisho import media

    # The link belongs to the credit, so it never joins another one.
    missing = {
        name: text
        for name, text in texts.items()
        if not getattr(image, "credit" if name == "credit_url" else name)
    }
    if missing and media.may_edit_texts(access, image):
        for name, text in missing.items():
            setattr(image, name, text)
        image.texts_changed_at = timezone.now()
        image.save(update_fields=[*missing, "texts_changed_at"])
    return image


def lock_for_use(site_id: int, numbers: set[int]) -> set[int]:
    """Lock images that a text is about to show. Returns the numbers of those that exist.

    media.py waits for this lock before it moves any into the trash, and then finds them in use.
    An open editor may still hold one that is there already, which then comes back.
    """

    found = Image.objects.filter(site=site_id, pk__in=numbers)
    known = set(found.select_for_update(no_key=True).values_list("pk", flat=True))
    found.filter(unused_since__isnull=False).update(unused_since=None)
    found.trashed().update(trashed_at=None)
    return known


def mark_processed(sender, file_name: str, new: list, **_kwargs) -> None:
    """Receives picture_processed of django-pictures, once every variant is written."""

    if not new:
        return

    try:
        image = Image.objects.get(file=file_name)
        image.has_variants = True
        # No transaction around it. The receiver of the signal locks the site, and a publication
        # locks the site before the image.
        image.save(update_fields=["has_variants"])
    except Image.DoesNotExist, Image.NotUpdated:
        # It was deleted meanwhile, perhaps before the variants were written.
        for variant in new:
            reconstruct(*variant).delete()


def delete_files(sender, instance: Image, **_kwargs) -> None:
    """Receives post_delete, since deleting a site deletes its images without calling them."""

    transaction.on_commit(lambda: instance.file.delete(save=False))


def picture(image: Image) -> content.Picture:
    """What a page needs to show `image`: the original alone until its variants exist."""

    srcset = ""
    if image.has_variants:
        variants = sorted(
            cast(ImageFile, image.file).get_picture_files_list(), key=lambda variant: variant.width
        )
        srcset = ", ".join(f"{variant.url} {variant.width}w" for variant in variants)
    return content.Picture(
        src=image.file.url,
        width=image.width,
        height=image.height,
        srcset=srcset,
        alt=image.alt,
        credit=image.credit,
        credit_url=image.credit_url,
        texts_changed_at=image.texts_changed_at,
    )


def pictures(site: Site, *contents: Any) -> dict[int, content.Picture]:
    """The images that the contents show, by number. Those of other sites are left out."""

    numbers = set().union(*(content.image_ids(state) for state in contents))
    found = Image.objects.filter(site=site, pk__in=numbers)
    return {image.pk: picture(image) for image in found}


def block_data(picture: content.Picture) -> dict:
    """What the editor needs to draw an image."""

    return {
        "src": picture.src,
        "width": picture.width,
        "height": picture.height,
        "alt": picture.alt,
    }


@site_view(Right.WRITE)
def image_data(request: HttpRequest, access: Access, pk: int) -> JsonResponse:
    """For an image the editor's page did not know, such as one copied from another post."""

    return JsonResponse(block_data(picture(get_object_or_404(access.images(), pk=pk))))


@site_view(Right.WRITE)
@require_POST
def upload_image(request: HttpRequest, access: Access) -> JsonResponse:
    """The editor sends one image per request and receives what its block needs."""

    upload = request.FILES.get("file")
    try:
        if upload is None:
            raise ValidationError(_("The request holds no file."))
        image = store(access, upload)
    except IntegrityError as error:
        raise Http404("The site or the account was deleted meanwhile.") from error
    except ValidationError as error:
        return JsonResponse({"message": " ".join(error.messages)}, status=400)

    return JsonResponse({"image": image.pk} | block_data(picture(image)), status=201)
