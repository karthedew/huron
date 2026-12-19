"""Search parameters, permissions and results."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import uuid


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
    facets: bool = False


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
    asset_kind: str | None = None
    level: str | None = None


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
    asset_kind: str | None = None
    level: str | None = None


@dataclass(frozen=True, slots=True)
class Results:
    """A stable page and an optional spelling alternative from visible terms."""

    items: tuple[Hit, ...]
    next_cursor: str | None
    suggestion: str | None
    drafts_allowed: bool
    facets: tuple[tuple[str, int], ...] = ()
