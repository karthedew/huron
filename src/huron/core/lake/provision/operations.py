"""Create and inspect hierarchy requests without access to a provisioner identity."""

from __future__ import annotations

import secrets
from dataclasses import replace
from typing import TYPE_CHECKING

from huron.core.lake.audit import Action
from huron.core.lake.errors import VersionConflict
from huron.core.lake.lookups import find_catalog, find_namespace, locked_namespace
from huron.core.lake.pages import visible_page
from huron.core.lake.provision.models import Intent, valid_native_name
from huron.core.lake.provision.records import audit, current_binding
from huron.core.security.rbac import Authorizer, Privilege, Scope
from huron.pkg.errors import Conflict, Invalid, NotFound
from huron.pkg.identifiers import new_id
from huron.schema.naming import check_segment, namespace_identifier

if TYPE_CHECKING:
    from uuid import UUID

    from huron.core.lake.bindings.models import Binding
    from huron.core.lake.catalogs.models import Catalog
    from huron.core.lake.provision.models import ProvisionKind
    from huron.core.lake.storage.models import Backends
    from huron.core.lake.transaction import Transaction, UnitOfWork
    from huron.core.security.rbac import Actor
    from huron.pkg.clock import Clock
    from huron.pkg.paging import Page

__all__ = ["Provisioning"]


class Provisioning:
    """Let a catalog administrator request creation. A separate worker approves the exact target."""

    def __init__(self, store: UnitOfWork, clock: Clock, backends: Backends) -> None:
        self._store = store
        self._clock = clock
        self._backends = backends

    @property
    def enabled(self) -> bool:
        """Allow changes only when this deployment enables Polaris and provisioning."""
        return self._backends.polaris and self._backends.polaris_provisioning

    async def request(
        self, actor: Actor, catalog: str, path: str, expected: str, kind: ProvisionKind, name: str
    ) -> Intent:
        """Reserve a direct child of a linked namespace without assuming it exists."""
        if not valid_native_name(name):
            raise Invalid("use one valid native name of at most 1024 bytes")
        async with self._store.transaction() as tx:
            parent, binding = await self._lock(tx, actor, catalog, path, expected)
            if binding.target is None:
                raise Conflict("the namespace has no Polaris link")
            target = binding.target
            if not all(valid_native_name(part) for part in (target.catalog, *target.namespace)):
                raise Invalid("the linked native address cannot be used for creation")
            if kind == "namespace":
                # Apply the same depth and byte limits as a later explicit link.
                replace(binding.target, namespace=(*binding.target.namespace, name))
            row = Intent(new_id(), binding, actor, kind, name, secrets.token_hex(32))
            await tx.provision.insert(row)
            await audit(tx, self._clock, parent, actor, Action.PROVISION_REQUEST, row)
            return row

    async def listing(
        self, actor: Actor, catalog: str, path: str, limit: int | None, cursor: str | None
    ) -> Page[Intent]:
        """List the requests under the current namespace link, including pending work."""
        _scope(catalog, path)
        async with self._store.transaction(snapshot=True) as tx:
            authz = Authorizer(tx.grants)
            parent = await find_catalog(tx, authz, actor, catalog)
            await authz.require(actor, Privilege.CATALOG_UPDATE, Scope.catalog(parent.id))
            ns = await find_namespace(tx, parent, path)
            link = await current_binding(tx, ns)

            async def visible(row: Intent) -> Intent:
                if row.binding != link:
                    raise NotFound("provisioning request not found")
                return row

            return await visible_page(
                "requests:" + link.fingerprint(),
                limit,
                cursor,
                lambda before, size: tx.provision.requests(ns.id, before, size),
                visible,
            )

    async def status(self, actor: Actor, catalog: str, path: str, request_id: UUID) -> Intent:
        """Require current update authority and the original link to inspect a request."""
        _scope(catalog, path)
        async with self._store.transaction(snapshot=True) as tx:
            authz = Authorizer(tx.grants)
            parent = await find_catalog(tx, authz, actor, catalog)
            await authz.require(actor, Privilege.CATALOG_UPDATE, Scope.catalog(parent.id))
            ns = await find_namespace(tx, parent, path)
            return await _find(tx, request_id, await current_binding(tx, ns))

    async def retry(
        self, actor: Actor, catalog: str, path: str, expected: str, request_id: UUID
    ) -> Intent:
        """Enable a fresh inspection of a blocked request. Never repeat a create."""
        return await self._revise(actor, catalog, path, expected, request_id, cancel=False)

    async def cancel(
        self, actor: Actor, catalog: str, path: str, expected: str, request_id: UUID
    ) -> Intent:
        """Release a local request only before a worker commits dispatch."""
        return await self._revise(actor, catalog, path, expected, request_id, cancel=True)

    async def _revise(
        self,
        actor: Actor,
        catalog: str,
        path: str,
        expected: str,
        request_id: UUID,
        *,
        cancel: bool,
    ) -> Intent:
        async with self._store.transaction() as tx:
            parent, binding = await self._lock(tx, actor, catalog, path, expected)
            row = await _find(tx, request_id, binding)
            if row.observed == "conflict":
                raise Conflict("the registration needs an independent review")
            if row.state != ("pending" if cancel else "blocked"):
                raise Conflict("the request cannot change in its current state")
            action = Action.PROVISION_CANCEL if cancel else Action.PROVISION_RETRY
            updated = replace(row, state="cancelled" if cancel else "dispatched")
            await tx.provision.save(updated)
            await audit(tx, self._clock, parent, actor, action, updated)
            return updated

    async def _lock(
        self, tx: Transaction, actor: Actor, catalog: str, path: str, expected: str
    ) -> tuple[Catalog, Binding]:
        _scope(catalog, path)
        parent, ns = await locked_namespace(
            tx, actor, catalog, path, Privilege.CATALOG_UPDATE, tagged=True
        )
        if not self.enabled:
            raise Conflict("Polaris provisioning is disabled")
        binding = await current_binding(tx, ns)
        if binding.fingerprint() != expected:
            raise VersionConflict(binding.revision)
        return parent, binding


def _scope(catalog: str, path: str) -> None:
    check_segment(catalog)
    namespace_identifier(f"{catalog}.{path}")


async def _find(tx: Transaction, request_id: UUID, binding: Binding) -> Intent:
    row = await tx.provision.get(request_id)
    if row is None or row.binding != binding:
        raise NotFound("provisioning request not found")
    return row
