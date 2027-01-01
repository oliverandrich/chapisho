# SPDX-License-Identifier: AGPL-3.0-or-later
"""Colors for the code in posts and pages. Pygments finds the parts, and a theme colors them."""

import time
from functools import lru_cache
from itertools import groupby

from django.utils.html import format_html, format_html_join
from django.utils.safestring import SafeString
from pygments.lexers import get_all_lexers, get_lexer_by_name
from pygments.token import Token

# The limits for one post or page, and for one block of code in it.
MAX_CODE = 25_000
MAX_BLOCK = 6_000
MAX_SECONDS = 0.25

# The clock stops a lexer between two tokens only. A hostile text can make one token slow, and
# its time grows with the square of the length. MAX_BLOCK keeps that below a second.
# tests/test_highlighting.py checks each language in this list.
LANGUAGES = {
    "bash": "Bash",
    "c": "C",
    "caddyfile": "Caddyfile",
    "clojure": "Clojure",
    "cpp": "C++",
    "csharp": "C#",
    "css": "CSS",
    "dart": "Dart",
    "diff": "Diff",
    "docker": "Dockerfile",
    "elixir": "Elixir",
    "erlang": "Erlang",
    "fish": "Fish",
    "go": "Go",
    "graphql": "GraphQL",
    "haskell": "Haskell",
    "html": "HTML",
    "html+django": "Django template",
    "http": "HTTP",
    "ini": "INI",
    "java": "Java",
    "javascript": "JavaScript",
    "json": "JSON",
    "jsx": "JSX",
    "julia": "Julia",
    "kotlin": "Kotlin",
    "latex": "LaTeX",
    "less": "Less",
    "liquid": "Liquid",
    "lua": "Lua",
    "make": "Makefile",
    "markdown": "Markdown",
    "nginx": "Nginx",
    "nix": "Nix",
    "objective-c": "Objective-C",
    "perl": "Perl",
    "php": "PHP",
    "postgresql": "PostgreSQL",
    "powershell": "PowerShell",
    "python": "Python",
    "r": "R",
    "ruby": "Ruby",
    "rust": "Rust",
    "scala": "Scala",
    "scss": "SCSS",
    "sql": "SQL",
    "swift": "Swift",
    "terraform": "Terraform",
    "toml": "TOML",
    "tsx": "TSX",
    "typescript": "TypeScript",
    "vim": "Vim script",
    "vue": "Vue",
    "xml": "XML",
    "yaml": "YAML",
    "zig": "Zig",
}

# The first state of these lexers looks for whole heads of functions, which takes a hostile text
# minutes. The next one finds the same parts, except that it does not tell functions apart.
C_FAMILY = {"c", "cpp", "objective-c"}
C_STATE = ("statement",)

# Other names, such as "py". Pygments has lexers for the tags of Django alone, without the HTML.
ALIASES = {
    alias: language
    for _name, aliases, _files, _types in get_all_lexers(plugins=False)
    for language in LANGUAGES.keys() & set(aliases)
    for alias in aliases
} | {"django": "html+django", "jinja": "html+django"}

# The first match counts. A theme needs a color for these few kinds only.
PARTS = [
    (Token.Comment.Preproc, "keyword"),
    (Token.Comment, "comment"),
    (Token.Generic.Prompt, "comment"),
    (Token.Keyword.Constant, "number"),
    (Token.Keyword, "keyword"),
    (Token.Operator.Word, "keyword"),
    (Token.Literal.String, "string"),
    (Token.Literal, "number"),
    (Token.Name.Attribute, "attribute"),
    (Token.Name.Variable, "attribute"),
    (Token.Name.Class, "name"),
    (Token.Name.Decorator, "name"),
    (Token.Name.Function, "name"),
    (Token.Name.Tag, "name"),
    (Token.Generic.Heading, "name"),
    (Token.Generic.Subheading, "name"),
    (Token.Generic.Inserted, "inserted"),
    (Token.Generic.Deleted, "deleted"),
]
KINDS = {kind for _token, kind in PARTS}


def kind_of(token) -> str:
    return next((kind for parent, kind in PARTS if token in parent), "")


def find_tokens(code: str, language: str) -> list[tuple] | None:
    """The tokens of the code, or None if finding them takes too long."""

    options = {"stripnl": False, "ensurenl": False}
    if language == "php":
        # Code in a text often starts without the tag.
        options["startinline"] = "<?" not in code

    lexer = get_lexer_by_name(language, **options)
    if language in C_FAMILY:
        found = ((kind, text) for _at, kind, text in lexer.get_tokens_unprocessed(code, C_STATE))
    else:
        found = lexer.get_tokens(code)

    start, tokens = time.thread_time(), []
    for token in found:
        tokens.append(token)
        if time.thread_time() - start > MAX_SECONDS:
            return None
    return tokens


def find_parts(code: str, language: str) -> list[tuple[str, str]] | None:
    """The kind and the text of each part, or None if the code stays plain."""

    known = ALIASES.get(language)
    if known is None or len(code) > MAX_BLOCK:
        return None

    tokens = find_tokens(code, known)
    if tokens is None:
        return None

    groups = groupby(tokens, lambda token: kind_of(token[0]))
    return [(kind, "".join(text for _token, text in group)) for kind, group in groups]


# Every view of a page renders it again. This keeps slow code from costing its time each time.
@lru_cache(maxsize=256)
def highlight(code: str, language: str) -> SafeString | None:
    """The code with a class around each part, or None if it stays plain."""

    parts = find_parts(code, language)
    if parts is None:
        return None

    return format_html_join(
        "",
        "{}",
        (
            (format_html('<span class="code-{}">{}</span>', kind, text) if kind else text,)
            for kind, text in parts
        ),
    )


class Highlighter:
    """Highlights the code of one post or page, within a limit for all of it."""

    def __init__(self) -> None:
        self.characters = MAX_CODE
        self.seconds = MAX_SECONDS

    def highlight(self, code: str, language: str) -> SafeString | None:
        known = ALIASES.get(language)
        length = len(code)
        if known is None or length > min(self.characters, MAX_BLOCK) or self.seconds < 0:
            return None

        start = time.thread_time()
        html = highlight(code, known)
        self.characters -= length
        self.seconds -= time.thread_time() - start
        return html
