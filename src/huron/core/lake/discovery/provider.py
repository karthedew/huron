"""Strategy and paging for the memory and indexed discovery providers."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from huron.pkg.paging import InvalidCursor, decode_cursor

if TYPE_CHECKING:
    import uuid

    from huron.core.lake.discovery.models import Query, Results, SearchScope
    from huron.core.security.rbac import Actor
    from huron.pkg.metrics import Metrics


type RankKey = tuple[int, str, str, str]


class Embeddings(Protocol):
    """Return a compatible vector or None when the service is unavailable."""

    @property
    def model(self) -> str:
        """A unique name including the version, preprocessing and dimension."""
        ...

    async def embed(self, text: str) -> tuple[float, ...] | None:
        """Embed approved text."""
        ...


@dataclass(frozen=True, slots=True)
class SearchOptions:
    """Lexical search always runs. A configured provider enables rank fusion."""

    fuzzy: bool = True
    embeddings: Embeddings | None = None
    rrf_k: int = 60
    min_similarity: float = 0.5
    metrics: Metrics | None = None

    def needs_vector(self, query: Query) -> bool:
        """Only text queries that can return collections use embeddings."""
        return bool(self.embeddings and query.text.strip() and query.kind in {None, "collection"})

    async def vector(self, query: Query) -> tuple[float, ...] | None:
        """Do network work without holding a database connection."""
        if self.embeddings and self.needs_vector(query):
            return await self.embeddings.embed(query.text)
        return None


@dataclass(frozen=True, slots=True)
class SearchPage:
    """One authenticated page request. Suggestions have no cursor or embedding."""

    limit: int
    options: SearchOptions
    suggestions: bool = False
    vector: tuple[float, ...] | None = None
    binding: str = ""
    expected: str | None = None
    after: RankKey | None = None

    @classmethod
    def full(
        cls,
        actor: Actor,
        scope: SearchScope,
        query: Query,
        limit: int,
        cursor: str | None,
        options: SearchOptions,
        vector: tuple[float, ...] | None,
    ) -> SearchPage:
        """Bind a full search to its inputs, permissions, ranking version and model."""
        expected, after = _cursor(cursor)
        model = options.embeddings.model if options.embeddings else ""
        inputs = (
            actor.user_id,
            actor.subject,
            actor.authorization_mode,
            scope,
            query,
            "indexed-1",
            options.fuzzy,
            model,
            vector,
            options.rrf_k,
            options.min_similarity,
        )
        binding = hashlib.sha256(repr(inputs).encode()).hexdigest()
        return cls(limit, options, False, vector, binding, expected, after)

    def fingerprint(self, revision: str) -> str:
        """Invalidate a previous page after an input or visible revision changes."""
        stamp = hashlib.sha256((self.binding + revision).encode()).hexdigest()
        if self.expected is not None and stamp != self.expected:
            raise InvalidCursor("the search or its visible records changed")
        return stamp

    def observe(self, count: int, operation: str) -> None:
        """Count candidate rows transferred to the application."""
        if self.options.metrics:
            self.options.metrics.count("search_candidates", count, operation)


class DiscoveryStore(Protocol):
    """Rank only permitted records and return a bounded result."""

    async def organization_id(self, name: str) -> uuid.UUID | None:
        """Resolve the organization in this discovery snapshot before checking access."""
        ...

    async def search(self, scope: SearchScope, query: Query, page: SearchPage) -> Results:
        """Apply grants, states and exact filters before selecting hits or corrections."""
        ...


def _cursor(cursor: str | None) -> tuple[str | None, RankKey | None]:
    if cursor is None:
        return None, None
    match decode_cursor(cursor):
        case (str(stamp), int(score), str(path), str(kind), str(identifier)) if (
            type(score) is int
            and -(2**63) <= score < 2**63
            and "\0" not in path + kind + identifier
        ):
            return stamp, (score, path, kind, identifier)
        case _:
            raise InvalidCursor("the search cursor is invalid")
