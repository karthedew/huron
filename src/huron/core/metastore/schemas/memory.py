"""In-memory schema registry."""

from __future__ import annotations

from copy import deepcopy
from itertools import groupby
from typing import TYPE_CHECKING

from huron.core.lake.errors import NameTaken
from huron.core.lake.schemas.models import SchemaIdentity, SchemaUsage

if TYPE_CHECKING:
    import uuid
    from collections.abc import Sequence

    from huron.core.lake.schemas.models import SchemaEntry
    from huron.core.metastore.memory import MemoryState

__all__ = ["MemorySchemas"]


class MemorySchemas:
    """Registry entries in a :class:`MemoryState`."""

    def __init__(self, state: MemoryState) -> None:
        self._state = state

    async def insert(self, entry: SchemaEntry) -> None:
        """Store a new entry."""
        if any(
            e.organization_id == entry.organization_id
            and e.name == entry.name
            and e.version == entry.version
            for e in self._state.schemas.values()
        ):
            raise NameTaken(f"{entry.name} v{entry.version} exists", {"name": entry.name})
        self._state.schemas[entry.id] = deepcopy(entry)

    async def get(self, schema_id: uuid.UUID) -> SchemaEntry | None:
        """The entry with ``schema_id``."""
        return deepcopy(self._state.schemas.get(schema_id))

    async def identity(self, schema_id: uuid.UUID) -> SchemaIdentity | None:
        """Read a version and its scope without transferring the schema document."""
        entry = self._state.schemas.get(schema_id)
        return (
            None
            if entry is None
            else SchemaIdentity(entry.id, entry.organization_id, entry.version)
        )

    async def latest(self, organization_id: uuid.UUID | None, name: str) -> SchemaEntry | None:
        """The highest version of ``name``."""
        versions = sorted(
            (
                e
                for e in self._state.schemas.values()
                if e.organization_id == organization_id and e.name == name
            ),
            key=lambda e: e.version,
        )
        return deepcopy(versions[-1]) if versions else None

    async def usage(self, schema_id: uuid.UUID) -> SchemaUsage:
        """Count direct references to a version."""
        return SchemaUsage(
            catalogs=sum(c.schema_id == schema_id for c in self._state.catalogs.values()),
            pins=sum(c.schema_id == schema_id for c in self._state.collections.values()),
            children=sum(s.extends_id == schema_id for s in self._state.schemas.values()),
        )

    async def list(
        self,
        organization_id: uuid.UUID | None,
        after: tuple[str, int] | None,
        limit: int,
        filter_name: str | None = None,
        latest: bool = False,
    ) -> Sequence[SchemaEntry]:
        """Entries sorted by name, then version descending."""
        rows = sorted(
            (
                e
                for e in self._state.schemas.values()
                if e.organization_id == organization_id
                and (filter_name is None or e.name == filter_name)
            ),
            key=lambda e: (e.name, -e.version),
        )
        if latest:
            rows = [next(group) for _, group in groupby(rows, key=lambda row: row.name)]
        if after is not None:
            rows = [e for e in rows if (e.name, -e.version) > (after[0], -after[1])]
        return deepcopy(rows[:limit])
