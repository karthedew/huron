"""Append-only records for local descriptions and relationship evidence."""

from __future__ import annotations

from copy import deepcopy
from typing import TYPE_CHECKING

import asyncpg

from huron.core.lake.assets.models import Asset, ConceptMap, Relationship
from huron.core.lake.errors import VersionConflict
from huron.pkg.errors import Conflict, Invalid

if TYPE_CHECKING:
    import uuid

    from huron.core.metastore.memory import MemoryState
    from huron.core.metastore.rows import Db

__all__ = ["MemoryAssets", "PostgresAssets"]

_INVALID = "check the descriptive record and its references"
_DUPLICATE = "this record ID is already in use"


class MemoryAssets:
    """Keep private copies of mutable documents inside the transaction."""

    def __init__(self, state: MemoryState) -> None:
        self._state = state

    async def descriptions(
        self, namespace_id: uuid.UUID, before: uuid.UUID | None, limit: int
    ) -> list[Asset]:
        """Read descriptions in descending id order for the visibility check."""
        selected = (
            row
            for row in self._state.assets.values()
            if row.namespace_id == namespace_id and (before is None or row.id < before)
        )
        result = sorted(selected, key=lambda row: row.id, reverse=True)[:limit]
        return deepcopy(result)

    async def edges(
        self, asset_id: uuid.UUID, before: uuid.UUID | None, limit: int
    ) -> list[Relationship]:
        """Read edges in descending id order for the visibility check."""
        selected = (
            row
            for row in self._state.relationships.values()
            if asset_id in (row.source_id, row.target_id) and (before is None or row.id < before)
        )
        result = sorted(selected, key=lambda row: row.id, reverse=True)[:limit]
        return deepcopy(result)

    async def mappings(
        self, schema_id: uuid.UUID, before: int | None, limit: int
    ) -> list[ConceptMap]:
        """Read mappings in descending version order for the visibility check."""
        selected = (
            row
            for row in self._state.concept_maps.values()
            if row.schema_id == schema_id and (before is None or row.version < before)
        )
        result = sorted(selected, key=lambda row: row.version, reverse=True)[:limit]
        return deepcopy(result)

    async def get_mapping(self, mapping_id: uuid.UUID) -> ConceptMap | None:
        """Read the specified mapping independently of later publications."""
        return deepcopy(self._state.concept_maps.get(mapping_id))

    async def latest_version(self, schema_id: uuid.UUID) -> int:
        """Return zero until the first mapping for this exact profile."""
        rows = self._state.concept_maps.values()
        return max((row.version for row in rows if row.schema_id == schema_id), default=0)

    async def insert_mapping(self, mapping: ConceptMap) -> None:
        """Enforce one publication per profile and mapping version."""
        if (
            mapping.schema_id not in self._state.schemas
            or not 1 <= mapping.version <= 9007199254740991
            or not mapping.fields
        ):
            raise Invalid(_INVALID)
        rows = self._state.concept_maps
        if mapping.id in rows or any(
            row.schema_id == mapping.schema_id and row.version == mapping.version
            for row in rows.values()
        ):
            raise VersionConflict(await self.latest_version(mapping.schema_id))
        rows[mapping.id] = deepcopy(mapping)

    async def get_asset(self, asset_id: uuid.UUID) -> Asset | None:
        """Read a private copy of the description."""
        return deepcopy(self._state.assets.get(asset_id))

    async def insert_asset(self, asset: Asset) -> None:
        """Snapshot the description without attaching it to a live parent."""
        if (
            asset.mapping_id not in self._state.concept_maps
            or asset.kind not in {"collection", "icechunk", "iceberg"}
            or not asset.level.strip()
            or not asset.reference.strip()
            or not 1 <= asset.revision <= 9007199254740991
        ):
            raise Invalid(_INVALID)
        if asset.id in self._state.assets:
            raise Conflict(_DUPLICATE)
        self._state.assets[asset.id] = deepcopy(asset)

    async def get_relationship(self, relationship_id: uuid.UUID) -> Relationship | None:
        """Read one assertion with its original evidence."""
        return deepcopy(self._state.relationships.get(relationship_id))

    async def insert_relationship(self, relationship: Relationship) -> None:
        """Keep separate assertions, even about the same pair of assets."""
        if (
            relationship.source_id not in self._state.assets
            or relationship.target_id not in self._state.assets
            or relationship.source_id == relationship.target_id
            or relationship.relation not in {"equivalent", "derived_from", "related"}
            or not relationship.evidence.strip()
        ):
            raise Invalid(_INVALID)
        if relationship.id in self._state.relationships:
            raise Conflict(_DUPLICATE)
        self._state.relationships[relationship.id] = deepcopy(relationship)


class PostgresAssets:
    """Use the same connection as the authorization checks and audit writes."""

    def __init__(self, connection: Db) -> None:
        self._db = connection

    async def descriptions(
        self, namespace_id: uuid.UUID, before: uuid.UUID | None, limit: int
    ) -> list[Asset]:
        """Read descriptions in descending id order for the visibility check."""
        rows = await self._db.fetch(
            """select * from huron.assets
               where namespace_id=$1 and ($2::uuid is null or id < $2)
               order by id desc limit $3""",
            namespace_id,
            before,
            limit,
        )
        return [Asset(**row) for row in rows]

    async def edges(
        self, asset_id: uuid.UUID, before: uuid.UUID | None, limit: int
    ) -> list[Relationship]:
        """Read edges in descending id order for the visibility check."""
        rows = await self._db.fetch(
            """select * from (
                   select * from huron.relationships where source_id=$1
                   union all
                   select * from huron.relationships where target_id=$1
               ) edges where ($2::uuid is null or id < $2)
               order by id desc limit $3""",
            asset_id,
            before,
            limit,
        )
        return [Relationship(**row) for row in rows]

    async def mappings(
        self, schema_id: uuid.UUID, before: int | None, limit: int
    ) -> list[ConceptMap]:
        """Read mappings in descending version order for the visibility check."""
        rows = await self._db.fetch(
            """select * from huron.concept_maps
               where schema_id=$1 and ($2::bigint is null or version < $2)
               order by version desc limit $3""",
            schema_id,
            before,
            limit,
        )
        return [ConceptMap(**row) for row in rows]

    async def get_mapping(self, mapping_id: uuid.UUID) -> ConceptMap | None:
        """Read the mapping by its permanent ID."""
        row = await self._db.fetchrow("select * from huron.concept_maps where id=$1", mapping_id)
        return ConceptMap(**row) if row else None

    async def latest_version(self, schema_id: uuid.UUID) -> int:
        """Read the version using the schema and version index."""
        version = await self._db.fetchval(
            "select max(version) from huron.concept_maps where schema_id=$1", schema_id
        )
        return int(version or 0)

    async def insert_mapping(self, mapping: ConceptMap) -> None:
        """Keep the transaction readable when another publisher wins."""
        status = await self._insert(
            "insert into huron.concept_maps (id,schema_id,version,fields,created_at,created_by)"
            " values ($1,$2,$3,$4,$5,$6) on conflict do nothing",
            mapping.id,
            mapping.schema_id,
            mapping.version,
            mapping.fields,
            mapping.created_at,
            mapping.created_by,
        )
        if status != "INSERT 0 1":
            raise VersionConflict(await self.latest_version(mapping.schema_id))

    async def get_asset(self, asset_id: uuid.UUID) -> Asset | None:
        """Read the description and original resource IDs."""
        row = await self._db.fetchrow("select * from huron.assets where id=$1", asset_id)
        return Asset(**row) if row else None

    async def insert_asset(self, asset: Asset) -> None:
        """Retain the original mapping and collection version or binding revision."""
        await self._insert(
            "insert into huron.assets (id,catalog_id,namespace_id,kind,level,reference,"
            "revision,mapping_id,metadata,created_at,created_by)"
            " values ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11)",
            asset.id,
            asset.catalog_id,
            asset.namespace_id,
            asset.kind,
            asset.level,
            asset.reference,
            asset.revision,
            asset.mapping_id,
            asset.metadata,
            asset.created_at,
            asset.created_by,
        )

    async def get_relationship(self, relationship_id: uuid.UUID) -> Relationship | None:
        """Read the assertion for subsequent checks on both endpoints."""
        row = await self._db.fetchrow(
            "select * from huron.relationships where id=$1", relationship_id
        )
        return Relationship(**row) if row else None

    async def insert_relationship(self, relationship: Relationship) -> None:
        """Record the endpoints, author and evidence together."""
        await self._insert(
            "insert into huron.relationships (id,source_id,target_id,relation,evidence,"
            "created_at,created_by) values ($1,$2,$3,$4,$5,$6,$7)",
            relationship.id,
            relationship.source_id,
            relationship.target_id,
            relationship.relation,
            relationship.evidence,
            relationship.created_at,
            relationship.created_by,
        )

    async def _insert(self, sql: str, *values: object) -> str:
        try:
            return await self._db.execute(sql, *values)
        except asyncpg.UniqueViolationError as error:
            raise Conflict(_DUPLICATE) from error
        except (asyncpg.CheckViolationError, asyncpg.ForeignKeyViolationError) as error:
            raise Invalid(_INVALID) from error
