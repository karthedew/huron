"""Resolve immutable profiles, scope new assignments and compose collection rules."""

from __future__ import annotations

from collections import OrderedDict
from typing import TYPE_CHECKING, Any

from huron.core.lake.schemas.errors import SchemaScope
from huron.core.lake.schemas.models import BASE_SCHEMA_NAME
from huron.pkg.errors import NotFound
from huron.schema.composition import SchemaIncompatible, compose, resolve_chain
from huron.schema.validator import Problem, Validator

if TYPE_CHECKING:
    import uuid

    from huron.core.lake.schemas.models import SchemaEntry
    from huron.core.lake.schemas.ports import SchemaStore

__all__ = ["SchemaResolver", "check_lineage"]

_CACHE_SIZE = 512


class SchemaResolver:
    """Resolves entries to composed documents; entries are immutable, so results are cached."""

    def __init__(self) -> None:
        self._cache: OrderedDict[uuid.UUID, dict[str, Any]] = OrderedDict()

    async def for_assignment(
        self, store: SchemaStore, organization_id: uuid.UUID, schema_id: uuid.UUID | None
    ) -> SchemaEntry:
        """Check a new catalog assignment or pin. An omitted catalog version uses the default."""
        if schema_id is None:
            base = await _local_root(store, organization_id) or await store.latest(
                None, BASE_SCHEMA_NAME
            )
            if base is None:
                raise NotFound("the base schema is not installed", {"schema": BASE_SCHEMA_NAME})
            return base
        entry = await store.get(schema_id)
        if entry is None:
            raise NotFound("schema not found", {"schema": str(schema_id)})
        if entry.organization_id not in (None, organization_id):
            raise SchemaScope("select a schema of this organization", {"schema": str(schema_id)})
        await check_lineage(store, organization_id, entry)
        return entry

    async def resolve(self, store: SchemaStore, schema_id: uuid.UUID) -> dict[str, Any]:
        """The composed document of ``schema_id`` and every entry it extends."""
        cached = self._cache.get(schema_id)
        if cached is not None:
            self._cache.move_to_end(schema_id)
            return cached
        chain: list[dict[str, Any]] = []
        current: uuid.UUID | None = schema_id
        while current is not None:
            entry = await store.get(current)
            if entry is None:
                raise NotFound("schema not found", {"schema": str(current)})
            chain.append(entry.document)
            current = entry.extends_id
        resolved = resolve_chain(list(reversed(chain)))
        self._cache[schema_id] = resolved
        if len(self._cache) > _CACHE_SIZE:
            self._cache.popitem(last=False)
        return resolved

    async def for_collection(
        self,
        store: SchemaStore,
        catalog_schema_id: uuid.UUID,
        override: dict[str, Any] | None,
        schema_id: uuid.UUID | None = None,
    ) -> dict[str, Any]:
        """Compose catalog, pinned registry version and inline override in that order."""
        base = await self.resolve(store, catalog_schema_id)
        if schema_id is None:
            return base if override is None else compose(base, override)
        pinned = await self.resolve(store, schema_id)
        combined = compose(base, pinned)
        result = compose(combined, override) if override is not None else combined
        # A pin may add constraints, but cannot weaken a catalog or registry constraint.
        return {**result, "allOf": [base, pinned]}

    async def problems(
        self,
        store: SchemaStore,
        catalog_schema_id: uuid.UUID,
        override: dict[str, Any] | None,
        metadata: dict[str, Any],
        schema_id: uuid.UUID | None = None,
    ) -> list[Problem]:
        """Validation problems of ``metadata`` against the collection's schema."""
        try:
            document = await self.for_collection(store, catalog_schema_id, override, schema_id)
        except SchemaIncompatible as error:
            return [
                Problem(
                    "/",
                    f"the collection schemas are incompatible: {error.message}",
                    "schema_incompatible",
                )
            ]
        return Validator(document).validate(metadata)


async def check_lineage(store: SchemaStore, organization_id: uuid.UUID, entry: SchemaEntry) -> None:
    """Keep new references within the organization after it adopts a local root."""
    if not await _local_root(store, organization_id):
        return
    while entry.organization_id == organization_id and entry.extends_id:
        parent = await store.get(entry.extends_id)
        if parent is None:
            raise NotFound("parent schema not found", {"schema": str(entry.extends_id)})
        entry = parent
    if entry.organization_id != organization_id:
        raise SchemaScope("select a schema with all parents in this organization", {})


async def _local_root(store: SchemaStore, organization_id: uuid.UUID) -> SchemaEntry | None:
    """Return the organization's installed root, ignoring legacy children with the same name."""
    entry = await store.latest(organization_id, BASE_SCHEMA_NAME)
    return entry if entry and entry.extends_id is None else None
