"""The bounded fields of an organization search response."""

import uuid

from pydantic import BaseModel

__all__ = ["DiscoveryOut", "MatchOut"]


class MatchOut(BaseModel):
    """A single visible search match."""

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


class DiscoveryOut(BaseModel):
    """One ranked page and its optional spelling suggestion."""

    items: list[MatchOut]
    next_cursor: str | None
    suggestion: str | None
    drafts_allowed: bool
    facets: dict[str, int] | None = None
