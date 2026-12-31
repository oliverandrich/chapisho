# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the full text search of PostgreSQL stores about an entry. search.py queries it."""

from django.conf.locale import LANG_INFO
from django.contrib.postgres.search import SearchVector
from django.db.models import F
from django.db.models.expressions import Combinable
from django.db.models.functions import Left

# PostgreSQL refuses a vector of more than a megabyte. Parts of words find what comes later.
INDEXED_LENGTH = 200_000

# The languages with rules in every supported release of PostgreSQL.
CONFIGS = frozenset(
    "arabic armenian basque catalan danish dutch english finnish french german greek hindi"
    " hungarian indonesian irish italian lithuanian nepali norwegian portuguese romanian russian"
    " serbian spanish swedish tamil turkish yiddish".split()
)


def config_of(language: str) -> str:
    """The name of PostgreSQL's rules for a language, or "simple", which compares whole words."""

    # "Norwegian Bokmål" is the name of one of the languages.
    name = LANG_INFO.get(language.partition("-")[0], {}).get("name", "").lower().partition(" ")[0]
    return name if name in CONFIGS else "simple"


def vector_of(language: str, title: Combinable, excerpt: Combinable, text: Combinable):
    """What the database stores in `search_vector`. The title counts most, the text least."""

    config = config_of(language)
    return (
        SearchVector(title, config=config, weight="A")
        + SearchVector(excerpt, config=config, weight="B")
        + SearchVector(Left(text, INDEXED_LENGTH), config=config, weight="C")
    )


def stored_vector(language: str, prefix: str = ""):
    """The same from the columns of a row, for update(). Only migration 0073 has a `prefix`."""

    return vector_of(
        language, *(F(f"{prefix}{name}") for name in ("title", "excerpt", "search_text"))
    )
