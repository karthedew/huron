"""Exact paths first, then names, keywords and descriptions."""

from __future__ import annotations

import re
from bisect import insort
from difflib import get_close_matches

from huron.core.lake.discovery.models import Candidate, Hit, Query, Results
from huron.pkg.paging import encode_cursor

type RankKey = tuple[int, str, str, str]


class Ranking:
    """Rank visible objects with bounded memory independent of catalog size."""

    def __init__(self, query: Query, limit: int, after: RankKey | None) -> None:
        self._query = query
        self._terms = _words(query.text)
        self._limit = limit
        self._after = after
        self._best: list[tuple[RankKey, Hit]] = []
        self._vocabulary: set[str] = set()

    def consider(self, item: Candidate) -> None:
        """Keep a single page plus a lookahead record."""
        if self._query.kind and item.kind != self._query.kind:
            return
        score = _rank(item, self._query.text, self._terms)
        if score is None:
            self._learn(item)
            return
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
            item.description[:300],
            item.state,
            reason,
        )
        insort(self._best, (key, hit), key=lambda pair: pair[0])
        if len(self._best) > self._limit + 1:
            self._best.pop()

    def results(self, stamp: str, drafts_allowed: bool) -> Results:
        """Keep rank ordering across pages and never autocorrect a user's query."""
        cursor = None
        if len(self._best) > self._limit:
            cursor = encode_cursor([stamp, *self._best[self._limit - 1][0]])
        suggestion = None
        if not self._best and self._vocabulary and self._after is None:
            matches = get_close_matches(self._terms[0], self._vocabulary, n=1, cutoff=0.77)
            suggestion = next(iter(matches), None)
        return Results(
            tuple(hit for _, hit in self._best[: self._limit]), cursor, suggestion, drafts_allowed
        )

    def _learn(self, item: Candidate) -> None:
        if len(self._terms) != 1 or self._best or len(self._vocabulary) >= 2048:
            return
        for word in _words(item.title[:200] + " " + item.path):
            if 3 <= len(word) <= 48:
                self._vocabulary.add(word)


def _words(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", text.casefold())


def _rank(item: Candidate, query: str, terms: list[str]) -> tuple[int, str] | None:
    if not query.strip():
        return 4, "Browse"
    path = item.path.casefold()
    q = query.strip().casefold()
    if path == q:
        return 0, "Exact path"
    if item.title.casefold().startswith(q) or path.split(".")[-1].startswith(q):
        return 1, "Name"
    if not terms:
        return None
    words = _words(path + " " + item.title + " " + item.keywords)
    if _contains(words, terms):
        return 2, "Path, title or keywords"
    if _contains(words + _words(item.description), terms):
        return 3, "Description"
    return None


def _contains(words: list[str], terms: list[str]) -> bool:
    return all(any(word.startswith(term) for word in words) for term in terms)
