"""Persistence port for the schema registry."""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    import uuid
    from collections.abc import Sequence

    from huron.core.lake.schemas.models import SchemaEntry, SchemaIdentity, SchemaUsage

__all__ = ["SchemaStore"]


class SchemaStore(Protocol):
    """Reads and writes registry entries."""

    async def insert(self, entry: SchemaEntry) -> None:
        """Store a new entry."""
        ...

    async def get(self, schema_id: uuid.UUID) -> SchemaEntry | None:
        """The entry with ``schema_id``."""
        ...

    async def identity(self, schema_id: uuid.UUID) -> SchemaIdentity | None:
        """Read a version and its scope without transferring the schema document."""
        ...

    async def latest(self, organization_id: uuid.UUID | None, name: str) -> SchemaEntry | None:
        """The highest version of ``name`` in the scope."""
        ...

    async def usage(self, schema_id: uuid.UUID) -> SchemaUsage:
        """Count the catalogs, pins and children that refer directly to this version."""
        ...

    async def list(
        self,
        organization_id: uuid.UUID | None,
        after: tuple[str, int] | None,
        limit: int,
        filter_name: str | None = None,
        latest: bool = False,
    ) -> Sequence[SchemaEntry]:
        """Entries of one scope sorted by name, then version descending."""
        ...
