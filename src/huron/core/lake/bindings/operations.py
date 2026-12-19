"""Manage local claims without dispatching any operation to Polaris."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from huron.core.lake.audit import Action, AuditWriter, ObjectType
from huron.core.lake.errors import VersionConflict
from huron.core.lake.lookups import find_catalog, find_namespace, locked_catalog, locked_namespace
from huron.core.security.rbac import Authorizer, Privilege, Scope
from huron.pkg.errors import Conflict, Invalid
from huron.schema.naming import check_segment, namespace_identifier

if TYPE_CHECKING:
    from huron.core.lake.bindings.models import Binding, NativeTarget
    from huron.core.lake.catalogs.models import Catalog
    from huron.core.lake.namespaces.models import Namespace
    from huron.core.lake.storage.models import Backends
    from huron.core.lake.transaction import Transaction, UnitOfWork
    from huron.core.security.rbac import Actor
    from huron.pkg.clock import Clock

__all__ = ["Bindings"]


class Bindings:
    """Inspect and change explicit catalog and namespace links."""

    def __init__(self, uow: UnitOfWork, clock: Clock, backends: Backends) -> None:
        self._uow = uow
        self._clock = clock
        self._backends = backends

    async def hierarchy(self, actor: Actor, catalog: str, path: str | None) -> tuple[bool, bool]:
        """Return link presence and update authority without disclosing a native target."""
        check_segment(catalog)
        if path is not None:
            namespace_identifier(f"{catalog}.{path}")
        async with self._uow.transaction(snapshot=True) as tx:
            authz = Authorizer(tx.grants)
            current = await find_catalog(tx, authz, actor, catalog)
            ns = await find_namespace(tx, current, path) if path is not None else None
            link = await tx.bindings.get(current.id, ns.id if ns else None)
            return link.target is not None, await authz.holds(
                actor, Privilege.CATALOG_UPDATE, Scope.catalog(current.id)
            )

    async def get(self, actor: Actor, catalog: str, path: str | None = None) -> Binding:
        """Read the current binding and parent revision from one snapshot."""
        async with self._uow.transaction(snapshot=True) as tx:
            authz = Authorizer(tx.grants)
            current = await find_catalog(tx, authz, actor, catalog)
            await authz.require(actor, Privilege.CATALOG_UPDATE, Scope.catalog(current.id))
            namespace = await find_namespace(tx, current, path) if path is not None else None
            binding, _ = await _read(tx, current, namespace)
            return binding

    async def link(
        self,
        actor: Actor,
        catalog: str,
        expected: str,
        target: NativeTarget,
        path: str | None = None,
    ) -> Binding:
        """Claim a target without adopting or modifying a remote object."""
        return await self._change(actor, catalog, path, expected, target)

    async def unlink(
        self, actor: Actor, catalog: str, expected: str, path: str | None = None
    ) -> Binding:
        """Release a leaf claim and preserve the new revision."""
        return await self._change(actor, catalog, path, expected, None)

    async def _change(
        self,
        actor: Actor,
        catalog: str,
        path: str | None,
        expected: str,
        target: NativeTarget | None,
    ) -> Binding:
        async with self._uow.transaction() as tx:
            privilege = Privilege.CATALOG_UPDATE
            if path is None:
                current = await locked_catalog(tx, actor, catalog, privilege, tagged=True)
                namespace = None
            else:
                current, namespace = await locked_namespace(
                    tx, actor, catalog, path, privilege, tagged=True
                )
            before, parent = await _read(tx, current, namespace)
            if not self._backends.polaris:
                raise Conflict("Polaris is disabled")
            if before.fingerprint() != expected:
                raise VersionConflict(before.revision)
            await _validate(tx, before, parent, target)
            updated = replace(before, revision=before.revision + 1, target=target)
            await tx.bindings.save(updated, before.revision)
            await AuditWriter(tx.audit, self._clock).record(
                actor,
                Action.BINDING_LINK if target else Action.BINDING_UNLINK,
                ObjectType.NAMESPACE if namespace else ObjectType.CATALOG,
                updated.resource_id,
                catalog_id=current.id,
                organization_id=current.organization_id,
                detail={"revision": updated.revision},
            )
            return updated


async def _validate(
    tx: Transaction, current: Binding, parent: Binding | None, target: NativeTarget | None
) -> None:
    if target is None:
        if current.target is None:
            raise Conflict("the resource has no Polaris link")
        if current.namespace_id and await tx.provision.outstanding(current.namespace_id):
            raise Conflict("resolve the outstanding Polaris requests first")
        if await tx.bindings.has_children(current):
            raise Conflict("remove the child links first")
        return
    current.require_unlinked()
    if parent is not None:
        target.check_parent(parent.target)
    elif target.namespace:
        raise Invalid("a catalog link requires an empty namespace")


async def _read(
    tx: Transaction, catalog: Catalog, namespace: Namespace | None
) -> tuple[Binding, Binding | None]:
    """Include the parent's revision even when the child has no current claim."""
    if namespace is None:
        return await tx.bindings.get(catalog.id), None
    parent = await tx.bindings.get(catalog.id, namespace.parent_id)
    child = await tx.bindings.get(catalog.id, namespace.id)
    return replace(child, parent_revision=parent.revision), parent
