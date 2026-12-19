"""Exact paths first, then names, keywords and descriptions."""

from __future__ import annotations

import re
import unicodedata
from bisect import insort
from collections import Counter
from difflib import get_close_matches
from typing import TYPE_CHECKING

from huron.core.lake.discovery.models import Candidate, Hit, Query, Results
from huron.pkg.paging import encode_cursor

if TYPE_CHECKING:
    from huron.core.lake.discovery.provider import RankKey


class Ranking:
    """Rank visible objects with bounded memory independent of catalog size."""

    def __init__(
        self,
        query: Query,
        limit: int,
        after: RankKey | None,
        *,
        suggestions: bool = False,
        fuzzy: bool = True,
    ) -> None:
        self._query = query
        self._suggestions = suggestions
        self._fuzzy = fuzzy and not suggestions
        self._terms = words_of(query.text)
        self._limit = limit
        self._after = after
        self._best: list[tuple[RankKey, Hit]] = []
        self._facets: Counter[str] = Counter()
        self._vocabulary: set[str] = set()

    def consider(self, item: Candidate) -> None:
        """Keep a single page plus a lookahead record."""
        if self._query.kind and item.kind != self._query.kind:
            return
        score = _rank(item, self._query.text, self._terms, self._suggestions)
        if score is None:
            if self._fuzzy:
                self._learn(item)
            return
        if self._query.facets:
            self._facets[item.kind] += 1
        rank, reason = score
        key = (rank, item.path, item.kind, str(item.id))
        if self._after is not None and key <= self._after:
            return
        hit = Hit(
            item.id,
            item.kind,
            item.catalog,
            item.path,
            item.title[:200],
            "" if self._suggestions else item.description[:300],
            item.state,
            reason,
            item.asset_kind,
            item.level,
        )
        insort(self._best, (key, hit), key=lambda pair: pair[0])
        if len(self._best) > self._limit + 1:
            self._best.pop()

    def results(self, stamp: str, drafts_allowed: bool) -> Results:
        """Keep rank ordering across pages and never autocorrect a user's query."""
        cursor = None
        if not self._suggestions and len(self._best) > self._limit:
            cursor = encode_cursor([stamp, *self._best[self._limit - 1][0]])
        suggestion = None
        if not self._best and self._vocabulary and self._after is None:
            matches = get_close_matches(self._terms[0], self._vocabulary, n=1, cutoff=0.77)
            suggestion = next(iter(matches), None)
        return Results(
            tuple(hit for _, hit in self._best[: self._limit]),
            cursor,
            suggestion,
            drafts_allowed,
            tuple(sorted(self._facets.items())),
        )

    def _learn(self, item: Candidate) -> None:
        if len(self._terms) != 1 or self._best or len(self._vocabulary) >= 2048:
            return
        for word in words_of(item.title[:200] + " " + item.path):
            if 3 <= len(word) <= 48:
                self._vocabulary.add(word)


def normalized(text: str) -> str:
    """Normalize compatibility forms before matching Unicode words."""
    return unicodedata.normalize("NFKC", text).casefold()


def words_of(text: str) -> list[str]:
    """Treat identifiers and punctuation as sequences of alphanumeric words."""
    return re.findall(r"[^\W_]+", normalized(text))


def _rank(
    item: Candidate, query: str, terms: list[str], suggestions: bool
) -> tuple[int, str] | None:
    if not query.strip():
        return 4, "Browse"
    path = normalized(item.path)
    q = normalized(query.strip())
    if path == q:
        return 0, "Exact path"
    if _prefix(item.title, path, q, suggestions):
        return 1, "Name"
    if not terms:
        return None
    words = words_of(path + " " + item.title)
    if suggestions:
        return (2, "Path or title") if _contains(words, terms) else None
    words += words_of(item.keywords)
    if _contains(words, terms):
        return 2, "Path, title or keywords"
    if _contains(words + words_of(item.description), terms):
        return 3, "Description"
    return None


def _prefix(title: str, path: str, text: str, suggestions: bool) -> bool:
    return (
        normalized(title).startswith(text)
        or path.rsplit(".", 1)[-1].startswith(text)
        or (suggestions and path.startswith(text))
    )


def _contains(words: list[str], terms: list[str]) -> bool:
    return all(any(word.startswith(term) for word in words) for term in terms)
