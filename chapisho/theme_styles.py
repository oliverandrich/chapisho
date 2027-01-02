# SPDX-License-Identifier: AGPL-3.0-or-later
"""Compiles the Tailwind CSS of an uploaded theme, once, during the upload.

A plugin or a configuration is JavaScript, which the CLI would run with the rights of Chapisho.
An import and a source may name any file of the server. check() therefore admits a fixed list of
those rules. A plugin of the theme's own is among them if it lies in the folder "plugins", which
theme_uploads.py admits from superadmins alone. The CLI works on a copy of the theme, without the
environment of Chapisho.
"""

import re
import shutil
import subprocess
from collections.abc import Collection
from pathlib import Path
from tempfile import TemporaryDirectory

from django.core.exceptions import ValidationError
from django.utils.translation import gettext as _
from django_tailwind_cli.config import get_config

from chapisho import theme

# In the folder of theme.json, and what it becomes.
SOURCE = "tailwind.css"
RESULT = "assets/tailwind.css"
PLUGINS = "plugins"
# Characters of the source, and bytes of the result.
MAX_SOURCE = 200_000
MAX_RESULT = 5 * 1024 * 1024
SECONDS = 20

# The rules that load something.
LOADS = re.compile(r"@(?:config|import|plugin|reference|source|tailwind)(?![\w-])")
# The CLI drops a comment inside of a name, so that `@plu/**/gin` is a plugin too.
SPLIT = re.compile(r"@[\w-]*(?:/\*|[\\\0])")
# The CLI also takes a source from the condition of `@media`. No usual condition holds a comment,
# a text or an "@", and any of them could hide the source or the end of the condition.
MEDIA = re.compile(r"""@media(?![\w-])[^{;@"'\\]*?(?:source|/\*|[@"'\\])""")
ADMITTED = re.compile(
    r"""
    @import\s+(["'])tailwindcss(?:/(?:preflight|theme|utilities)(?:\.css)?)?\1
        (?:\s+(?:important|layer\([\w.-]+\)|prefix\([a-z]+\)|source\(none\)|theme\([a-z\s]+\)))*\s*;
    | @plugin\s+(["'])@tailwindcss/(?:aspect-ratio|forms|typography)\2\s*[;{]
    | @source\s+(["'])\./templates\3\s*;
    | @tailwind\s+utilities\s*;
    """,
    re.VERBOSE,
)
PLUGIN = re.compile(r"""@plugin\s+(["'])\./plugins/([^"']+)\1\s*[;{]""")
COLORS = re.compile(r"\x1b\[[\d;]*m")
MESSAGE = re.compile(r"Error: (?:\S*/tailwind\.css:(\d+):\d+: )?(.+)")


def check(css: str, plugins: Collection[str] = ()) -> None:
    """Raises ValidationError for a rule that could load anything but Tailwind and `plugins`.

    It also finds one inside of a comment or a text, since the CLI may see their ends elsewhere.
    """

    if len(css) > MAX_SOURCE:
        text = _("%(name)s may have %(count)d characters at most.")
        raise ValidationError(text % {"name": SOURCE, "count": MAX_SOURCE})

    def is_admitted(start: int) -> bool:
        plugin = PLUGIN.match(css, start)
        return bool(ADMITTED.match(css, start) or (plugin and plugin[2] in plugins))

    found = [match for match in LOADS.finditer(css) if not is_admitted(match.start())]
    found += [*SPLIT.finditer(css), *MEDIA.finditer(css)]
    if found:
        start = min(match.start() for match in found)
        text = _(
            "This rule is not allowed: %(rule)s. A theme may import tailwindcss and use its plugins"
            " typography, forms and aspect-ratio. Tailwind finds the templates by itself."
        )
        rule = " ".join(css[start : start + 60].partition("\n")[0].partition(";")[0].split())
        raise failure(text % {"rule": rule}, css.count("\n", 0, start) + 1)


def failure(message: str, line: str | int | None = None) -> ValidationError:
    place = _("%(name)s, line %(line)s") % {"name": SOURCE, "line": line} if line else SOURCE
    return ValidationError(f"{place}: {message}")


def compile_styles(folder: Path) -> None:
    """Write the CSS for the templates of the theme in `folder`, if it has a source for it."""

    source = folder / SOURCE
    if not source.exists():
        return

    try:
        # The CLI gets this text. read_text() has turned each "\r" into a "\n", which ends a name.
        css = source.read_text("utf-8-sig")
    except UnicodeDecodeError as error:
        raise failure(str(error)) from error
    plugins = folder / PLUGINS
    check(css, [path.name for path in plugins.glob("*")])

    # Elsewhere, since the CLI skips files that git ignores, such as THEMES_ROOT in development.
    with TemporaryDirectory() as name:
        copy = Path(name) / "theme"
        shutil.copytree(folder / "templates", copy / "templates")
        if plugins.exists():
            shutil.copytree(plugins, copy / PLUGINS)
        # A script may add classes too. Nothing runs here, since the CLI only searches the text.
        for path in theme.scripts_of(folder):
            place = copy / path.relative_to(folder)
            place.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, place)
        (copy / SOURCE).write_text(css, "utf-8")
        run(copy)
        result = copy / "result.css"
        if result.stat().st_size > MAX_RESULT:
            raise failure(_("The result is too large."))
        (folder / RESULT).parent.mkdir(exist_ok=True)
        shutil.copyfile(result, folder / RESULT)


def run(folder: Path) -> None:
    cli = get_config().cli_path
    if not cli.exists():
        raise ValidationError(
            _("This server cannot compile Tailwind CSS, since its CLI is missing.")
        )

    # Its own environment would hold SECRET_KEY and the address of the database.
    environment = {"HOME": str(folder), "TMPDIR": str(folder), "NO_COLOR": "1"}
    command = [str(cli), "--input", SOURCE, "--output", "result.css", "--minify"]
    try:
        done = subprocess.run(  # noqa: S603
            command, cwd=folder, env=environment, capture_output=True, timeout=SECONDS, check=False
        )
    except subprocess.TimeoutExpired as error:
        raise failure(_("Tailwind takes too long.")) from error

    if done.returncode or not (folder / "result.css").exists():
        text = COLORS.sub("", done.stderr.decode(errors="replace"))
        if "ResolveMessage" in text:
            # The CLI then names a file of its own, whatever is wrong with the plugin.
            text = _(
                "A plugin cannot be loaded. It has a mistake, or it needs a package that is not"
                " part of its file."
            )
            raise failure(text)
        found = MESSAGE.search(text)
        line, message = found.groups() if found else (None, _("Tailwind failed."))
        raise failure(message.strip()[:300], line)
