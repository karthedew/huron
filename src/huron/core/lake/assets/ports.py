"""Persistence of immutable mappings, descriptions and assertions."""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    import uuid

    from huron.core.lake.assets.models import Asset, ConceptMap, Relationship

__all__ = ["AssetStore"]


class AssetStore(Protocol):
    """Records written under the corresponding schema or catalog authority."""

    async def descriptions(
        self, namespace_id: uuid.UUID, before: uuid.UUID | None, limit: int
    ) -> list[Asset]:
        """Read descriptions in descending id order for the visibility check."""
        ...

    async def edges(
        self, asset_id: uuid.UUID, before: uuid.UUID | None, limit: int
    ) -> list[Relationship]:
        """Read edges in descending id order for the visibility check."""
        ...

    async def mappings(
        self, schema_id: uuid.UUID, before: int | None, limit: int
    ) -> list[ConceptMap]:
        """Read mappings in descending version order for the visibility check."""
        ...

    async def get_mapping(self, mapping_id: uuid.UUID) -> ConceptMap | None:
        """Look up one published version by ID."""
        ...

    async def latest_version(self, schema_id: uuid.UUID) -> int:
        """Return zero for an unmapped schema."""
        ...

    async def insert_mapping(self, mapping: ConceptMap) -> None:
        """Publish a version once. Reject competing publications."""
        ...

    async def get_asset(self, asset_id: uuid.UUID) -> Asset | None:
        """Return an exact description for subsequent authorization."""
        ...

    async def insert_asset(self, asset: Asset) -> None:
        """Add a description without changing earlier descriptions."""
        ...

    async def get_relationship(self, relationship_id: uuid.UUID) -> Relationship | None:
        """Return an assertion for authorization against both endpoints."""
        ...

    async def insert_relationship(self, relationship: Relationship) -> None:
        """Store both endpoints and the original evidence together."""
        ...
