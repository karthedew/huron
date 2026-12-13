"""Namespace operations."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from huron.core.lake.audit import Action, AuditWriter, ObjectType
from huron.core.lake.errors import VersionConflict
from huron.core.lake.listing import ListOrder
from huron.core.lake.lookups import find_catalog, find_namespace
from huron.core.lake.namespaces.errors import NamespaceNotEmpty
from huron.core.lake.namespaces.models import Namespace, NamespaceView
from huron.core.lake.storage.operations import check_storage, reserve
from huron.core.security.rbac import Authorizer, Privilege, Scope
from huron.pkg.identifiers import new_id
from huron.pkg.paging import Page, clamp_limit
from huron.schema.naming import check_segment, parse_identifier

if TYPE_CHECKING:
    from huron.core.lake.catalogs.models import Catalog
    from huron.core.lake.transaction import Transaction, UnitOfWork
    from huron.core.security.rbac import Actor
    from huron.pkg.clock import Clock

__all__ = ["Namespaces"]


class Namespaces:
    """Create, read, configure and delete namespaces."""

    def __init__(self, uow: UnitOfWork, clock: Clock) -> None:
        self._uow = uow
        self._clock = clock

    async def create(
        self,
        actor: Actor,
        catalog: str,
        parent: str,
        name: str,
        collections_allowed: bool = False,
    ) -> NamespaceView:
        """Create ``name`` under ``parent`` (empty: the catalog root)."""
        check_segment(name)
        path = f"{parent}.{name}" if parent else name
        parse_identifier(f"{catalog}.{path}")
        async with self._uow.transaction() as tx:
            found = await self._catalog(tx, actor, catalog, Privilege.NAMESPACE_CREATE)
            await tx.lock_catalog(found.id)
            parent_id = (await find_namespace(tx, found, parent)).id if parent else None
            namespace = Namespace(
                id=new_id(),
                catalog_id=found.id,
                parent_id=parent_id,
                name=name,
                path=path,
                collections_allowed=collections_allowed,
                version=1,
                created_at=self._clock.now(),
                created_by=actor.subject,
            )
            await tx.namespaces.insert(namespace)
            await reserve(tx, parent_id or found.id, namespace.id, "namespace", name)
            await self._audit(tx, actor, Action.NAMESPACE_CREATE, found, namespace)
            return await _view(tx, actor, found, namespace)

    async def get(self, actor: Actor, catalog: str, path: str) -> NamespaceView:
        """A namespace in a catalog the actor may read."""
        async with self._uow.transaction() as tx:
            authz = Authorizer(tx.grants)
            found = await find_catalog(tx, authz, actor, catalog)
            await authz.require(actor, Privilege.CATALOG_READ, Scope.catalog(found.id))
            return await _view(tx, actor, found, await find_namespace(tx, found, path), authz)

    async def children(
        self,
        actor: Actor,
        catalog: str,
        parent: str = "",
        cursor: str | None = None,
        limit: int | None = None,
        ordering: ListOrder | None = None,
    ) -> Page[NamespaceView]:
        """Direct children of ``parent`` (empty for the catalog root), in the requested order."""
        ordering = ordering or ListOrder()
        size = clamp_limit(limit)
        after = ordering.after(cursor)
        async with self._uow.transaction() as tx:
            authz = Authorizer(tx.grants)
            found = await find_catalog(tx, authz, actor, catalog)
            scope = Scope.catalog(found.id)
            await authz.require(actor, Privilege.CATALOG_READ, scope)
            drafts = await authz.holds(actor, Privilege.COLLECTION_CREATE, scope)
            parent_id = (await find_namespace(tx, found, parent)).id if parent else None
            rows = await tx.namespaces.children(found.id, parent_id, after, size + 1, ordering)
            page = ordering.page(rows, size, lambda ns: ns)
            views = await tx.namespaces.views(found, page.items, drafts)
        return Page(views, page.next_cursor)

    async def configure(
        self,
        actor: Actor,
        catalog: str,
        path: str,
        collections_allowed: bool,
        expected: str | None = None,
    ) -> NamespaceView:
        """Allow or forbid collections; forbidding needs the namespace to hold none."""
        async with self._uow.transaction() as tx:
            found = await self._catalog(tx, actor, catalog, Privilege.NAMESPACE_CONFIGURE)
            await tx.lock_catalog(found.id)
            namespace = await find_namespace(tx, found, path)
            if expected is not None:
                view = await _view(tx, actor, found, namespace)
                if view.fingerprint() != expected:
                    raise VersionConflict(namespace.version)
            _, collections = await tx.namespaces.child_counts(namespace.id)
            if not collections_allowed and collections:
                raise NamespaceNotEmpty(
                    f"namespace {catalog}.{path} still has {collections} collections",
                    {"collection_count": collections},
                )
            if namespace.collections_allowed != collections_allowed:
                namespace = replace(
                    namespace,
                    collections_allowed=collections_allowed,
                    version=namespace.version + 1,
                )
                await tx.namespaces.update(namespace)
                await self._audit(
                    tx,
                    actor,
                    Action.NAMESPACE_CONFIGURE,
                    found,
                    namespace,
                    {"collections_allowed": collections_allowed},
                )
            return await _view(tx, actor, found, namespace)

    async def delete(self, actor: Actor, catalog: str, path: str) -> None:
        """Delete a namespace with no child namespaces and no collections (drafts included)."""
        async with self._uow.transaction() as tx:
            found = await self._catalog(tx, actor, catalog, Privilege.NAMESPACE_DELETE)
            await tx.lock_catalog(found.id)
            namespace = await find_namespace(tx, found, path)
            namespaces, collections = await tx.namespaces.child_counts(namespace.id)
            if namespaces or collections:
                raise NamespaceNotEmpty(
                    f"namespace {catalog}.{path} is not empty",
                    {"namespace_count": namespaces, "collection_count": collections},
                )
            await check_storage(tx, namespace.id, deleting=True)
            await tx.namespaces.delete(namespace.id)
            await self._audit(tx, actor, Action.NAMESPACE_DELETE, found, namespace)

    async def _catalog(
        self, tx: Transaction, actor: Actor, name: str, privilege: Privilege
    ) -> Catalog:
        authz = Authorizer(tx.grants)
        found = await find_catalog(tx, authz, actor, name)
        await authz.require(actor, privilege, Scope.catalog(found.id))
        return found

    async def _audit(
        self,
        tx: Transaction,
        actor: Actor,
        action: Action,
        catalog: Catalog,
        namespace: Namespace,
        extra: dict[str, object] | None = None,
    ) -> None:
        await AuditWriter(tx.audit, self._clock).record(
            actor,
            action,
            ObjectType.NAMESPACE,
            namespace.id,
            catalog_id=catalog.id,
            organization_id=catalog.organization_id,
            detail={"path": namespace.path, **(extra or {})},
        )


async def _view(
    tx: Transaction,
    actor: Actor,
    catalog: Catalog,
    namespace: Namespace,
    authz: Authorizer | None = None,
) -> NamespaceView:
    drafts = await (authz or Authorizer(tx.grants)).holds(
        actor, Privilege.COLLECTION_CREATE, Scope.catalog(catalog.id)
    )
    return (await tx.namespaces.views(catalog, [namespace], drafts))[0]
