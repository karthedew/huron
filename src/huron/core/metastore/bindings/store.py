"""Conditional writes and exclusive native targets for both transaction adapters."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

import asyncpg

from huron.core.lake.bindings.models import Binding, NativeTarget
from huron.core.lake.errors import VersionConflict
from huron.pkg.errors import Conflict, Invalid

if TYPE_CHECKING:
    import uuid

    from huron.core.metastore.memory import MemoryState
    from huron.core.metastore.rows import Db

__all__ = ["MemoryBindings", "PostgresBindings"]

_OCCUPIED = "the Polaris target is already linked"
_PARENT = "the binding must belong to this catalog"


class MemoryBindings:
    """Keep claims in the working copy of the transaction."""

    def __init__(self, state: MemoryState) -> None:
        self._state = state

    async def get(self, catalog_id: uuid.UUID, namespace_id: uuid.UUID | None = None) -> Binding:
        """Keep a removed claim's revision until the local resource disappears."""
        row = self._state.bindings.get(namespace_id or catalog_id)
        if row and row.catalog_id == catalog_id and row.namespace_id == namespace_id:
            return row
        return Binding(catalog_id, namespace_id)

    async def resolve(
        self, deployment: str, realm: str, catalog: str, namespace: tuple[str, ...]
    ) -> Binding | None:
        """Match ordered components without parsing or joining them."""
        address = deployment, realm, catalog, namespace
        matches = [
            row
            for row in self._state.bindings.values()
            if (target := row.target) is not None
            and (target.deployment, target.realm, target.catalog, target.namespace) == address
        ]
        return matches[0] if len(matches) == 1 else None

    async def save(self, binding: Binding, expected: int) -> None:
        """Check local membership, revision and native uniqueness before writing."""
        _validate(binding, expected)
        current = await self.get(binding.catalog_id, binding.namespace_id)
        if current.revision != expected:
            raise VersionConflict(current.revision)
        if binding.catalog_id not in self._state.catalogs:
            raise Invalid(_PARENT)
        if binding.namespace_id is not None:
            ns = self._state.namespaces.get(binding.namespace_id)
            if ns is None or ns.catalog_id != binding.catalog_id:
                raise Invalid(_PARENT)
        if binding.target and self._occupied(binding):
            raise Conflict(_OCCUPIED)
        self._state.bindings[binding.resource_id] = replace(binding, parent_revision=None)

    async def has_children(self, binding: Binding) -> bool:
        """Find an immediate logical child with a current native claim."""
        return any(
            row.target is not None
            and row.catalog_id == binding.catalog_id
            and row.namespace_id is not None
            and self._state.namespaces[row.namespace_id].parent_id == binding.namespace_id
            for row in self._state.bindings.values()
        )

    def _occupied(self, binding: Binding) -> bool:
        target = binding.target
        assert target is not None
        for row in self._state.bindings.values():
            other = row.target
            if row.resource_id == binding.resource_id or other is None:
                continue
            if (other.deployment, other.realm) != (target.deployment, target.realm):
                continue
            if other.identity == target.identity or (other.catalog, other.namespace) == (
                target.catalog,
                target.namespace,
            ):
                return True
        return False


class PostgresBindings:
    """Order writes per resource and let both unique constraints arbitrate claims."""

    def __init__(self, connection: Db) -> None:
        self._db = connection

    async def get(self, catalog_id: uuid.UUID, namespace_id: uuid.UUID | None = None) -> Binding:
        """Read a row only in its original catalog."""
        row = await self._db.fetchrow(
            "select * from huron.backend_bindings where resource_id=$1 and catalog_id=$2"
            " and namespace_id is not distinct from $3",
            namespace_id or catalog_id,
            catalog_id,
            namespace_id,
        )
        if row is None:
            return Binding(catalog_id, namespace_id)
        target = None
        if row["state"] != "unlinked":
            target = NativeTarget(
                row["deployment"],
                row["realm"],
                row["native_catalog"],
                tuple(row["native_namespace"]),
                row["native_identity"],
            )
        return Binding(catalog_id, namespace_id, row["revision"], target)

    async def resolve(
        self, deployment: str, realm: str, catalog: str, namespace: tuple[str, ...]
    ) -> Binding | None:
        """Read the one claim under the unique native address constraint."""
        rows = await self._db.fetch(
            "select catalog_id, namespace_id, revision, native_identity"
            " from huron.backend_bindings where deployment=$1 and realm=$2"
            " and native_catalog=$3 and native_namespace=$4 limit 2",
            deployment,
            realm,
            catalog,
            namespace,
        )
        if len(rows) != 1:
            return None
        row = rows[0]
        target = NativeTarget(deployment, realm, catalog, namespace, row["native_identity"])
        return Binding(row["catalog_id"], row["namespace_id"], row["revision"], target)

    async def save(self, binding: Binding, expected: int) -> None:
        """A nonzero expected revision can only update an existing row."""
        _validate(binding, expected)
        try:
            updated = await self._write(binding, expected)
        except asyncpg.UniqueViolationError as error:
            raise Conflict(_OCCUPIED) from error
        except asyncpg.ForeignKeyViolationError as error:
            raise Invalid(_PARENT) from error
        if not updated:
            current = await self.get(binding.catalog_id, binding.namespace_id)
            raise VersionConflict(current.revision)

    async def has_children(self, binding: Binding) -> bool:
        """Check local namespace membership without parsing a native name."""
        return bool(
            await self._db.fetchval(
                "select exists(select from huron.backend_bindings b"
                " join huron.namespaces n on n.id=b.namespace_id"
                " where b.catalog_id=$1 and n.parent_id is not distinct from $2"
                " and b.state <> 'unlinked')",
                binding.catalog_id,
                binding.namespace_id,
            )
        )

    async def _write(self, binding: Binding, expected: int) -> bool:
        target = binding.target
        values = (
            binding.resource_id,
            binding.catalog_id,
            binding.namespace_id,
            binding.revision,
            binding.state,
            target.deployment if target else None,
            target.realm if target else None,
            target.catalog if target else None,
            target.namespace if target else None,
            target.identity if target else None,
        )
        if not expected:
            status = await self._db.execute(
                "insert into huron.backend_bindings (resource_id, catalog_id, namespace_id,"
                " revision, state, deployment, realm, native_catalog, native_namespace,"
                " native_identity) values ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10)"
                " on conflict (resource_id) do nothing",
                *values,
            )
            return status == "INSERT 0 1"
        status = await self._db.execute(
            "update huron.backend_bindings set revision=$4, state=$5, deployment=$6,"
            " realm=$7, native_catalog=$8, native_namespace=$9, native_identity=$10"
            " where resource_id=$1 and catalog_id=$2 and namespace_id is not distinct from $3"
            " and revision=$11",
            *values,
            expected,
        )
        return status == "UPDATE 1"


def _validate(binding: Binding, expected: int) -> None:
    if not 0 <= expected < 9007199254740991 or binding.revision != expected + 1:
        raise Invalid("advance the binding revision by one")
    if binding.target and bool(binding.target.namespace) != (binding.namespace_id is not None):
        raise Invalid("the native and local resource types must agree")
