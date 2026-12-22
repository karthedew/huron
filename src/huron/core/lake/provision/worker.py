"""Commit the authority decision before remote creation. Never replay a dispatch."""

from __future__ import annotations

from contextlib import suppress
from dataclasses import replace
from typing import TYPE_CHECKING

from huron.core.lake.audit import Action
from huron.core.lake.lookups import protect
from huron.core.lake.provision.records import audit, current_binding
from huron.core.security.rbac import Authorizer, Privilege, Scope
from huron.pkg.errors import Unauthenticated, Unavailable

if TYPE_CHECKING:
    from uuid import UUID

    from huron.core.lake.catalogs.models import Catalog
    from huron.core.lake.provision.models import Intent, Provisioner, ProvisionObservation
    from huron.core.lake.transaction import Transaction, UnitOfWork
    from huron.pkg.clock import Clock

__all__ = ["ProvisionWorker"]

_WORKER = "huron-polaris-provisioner"


class ProvisionWorker:
    """Run one approved request or inspect evidence from a prior dispatch."""

    def __init__(self, store: UnitOfWork, clock: Clock, enabled: bool, remote: Provisioner) -> None:
        self._store = store
        self._clock = clock
        self._enabled = enabled
        self._remote = remote

    async def run(self, request_id: UUID) -> None:
        """Leave disabled, unapproved and terminal requests untouched."""
        if not self._enabled:
            return
        row = await self._decide(request_id)
        if row is None:
            return
        create = row.state == "pending"
        if create:
            # Outages before dispatch leave the original request safe to cancel or resume.
            evidence = await self._inspect(row)
            if evidence == "unknown":
                return
            try:
                approved = await self._decide(request_id, evidence)
            except _DispatchExpired:
                await self._cancel_expired(row)
                return
            if approved is None:
                return
            row = approved
            # A failed reply can follow a committed registration.
            with suppress(Unavailable):
                await self._remote.create(row)
        await self._finish(row, await self._inspect(row), create)

    async def _decide(
        self, request_id: UUID, evidence: ProvisionObservation | None = None
    ) -> Intent | None:
        async with self._store.transaction() as tx:
            previous = await tx.provision.get(request_id)
            if not previous or previous.state not in ("pending", "dispatched"):
                return None
            cat_id = previous.binding.catalog_id
            catalog = await tx.catalogs.get(cat_id)
            if catalog is None:
                return None
            await tx.lock_catalog(cat_id)
            await protect(tx, catalog.organization_id, cat_id)
            row = await tx.provision.get(request_id)
            if row is None or row != previous or not self._remote.approves(row):
                return None
            if row.state == "dispatched":
                if evidence is not None:
                    return None
                if await _unchanged(tx, row):
                    return row
                await self._block(tx, catalog, row)
                return None
            return await self._pending(tx, catalog, row, evidence)

    async def _pending(
        self, tx: Transaction, catalog: Catalog, row: Intent, evidence: ProvisionObservation | None
    ) -> Intent | None:
        # Sample time after the lock waits and grant lookup, on both sides of inspection.
        if not await _authorized(tx, row) or not row.evidence_valid_at(self._clock.now()):
            cancelled = replace(row, state="cancelled")
            await self._record(tx, catalog, cancelled, Action.PROVISION_CANCEL)
            return None
        if evidence is None:
            return row
        if evidence != "missing":
            await self._block(tx, catalog, row)
            return None
        dispatched = replace(row, state="dispatched")
        await self._record(tx, catalog, dispatched, Action.PROVISION_DISPATCH)
        # Either write can wait. Roll back the dispatch and its audit entry together.
        if not row.evidence_valid_at(self._clock.now()):
            raise _DispatchExpired("group evidence expired before dispatch")
        return dispatched

    async def _cancel_expired(self, pending: Intent) -> None:
        async with self._store.transaction() as tx:
            await tx.lock_catalog(pending.binding.catalog_id)
            # Another worker may have committed a dispatch after the rollback.
            if await tx.provision.get(pending.id) == pending:
                catalog = await tx.catalogs.get(pending.binding.catalog_id)
                assert catalog is not None
                cancelled = replace(pending, state="cancelled")
                await self._record(tx, catalog, cancelled, Action.PROVISION_CANCEL)

    async def _block(self, tx: Transaction, catalog: Catalog, row: Intent) -> None:
        blocked = replace(row, state="blocked", observed="conflict")
        await self._record(tx, catalog, blocked, Action.PROVISION_BLOCKED)

    async def _inspect(self, row: Intent) -> ProvisionObservation:
        try:
            return await self._remote.inspect(row)
        except Unavailable:
            return "unknown"

    async def _finish(self, row: Intent, observed: ProvisionObservation, create: bool) -> None:
        async with self._store.transaction() as tx:
            await tx.lock_catalog(row.binding.catalog_id)
            current = await tx.provision.get(row.id)
            assert current is not None
            # A recovery probe may have raced the original worker. Only positive
            # evidence can supersede its uncertain result.
            if current.state != "dispatched" and not (
                current.state == "blocked"
                and current.observed != "conflict"
                and observed == "matched"
            ):
                return
            catalog = await tx.catalogs.get(row.binding.catalog_id)
            assert catalog is not None
            if not await _unchanged(tx, row):
                observed = "conflict"
            if observed == "matched":
                action = Action.PROVISION_APPLIED if create else Action.PROVISION_RECONCILE
                updated = replace(current, state="applied", observed=observed)
            else:
                action = Action.PROVISION_BLOCKED
                updated = replace(current, state="blocked", observed=observed)
            await self._record(tx, catalog, updated, action)

    async def _record(self, tx: Transaction, catalog: Catalog, row: Intent, action: Action) -> None:
        await tx.provision.save(row)
        await audit(tx, self._clock, catalog, _WORKER, action, row)


class _DispatchExpired(Unauthenticated):
    """Abort the transaction when evidence expires during a dispatch write."""


async def _authorized(tx: Transaction, row: Intent) -> bool:
    return await _unchanged(tx, row) and await Authorizer(tx.grants).holds(
        row.actor, Privilege.CATALOG_UPDATE, Scope.catalog(row.binding.catalog_id)
    )


async def _unchanged(tx: Transaction, row: Intent) -> bool:
    ns = await tx.namespaces.get(row.binding.resource_id)
    return ns is not None and await current_binding(tx, ns) == row.binding
