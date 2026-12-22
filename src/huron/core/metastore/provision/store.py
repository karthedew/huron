"""Reserve each requested child once, and retain the original evidence through recovery."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

import asyncpg

from huron.core.lake.bindings.models import Binding, NativeTarget
from huron.core.lake.provision import Intent
from huron.core.security.rbac import Actor
from huron.pkg.errors import Conflict, Invalid, NotFound

if TYPE_CHECKING:
    import uuid

    from huron.core.metastore.memory import MemoryState
    from huron.core.metastore.rows import Db

__all__ = ["MemoryProvision", "PostgresProvision"]

_DUPLICATE = "a provisioning request already exists for this target"
_MISSING = "provisioning request not found"


class MemoryProvision:
    """Keep durable requests in the transaction's working copy."""

    def __init__(self, state: MemoryState) -> None:
        self._requests = state.provision

    async def requests(
        self, namespace_id: uuid.UUID, before: uuid.UUID | None, limit: int
    ) -> list[Intent]:
        """Read requests in descending id order for the visibility check."""
        selected = (
            row
            for row in self._requests.values()
            if row.binding.namespace_id == namespace_id and (before is None or row.id < before)
        )
        result = sorted(selected, key=lambda row: row.id, reverse=True)[:limit]
        return result

    async def get(self, request_id: uuid.UUID) -> Intent | None:
        """Find the original request with its latest progress."""
        return self._requests.get(request_id)

    async def insert(self, request: Intent) -> None:
        """Reject a repeated request ID or a reserved child."""
        _target(request)
        if request.id in self._requests:
            raise Conflict(_DUPLICATE)
        self._write(request)

    async def save(self, request: Intent) -> None:
        """Update progress alone under the caller's catalog lock."""
        original = self._requests.get(request.id)
        if original is None:
            raise NotFound(_MISSING)
        self._write(replace(original, state=request.state, observed=request.observed))

    async def outstanding(self, namespace_id: uuid.UUID) -> bool:
        """Keep the binding while dispatch or recovery remains possible."""
        return any(
            item.binding.namespace_id == namespace_id
            and item.state in ("pending", "dispatched", "blocked")
            for item in self._requests.values()
        )

    def _write(self, request: Intent) -> None:
        if request.state != "cancelled" and any(
            row.id != request.id and row.state != "cancelled" and _key(row) == _key(request)
            for row in self._requests.values()
        ):
            raise Conflict(_DUPLICATE)
        self._requests[request.id] = request


class PostgresProvision:
    """Let PostgreSQL arbitrate concurrent claims on a name in one binding revision."""

    def __init__(self, connection: Db) -> None:
        self._db = connection

    async def requests(
        self, namespace_id: uuid.UUID, before: uuid.UUID | None, limit: int
    ) -> list[Intent]:
        """Read requests in descending id order for the visibility check."""
        rows = await self._db.fetch(
            """select * from huron.provision_requests
               where namespace_id=$1 and ($2::uuid is null or id < $2)
               order by id desc limit $3""",
            namespace_id,
            before,
            limit,
        )
        return [_intent(row) for row in rows]

    async def get(self, request_id: uuid.UUID) -> Intent | None:
        """Reconstruct the request independently of any current grants or links."""
        row = await self._db.fetchrow(
            "select * from huron.provision_requests where id=$1", request_id
        )
        return _intent(row) if row else None

    async def insert(self, request: Intent) -> None:
        """Persist the actor and target in the same transaction as the request."""
        target = _target(request)
        binding = request.binding
        actor = request.actor
        status = await self._db.execute(
            """insert into huron.provision_requests (
                id,catalog_id,namespace_id,binding_revision,parent_revision,
                deployment,realm,native_catalog,native_namespace,native_identity,
                actor_subject,actor_display_name,actor_groups,actor_user_id,
                authorization_mode,actor_policy,group_deadline,kind,name,receipt,state,observed)
               values ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,
                       $11,$12,$13,$14,$15,$16,$17,$18,$19,$20,$21,$22)
               on conflict do nothing""",
            request.id,
            binding.catalog_id,
            binding.namespace_id,
            binding.revision,
            binding.parent_revision,
            target.deployment,
            target.realm,
            target.catalog,
            target.namespace,
            target.identity,
            actor.subject,
            actor.display_name,
            sorted(actor.groups),
            actor.user_id,
            actor.authorization_mode,
            actor.policy,
            actor.group_deadline,
            request.kind,
            request.name,
            request.receipt,
            request.state,
            request.observed,
        )
        if status != "INSERT 0 1":
            raise Conflict(_DUPLICATE)

    async def save(self, request: Intent) -> None:
        """Update progress alone under the caller's catalog lock."""
        try:
            status = await self._db.execute(
                "update huron.provision_requests set state=$2, observed=$3 where id=$1",
                request.id,
                request.state,
                request.observed,
            )
        except asyncpg.UniqueViolationError:
            raise Conflict(_DUPLICATE) from None
        if status != "UPDATE 1":
            raise NotFound(_MISSING)

    async def outstanding(self, namespace_id: uuid.UUID) -> bool:
        """Report any uncertain or undispatched operation before unlinking."""
        return bool(
            await self._db.fetchval(
                """select exists(select from huron.provision_requests
                where namespace_id=$1 and state in ('pending','dispatched','blocked'))""",
                namespace_id,
            )
        )


def _key(request: Intent) -> tuple[uuid.UUID | None, int, str, str]:
    return request.binding.namespace_id, request.binding.revision, request.kind, request.name


def _target(request: Intent) -> NativeTarget:
    binding = request.binding
    target = binding.target
    if target is None or not target.namespace or binding.namespace_id is None:
        raise Invalid("select a linked namespace")
    if not all(uid.int for uid in (request.id, binding.catalog_id, binding.namespace_id)):
        raise Invalid("supply nonzero request and resource IDs")
    if not all(0 < n <= 9007199254740991 for n in (binding.revision, binding.parent_revision or 0)):
        raise Invalid("supply both binding revisions")
    _validate_details(request)
    return target


def _validate_details(request: Intent) -> None:
    if not request.name.strip() or len(request.name.encode()) > 1024 or not request.receipt.strip():
        raise Invalid("supply a request receipt and a name of at most 1024 bytes")
    if not request.actor.subject or request.actor.authorization_mode not in (
        "directory",
        "internal",
        "oidc_groups",
    ):
        raise Invalid("supply the original actor and authorization mode")


def _intent(row: asyncpg.Record) -> Intent:
    target = NativeTarget(
        row["deployment"],
        row["realm"],
        row["native_catalog"],
        tuple(row["native_namespace"]),
        row["native_identity"],
    )
    binding = Binding(
        row["catalog_id"],
        row["namespace_id"],
        row["binding_revision"],
        target,
        row["parent_revision"],
    )
    actor = Actor(
        row["actor_subject"],
        row["actor_display_name"],
        frozenset(row["actor_groups"]),
        row["actor_user_id"],
        row["authorization_mode"],
        row["actor_policy"],
        row["group_deadline"],
    )
    return Intent(
        row["id"],
        binding,
        actor,
        row["kind"],
        row["name"],
        row["receipt"],
        row["state"],
        row["observed"],
    )
