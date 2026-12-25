# SPDX-License-Identifier: AGPL-3.0-or-later
import contextlib
import gettext
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from django.conf import settings
from django.core.management import call_command
from django.test import SimpleTestCase
from django.utils import translation

from tests.utils import PACKAGE

SOURCES = Path(settings.BASE_DIR, PACKAGE)
CATALOGUE = Path("locale", "de", "LC_MESSAGES", "django.po")

# Texts that are the same in German.
SAME = {"Admin", "Superadmin", "Passkeys", "Name", "Domain", "Domains", "Team", "Status", "Details"}


def messages(source: Path) -> dict[str, str]:
    """Every text of a catalogue with its translation, "" for a missing or a fuzzy one."""

    # msgfmt skips fuzzy and empty entries. msgen fills the empty ones with the text itself.
    certain = subprocess.run(
        ["msgattrib", "--clear-fuzzy", source], check=True, capture_output=True
    ).stdout
    filled = subprocess.run(["msgen", "-"], check=True, input=certain, capture_output=True).stdout
    texts = compiled(filled)
    return dict.fromkeys(texts, "") | compiled(source.read_bytes())


def compiled(source: bytes) -> dict[str, str]:
    with TemporaryDirectory() as directory:
        target = Path(directory, "django.mo")
        subprocess.run(["msgfmt", "-o", target, "-"], check=True, input=source)
        with target.open("rb") as file:
            catalogue = gettext.GNUTranslations(file)._catalog  # ty: ignore[missing-attribute]
    # A plural text has a tuple as its key.
    return {
        key if isinstance(key, str) else key[0]: value for key, value in catalogue.items() if key
    }


class GermanTest(SimpleTestCase):
    def test_empty_and_fuzzy_translations_count_as_missing(self):
        with TemporaryDirectory() as directory:
            source = Path(directory, "django.po")
            source.write_text(
                'msgid ""\nmsgstr "Content-Type: text/plain; charset=UTF-8\\n"\n\n'
                'msgid "Yes"\nmsgstr "Ja"\n\n'
                'msgid "No"\nmsgstr ""\n\n'
                '#, fuzzy\nmsgid "Perhaps"\nmsgstr "Ja"\n'
            )
            self.assertEqual(messages(source), {"Yes": "Ja", "No": "", "Perhaps": ""})

    def test_every_text_of_the_project_is_translated(self):
        # makemessages rewrites the catalogue, so it runs in a copy.
        with TemporaryDirectory() as directory:
            copy = Path(directory, PACKAGE)
            shutil.copytree(SOURCES, copy, ignore=shutil.ignore_patterns("__pycache__", "static"))
            with contextlib.chdir(copy):
                call_command("makemessages", locale=["de"], no_obsolete=True, verbosity=0)
            texts = messages(copy / CATALOGUE)

        with translation.override("de"):
            # ithibati and Django bring translations of their own texts along.
            missing = {
                text
                for text, translated in texts.items()
                if not translated and translation.gettext(text) == text
            }
        self.assertGreater(len(texts), 100)
        self.assertEqual(missing - SAME, set())
