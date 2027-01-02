# SPDX-License-Identifier: AGPL-3.0-or-later
"""Themes that somebody uploads as a ZIP file, each for one site alone.

They may come from anybody. check_file() decides what a theme consists of, and try_out() renders
every kind of page before a site can use it. site_themes.py serves them.
"""

import json
import os
import re
import shutil
import zlib
from collections.abc import Generator
from contextlib import contextmanager
from hashlib import sha256
from io import BytesIO
from pathlib import Path, PurePosixPath
from typing import Any
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import UploadedFile
from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.template.defaultfilters import filesizeformat
from django.utils import timezone
from django.utils.http import content_disposition_header
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST, require_safe
from markupsafe import Markup

from chapisho import content, site_themes, theme, theme_data, theme_styles
from chapisho.forms import UploadThemeForm
from chapisho.models import Installation, Link, Post, Site, UploadedTheme
from chapisho.rights import Access, Right, site_view
from chapisho.studio import look_page

MAX_ZIP = 10 * 1024 * 1024
MAX_UNPACKED = 30 * 1024 * 1024
MAX_FILES = 300

# The templates that blog.py asks for.
PAGES = ("layout", "timeline", "entry", "archive", "photos", "series", "password", "404")
SCRIPTS = (".cjs", ".js", ".mjs", ".ts")
PLUGINS = (".cjs", ".js", ".mjs")
# What may lie beside the folders.
NAMES = (theme.DECLARATION, theme_styles.SOURCE, "LICENSE")
NOTES = (".md", ".txt")
# A file system admits 255 characters.
PART = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.@+-]{0,199}")
NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,49}")
# Liquid ends its messages with a drawing of the place.
PLACE = re.compile(r"-> '(.+?)' (\d+):")

# What a template gets of an image.
PICTURE = {
    "src": "/media/sample.jpg", "srcset": "/media/sample.avif 600w", "width": 1200,
    "height": 800, "alt": "Example", "credit": "Example", "credit_url": "https://example.org/",
}  # fmt: skip

type Files = dict[str, bytes]


def store(site: Site, upload: UploadedFile, *, with_code: bool = False) -> UploadedTheme:
    """The theme in the ZIP file. Raises ValidationError for one that does not work.

    A version of the theme that the blog uses now waits until somebody takes it over.
    """

    files = read_zip(upload)
    if not with_code:
        refuse_code(files)

    name = read_name(files)
    version = version_of(site, files)
    unpack(site, files, version)

    with transaction.atomic():
        # Somebody may choose the theme at the same time.
        present = Site.objects.select_for_update(no_key=True).get(pk=site.pk)
        found, is_new = UploadedTheme.objects.get_or_create(
            site=site, name=name, defaults={"version": version}
        )
        if not is_new:
            if present.theme == name and found.version != version:
                found.waiting = version
                found.save()
            else:
                found.version, found.waiting = version, ""
                found.save()
                forget_images(present, name)
    return found


def refuse_code(files: Files) -> None:
    """Only superadmins may bring code.

    A script could act in the studio for whoever is signed in, if the blog shares its domain.
    With it, the admin of one blog could get at all the others.
    """

    for name in files:
        if name.startswith(f"{theme_styles.PLUGINS}/"):
            text = _(
                "The file %(name)s is a program that would run on the server. Only superadmins may"
                " upload such a theme, once the global administration allows it."
            )
        elif PurePosixPath(name).suffix.lower() in theme.SCRIPTS:
            text = _(
                "The file %(name)s is JavaScript. Only superadmins may upload such a theme, once"
                " the global administration allows it."
            )
        else:
            continue
        raise ValidationError(text % {"name": name})


def forget_images(site: Site, name: str) -> None:
    """Drop the images that the present version of a theme does not ask for any more.

    The studio offers no field for them, and the media page would count them as used.
    """

    stored = site.theme_settings.get(name)
    if not isinstance(stored, dict):
        return

    found = site_themes.load(site, name)
    declared = {each.key for each in found.settings if each.type == "image"}
    # Only an image is stored as a number.
    gone = {key for key, value in stored.items() if type(value) is int} - declared
    if gone:
        site.theme_settings[name] = {key: stored[key] for key in stored.keys() - gone}
        site.save(update_fields=["theme_settings"])


def read_zip(upload: UploadedFile) -> Files:
    """The files of the archive by their paths, without a folder around all of them."""

    if (upload.size or 0) > MAX_ZIP:
        raise ValidationError(
            _("The ZIP file may have %(size)s at most.") % {"size": filesizeformat(MAX_ZIP)}
        )

    try:
        with ZipFile(upload) as archive:
            files = unzip(archive)
    except BadZipFile as error:
        # Also for a damaged file inside, whose checksum differs.
        if "not a zip file" in str(error):
            raise ValidationError(_("This is no ZIP file.")) from error
        raise ValidationError(_("The ZIP file cannot be read.")) from error
    except (EOFError, OSError, RuntimeError, UnicodeError, zlib.error) as error:
        # Such as one with a password, or with the name of a file in no known encoding.
        raise ValidationError(_("The ZIP file cannot be read.")) from error

    tops = {name.partition("/")[0] for name in files}
    if theme.DECLARATION not in files and len(tops) == 1:
        [top] = tops
        files = {name.removeprefix(f"{top}/"): data for name, data in files.items()}
    if theme.DECLARATION not in files:
        raise ValidationError(_("The file theme.json is missing."))

    for name in files:
        check_file(name)
    folders = {str(parent) for name in files for parent in PurePosixPath(name).parents}
    if both := folders & set(files):
        raise not_allowed(min(both))
    return files


def unzip(archive: ZipFile) -> Files:
    # Finder and other programs add files of their own, whose names start with a dot.
    infos = [
        info
        for info in archive.infolist()
        if not info.is_dir()
        and not info.filename.startswith("__MACOSX/")
        and not PurePosixPath(info.filename).name.startswith(".")
    ]
    if len(infos) > MAX_FILES:
        raise ValidationError(_("A theme may have %(count)d files at most.") % {"count": MAX_FILES})

    files: Files = {}
    left = MAX_UNPACKED
    for info in infos:
        if info.compress_type not in (ZIP_DEFLATED, ZIP_STORED):
            raise NotImplementedError
        with archive.open(info) as file:
            # The size in the archive may be a lie.
            files[info.filename] = file.read(left + 1)
        left -= len(files[info.filename])
        if left < 0:
            size = filesizeformat(MAX_UNPACKED)
            raise ValidationError(
                _("The files of a theme may have %(size)s at most.") % {"size": size}
            )
    return files


def not_allowed(name: str) -> ValidationError:
    text = _(
        "The file %(name)s does not belong into a theme. It consists of theme.json, perhaps a"
        " tailwind.css, and the folders templates, locales and assets, with styles, fonts and"
        " images."
    )
    return ValidationError(text % {"name": name})


def check_file(name: str) -> None:
    parts = name.split("/")
    suffix = PurePosixPath(name).suffix.lower()
    match parts:
        case [_file]:
            is_known = name in NAMES or suffix in NOTES
        case ["templates", *_rest]:
            is_known = suffix == ".liquid"
        case ["locales", _file]:
            is_known = suffix == ".json"
        case ["assets", *_rest]:
            is_known = suffix in site_themes.TYPES
        case [theme_styles.PLUGINS, _file]:
            is_known = suffix in PLUGINS
        case _:
            is_known = False
    if suffix in SCRIPTS and not is_known:
        raise ValidationError(
            _("JavaScript belongs into the folder assets and ends in .js or .mjs, unlike %(name)s.")
            % {"name": name}
        )
    if not is_known or not all(PART.fullmatch(part) for part in parts):
        raise not_allowed(name)


def read_name(files: Files) -> str:
    declared = read_json(files, theme.DECLARATION)
    name = declared.get("name")
    if not isinstance(name, str) or not NAME.fullmatch(name):
        raise ValidationError(
            _(
                'The file theme.json needs a "name" of small letters, digits and hyphens, such as'
                ' "my-theme".'
            )
        )
    if name in theme.names():
        text = _('The name "%(name)s" belongs to a theme of Chapisho. Change it in theme.json.')
        raise ValidationError(text % {"name": name})
    return name


def read_json(files: Files, name: str) -> dict[str, Any]:
    try:
        found = json.loads(files[name].decode())
    except (RecursionError, ValueError) as error:
        raise failure(name, error) from error
    if not isinstance(found, dict):
        raise failure(name, _("It must hold an object."))
    if content.UNSTORABLE.search(json.dumps(found, ensure_ascii=False)):
        raise failure(name, _("It holds an invalid character."))
    return found


def failure(name: str, error: object) -> ValidationError:
    return ValidationError(f"{name}: {error}")


def version_of(site: Site, files: Files) -> str:
    # With the site, so that no two of them share a folder.
    found = sha256(str(site.pk).encode())
    for name in sorted(files):
        found.update(sha256(name.encode()).digest() + sha256(files[name]).digest())
    return found.hexdigest()[:32]


def unpack(site: Site, files: Files, version: str) -> None:
    """Write the files into the folder of the version, unless the theme fails."""

    folder = site_themes.folder_of(version)
    new = settings.THEMES_ROOT / f".new-{uuid4().hex}"
    try:
        for name, data in files.items():
            path = new / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        # The layout names the result.
        theme_styles.compile_styles(new)
        try_out(site, files, new, site_themes.address_of(version))

        if folder.exists():
            # Or site_themes.prune() could take it for an old one.
            os.utime(folder)
        else:
            new.rename(folder)
    finally:
        shutil.rmtree(new, ignore_errors=True)


def try_out(site: Site, files: Files, folder: Path, address: str) -> None:
    """Render every kind of page. Raises ValidationError with the file and the line of an error."""

    for name in PAGES:
        if f"templates/{name}.liquid" not in files:
            text = _("The file %(name)s is missing.")
            raise ValidationError(text % {"name": f"templates/{name}.liquid"})
    for name in files:
        if name.startswith("locales/"):
            check_texts(name, read_json(files, name))
    try:
        theme.read_settings(folder / theme.DECLARATION)
        theme.read_posts_per_page(folder / theme.DECLARATION)
    except Exception as error:
        # It holds anything at all in place of what it should.
        raise failure(theme.DECLARATION, error) from error

    found = theme.Theme(folder, address)
    # Also those that no page here uses, such as one below a condition.
    for name in files:
        if name.startswith("templates/"):
            with naming(name):
                template = name.removeprefix("templates/").removesuffix(".liquid")
                found.environment.get_template(template)
    # A template may treat a chosen image and a missing one differently.
    images = {each.key: PICTURE for each in found.settings if each.type == "image"}
    variants = [found.values(None) | shown for shown in ({}, images)]
    with theme_data.localized(site):
        for page, data in sample_pages(site):
            for values in variants if images else variants[:1]:
                with naming(f"templates/{page}.liquid"):
                    found.render(page, data | {"settings": values})


@contextmanager
def naming(name: str) -> Generator[None]:
    """Turn any error into one that names its file, or `name` if the error does not."""

    try:
        yield
    except Exception as error:
        message = content.UNSTORABLE.sub("", str(error))
        if place := PLACE.search(message):
            file, line = f"templates/{place[1]}.liquid", place[2]
            name = _("%(name)s, line %(line)s") % {"name": file, "line": line}
        raise failure(name, message.strip().partition("\n")[0]) from error


def check_texts(name: str, texts: dict[str, Any]) -> None:
    for key, text in texts.items():
        forms = text.values() if isinstance(text, dict) else [text]
        if not all(isinstance(form, str) for form in forms):
            raise failure(name, _('"%(key)s" is no text.') % {"key": key})


def sample_pages(site: Site) -> Generator[tuple[str, dict[str, Any]]]:
    """A page of each kind with everything that it can show, and lists without any post.

    tests/test_theme_uploads.py compares them with real pages.
    """

    now = timezone.now()
    text = Markup("<p>Text</p>")
    link = {"title": "Example", "url": "https://example.org/"}
    icon_link = link | {"icon": "<svg></svg>", "is_profile": True}
    icon = {"src": "/media/sample.png", "width": 192, "height": 192}
    item = link | {"is_current": True}
    links = {place: [icon_link if place == Link.Place.SOCIAL else item] for place in Link.Place}
    frame = {
        "site": theme_data.site_data(site) | {"description": text, "icon": icon, **links},
        "content_for_head": Markup(""),
        "notice": "Example",
    }

    tag = {"name": "Example", "url": "/tag/example/", "description": text}
    author = {
        "name": "Example", "url": "/author/example/", "bio": "Text", "photo": PICTURE["src"],
        "links": [icon_link], "handle": "@example@example.org",
    }  # fmt: skip
    bare_author = author | {"url": "", "bio": "", "photo": "", "links": [], "handle": ""}
    entry = {
        "is_unlisted": False, "is_start_page": False, "title": "Example", "url": "/example/",
        "address": "example", "date": now, "updated": now, "images": [PICTURE],
        "reference": link | {"kind": "reply", "host": "example.org"},
        "author": author,
        "cover": PICTURE | {"caption": "Example"}, "content": text, "lead": "Text",
        "excerpt": "Text", "description": "Text", "share_title": "", "minutes": 2, "tags": [tag],
    }  # fmt: skip
    kinds = [*Post.Kind.values, "page"]
    entries = [entry | {"kind": kind} for kind in kinds]
    # A note has no title, and a photo may have no words at all.
    bare: dict[str, Any] = {
        "title": "",
        "lead": "",
        "excerpt": "",
        "content": Markup(""),
        "tags": [],
    }
    bare |= {"reference": None, "author": None, "cover": None, "images": []}
    entries += [each | bare for each in entries]
    posts = [each for each in entries if each["kind"] != "page"]

    urls = {"newer_url": "/", "older_url": "/page/2/"}
    no_urls = dict.fromkeys(urls)
    home = {"archive_url": "/archive/", "is_blog": False}
    for shown, around in ((posts, urls), (posts, no_urls), ([], no_urls)):
        yield "timeline", frame | home | around | {"posts": shown}
        yield "timeline", frame | home | around | {"posts": shown, "is_blog": True}
        yield "timeline", frame | around | {"posts": shown, "tag": tag, "archive_url": None}
        items = [{key: each[key] for key in ("kind", "title", "url", "date")} for each in shown]
        years = [{"year": now.year, "posts": items}] if items else []
        for person in (author, bare_author):
            yield "timeline", frame | around | {"posts": shown, "author": person}
        yield "archive", frame | around | {"years": years}
        photo = {"image": PICTURE, "title": "Example", "url": entry["url"], "date": now}
        photos = [photo, photo | {"image": PICTURE | {"srcset": "", "alt": ""}}]
        years = [{"year": now.year, "photos": photos}] if shown else []
        yield "photos", frame | around | {"years": years}

    hits = [
        {key: each[key] for key in ("kind", "title", "url", "date")} | {"passage": passage}
        for each in [*posts, entries[len(kinds) - 1] | {"date": None}]
        for passage in (Markup("A <mark>word</mark>"), Markup(""))
    ]
    urls = {"previous_url": "/search/?q=word", "next_url": "/search/?q=word&page=3"}
    found = {"query": "word", "problem": "", "number": 60, "hits": hits} | urls
    nothing = {"query": "word", "problem": "", "number": 0, "hits": []} | dict.fromkeys(urls)
    yield "search", frame | found
    for shown in ({}, {"query": ""}, {"problem": "too_many_searches"}):
        yield "search", frame | nothing | shown

    items = [{key: each[key] for key in ("kind", "title", "url", "date", "lead")} for each in posts]
    series = {"name": "Example", "url": link["url"], "description": text}
    yield "series", frame | {"series": series, "parts": items}

    reply = {
        "name": "Example", "url": link["url"], "title": "Example", "warning": "Example",
        "text": "Text", "date": now, "avatar": PICTURE["src"], "is_own": False, "depth": 0,
        "attachments": 2, "to": "Example", "on": "Mastodon",
    }  # fmt: skip
    person = {"name": "Example", "url": link["url"]}
    mentions = {
        "replies": [reply, reply | {"depth": 1, "is_own": True, "warning": "", "avatar": ""}],
        "networks": [{"name": "Mastodon", "url": link["url"], "likes": 2, "reposts": 1}],
        "likes": [person],
        "reposts": [person],
    }
    for each in entries:
        yield "entry", frame | {"entry": each, "mentions": mentions}
        yield "entry", frame | {"entry": each, "mentions": dict.fromkeys(mentions, [])}
    yield "entry", frame | {"entry": entries[-1] | {"is_start_page": True}}

    for heading in ("protected", "protected_blog"):
        for problem in ("", "wrong_password", "too_many_attempts"):
            form = {"heading": heading, "problem": problem, "action": "/"}
            yield "password", frame | form
    yield "404", frame


def packed(name: str, folder: Path) -> bytes:
    """The files as a ZIP file. A theme of Chapisho gets a name that an upload may have."""

    files = {path.relative_to(folder): path.read_bytes() for path in sorted(folder.rglob("*"))
             if path.is_file()}  # fmt: skip
    if Path(theme_styles.SOURCE) in files:
        # The upload compiles it anew.
        files.pop(Path(theme_styles.RESULT), None)
    if name in theme.names():
        declaration = Path(theme.DECLARATION)
        declared = {"settings": []} | json.loads(files.get(declaration, b"{}"))
        text = json.dumps({"name": f"{name}-copy"} | declared, ensure_ascii=False, indent=4)
        files[declaration] = f"{text}\n".encode()

    buffer = BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
        for path, data in files.items():
            archive.writestr(f"{name}/{path.as_posix()}", data)
    return buffer.getvalue()


@site_view(Right.CHANGE_SITE)
@require_POST
def upload_theme(request: HttpRequest, access: Access) -> HttpResponse:
    form = UploadThemeForm(request.POST, request.FILES)
    if form.is_valid():
        try:
            may_run = access.is_superadmin and Installation.present().allows_theme_code
            found = store(access.site, form.cleaned_data["theme_file"], with_code=may_run)
        except ValidationError as error:
            form.add_error("theme_file", error)
        else:
            text = _("A new version waits.") if found.waiting else _("The theme is uploaded.")
            messages.success(request, text)
            return redirect("look_settings", site=access.site.slug)

    return look_page(request, access, upload_form=form)


@site_view(Right.CHANGE_SITE)
@require_safe
def download_theme(request: HttpRequest, access: Access, name: str) -> HttpResponse:
    if name in theme.names():
        folder = theme.THEMES / name
    else:
        found = get_object_or_404(UploadedTheme, site=access.site, name=name)
        folder = site_themes.folder_of(found.version)
        if not folder.is_dir():
            raise Http404

    response = HttpResponse(packed(name, folder), content_type="application/zip")
    response["Content-Disposition"] = content_disposition_header(True, f"{name}.zip")
    return response


@site_view(Right.CHANGE_SITE)
@require_POST
def take_over_theme(request: HttpRequest, access: Access, name: str) -> HttpResponse:
    """Shows the waiting version of a theme to the readers."""

    with transaction.atomic():
        # The site first, as in store(), or the two could wait for each other.
        present = Site.objects.select_for_update(no_key=True).get(pk=access.site.pk)
        themes = UploadedTheme.objects.select_for_update().exclude(waiting="")
        found = get_object_or_404(themes, site=access.site, name=name)
        found.version, found.waiting = found.waiting, ""
        found.save()
        forget_images(present, name)
        # The new version gets a chance of its own after a failure.
        site = Site.objects.filter(pk=access.site.pk)
        site.filter(theme=name).update(theme_error="")
        site.renew_pages()
    messages.success(request, _("The blog shows the new version."))
    return redirect("look_settings", site=access.site.slug)


@site_view(Right.CHANGE_SITE)
@require_POST
def discard_theme(request: HttpRequest, access: Access, name: str) -> HttpResponse:
    """Forgets the waiting version of a theme."""

    UploadedTheme.objects.filter(site=access.site, name=name).update(waiting="")
    return redirect("look_settings", site=access.site.slug)


@site_view(Right.CHANGE_SITE)
@require_POST
def delete_theme(request: HttpRequest, access: Access, name: str) -> HttpResponse:
    with transaction.atomic():
        # Nobody may choose it meanwhile.
        site = Site.objects.select_for_update(no_key=True).get(pk=access.site.pk)
        found = get_object_or_404(UploadedTheme, site=site, name=name)
        if site.theme == name:
            raise Http404
        found.delete()
        if site.theme_settings.pop(name, None) is not None:
            site.save(update_fields=["theme_settings"])
    return redirect("look_settings", site=site.slug)
