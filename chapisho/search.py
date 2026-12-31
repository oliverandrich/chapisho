# SPDX-License-Identifier: AGPL-3.0-or-later
"""The search in the texts of posts and pages, with the full text search of PostgreSQL.

`search_vector` finds the forms of a word, such as "Häuser" for "Haus". `search_text` finds parts
of words, such as "Tür" in "Haustür", with the help of trigrams.
"""

import re
import unicodedata
from dataclasses import dataclass
from functools import reduce
from itertools import islice
from operator import and_, or_

from django.contrib.postgres.search import SearchHeadline, SearchQuery, SearchRank
from django.db.models import Expression, F, Q, QuerySet, Value
from django.db.models.functions import Length, Substr
from django.tasks import task

from chapisho.models import SEARCH_WORDS, Page, PageDraft, Post, PostDraft, Site
from chapisho.search_index import config_of, stored_vector

# A closing quote may be missing while somebody writes.
TERM = re.compile(r'(-?)"([^"]*)(?:"|$)|(\S+)')

# Stand around the words that ts_headline() finds. No keyboard writes them.
START, STOP = "\x02", "\x03"
# How much of a text the list shows.
PASSAGE_WORDS = 24
BEFORE, AFTER = 60, 120


@dataclass
class Term:
    """A word, or several in quotes."""

    text: str
    is_phrase: bool = False
    is_excluded: bool = False

    def as_query(self, config: str) -> SearchQuery:
        kind = "phrase" if self.is_phrase else "plain"
        return SearchQuery(self.text, config=config, search_type=kind)

    def as_condition(self, config: str, prefix: str) -> Q:
        found = Q((f"{prefix}search_vector", self.as_query(config)))
        found |= Q((f"{prefix}search_text__icontains", self.text))
        return ~found if self.is_excluded else found


def read_terms(query: str) -> list[list[Term]]:
    """The terms of a query, in groups with "or" between them."""

    groups: list[list[Term]] = [[]]
    matches = TERM.finditer(unicodedata.normalize("NFC", query))
    for match in islice(matches, SEARCH_WORDS):
        minus, phrase, word = match.groups()
        if phrase is not None:
            term = Term(" ".join(phrase.split()), is_phrase=True, is_excluded=bool(minus))
        elif word.lower() == "or" and groups[-1]:
            groups.append([])
            continue
        else:
            is_excluded = word.startswith("-") and len(word) > 1
            term = Term(word[1:] if is_excluded else word, is_excluded=is_excluded)

        if term.text:
            groups[-1].append(term)
    return [group for group in groups if group]


class Search:
    """A query of somebody, for the entries of a blog in this language.

    It reads the drafts, or with `is_public` what readers see.
    """

    def __init__(self, query: str, language: str, *, is_public: bool = False) -> None:
        self.prefix = "" if is_public else "draft__"
        self.config = config_of(language)
        self.groups = read_terms(query)
        self.wanted = [term for group in self.groups for term in group if not term.is_excluded]

    @property
    def condition(self) -> Q:
        groups = (
            reduce(and_, (term.as_condition(self.config, self.prefix) for term in group))
            for group in self.groups
        )
        return reduce(or_, groups, Q())

    @property
    def any_word(self) -> SearchQuery:
        """Finds each term by itself, since others may be there as parts of words alone."""

        return reduce(or_, (term.as_query(self.config) for term in self.wanted))

    @property
    def rank(self) -> Expression:
        """How well an entry fits, or 0 if it has nothing but parts of words."""

        if not self.wanted:
            return Value(0.0)
        return SearchRank(F(f"{self.prefix}search_vector"), self.any_word)

    def passages(self, found: QuerySet) -> dict[int, list[str]]:
        """The place in each text that fits the query. Every second piece is a found word.

        The title is not part of it, since the list shows it anyway. PostgreSQL leaves out what
        looks like an HTML tag.
        """

        if not self.wanted:
            return {}

        # The text starts with the title.
        text = Substr(f"{self.prefix}search_text", Length(f"{self.prefix}title") + Value(1))
        headline = SearchHeadline(
            text,
            self.any_word,
            config=self.config,
            start_sel=START,
            stop_sel=STOP,
            max_words=PASSAGE_WORDS,
            min_words=PASSAGE_WORDS // 2,
            # Without it, the passage starts with the found word.
            max_fragments=1,
        )
        found = found.order_by()
        passages, others = {}, []
        for pk, passage in found.values_list("pk", headline):
            pieces = re.split(f"{START}(.*?){STOP}", passage, flags=re.DOTALL)
            if len(pieces) > 1:
                passages[pk] = pieces
            else:
                others.append(pk)
        if not others:
            return passages

        # PostgreSQL marks whole words only.
        parts = "|".join(re.escape(term.text) for term in self.wanted)
        for pk, whole in found.filter(pk__in=others).values_list("pk", text):
            if match := re.search(parts, whole, re.IGNORECASE):
                start = whole.rfind(" ", 0, max(match.start() - BEFORE, 0)) + 1
                end = whole.find(" ", match.end() + AFTER)
                passage = whole[start : end if end >= 0 else None]
                passages[pk] = re.split(f"({parts})", passage, flags=re.IGNORECASE)
        return passages


@task
def renew_search(site_pk: int) -> None:
    """Rebuild the search of a blog after a change of its language, whose rules it follows."""

    language = Site.objects.values_list("language", flat=True).get(pk=site_pk)
    vector = stored_vector(language)
    # Not save(), which would read each text and change the date of a draft.
    for model in (Post, Page):
        model.everything.filter(site=site_pk).update(search_vector=vector)
    for model in (PostDraft, PageDraft):
        model.objects.filter(entry__site=site_pk).update(search_vector=vector)
