"""Search parameters, permissions and results."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    import uuid
    from collections.abc import AsyncIterator


@dataclass(frozen=True, slots=True)
class Query:
    """One organization, with optional catalog, object kind and exact label filters."""

    organization: str
    text: str = ""
    catalog: str | None = None
    kind: str | None = None
    labels: tuple[tuple[str, str], ...] = ()
    drafts: bool = False
    schema_id: uuid.UUID | None = None


@dataclass(frozen=True, slots=True)
class SearchScope:
    """None permits all catalogs of this organization. An empty tuple permits none."""

    organization_id: uuid.UUID
    catalogs: tuple[uuid.UUID, ...] | None
    drafts: tuple[uuid.UUID, ...] | None
    include_schemas: bool


@dataclass(frozen=True, slots=True)
class Candidate:
    """The searchable projection of one visible object."""

    id: uuid.UUID
    version: int
    kind: str
    catalog: str
    path: str
    title: str
    description: str = ""
    state: str = ""
    keywords: str = ""


class DiscoveryStore(Protocol):
    """Supply visible fields only. Apply grants and exact labels before ranking."""

    def candidates(self, scope: SearchScope, query: Query) -> AsyncIterator[Candidate]:
        """Stream authorized candidates in stable ID order."""
        ...


@dataclass(frozen=True, slots=True)
class Hit:
    """A match with a bounded excerpt. Clients build their own navigation links."""

    id: uuid.UUID
    kind: str
    catalog: str
    path: str
    title: str
    excerpt: str
    state: str
    reason: str


@dataclass(frozen=True, slots=True)
class Results:
    """A stable page and an optional spelling alternative from visible terms."""

    items: tuple[Hit, ...]
    next_cursor: str | None
    suggestion: str | None
    drafts_allowed: bool
