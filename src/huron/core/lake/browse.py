"""Read catalog trees with the same permissions and cursors as ordinary browse pages."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from huron.core.lake.collections.models import State
from huron.core.lake.listing import ListOrder
from huron.core.lake.lookups import find_catalog, find_namespace, page_of
from huron.core.security.rbac import Authorizer, Privilege, Scope
from huron.pkg.paging import Page, clamp_limit

if TYPE_CHECKING:
    import uuid

    from huron.core.lake.catalogs.models import Catalog, CatalogView
    from huron.core.lake.listing import Position
    from huron.core.lake.namespaces.models import NamespaceView
    from huron.core.lake.transaction import Transaction, UnitOfWork
    from huron.core.security.rbac import Actor, Visibility

__all__ = ["CatalogBrowse", "Explorer", "catalog_page"]

_SETTLED = frozenset({State.ACTIVE, State.INCOMPLETE})
_ALL = frozenset(State)


class Explorer:
    """Read each level of the explorer in one snapshot, including the grants that filter it."""

    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    async def root(
        self, actor: Actor, catalog: str
    ) -> tuple[CatalogView, Page[Catalog], Page[NamespaceView]]:
        """The selected catalog, visible sibling choices and root namespaces."""
        async with self._uow.transaction(snapshot=True) as tx:
            authz = Authorizer(tx.grants)
            browse = await CatalogBrowse.open(tx, actor, catalog, authz)
            selected = (await tx.catalogs.views([browse.catalog]))[0]
            choices = await catalog_page(
                tx, await authz.visibility(actor), browse.catalog.organization_id, 100, ListOrder()
            )
            return selected, choices, await browse.children(None, 50, ListOrder())

    async def level(
        self, actor: Actor, catalog: str, parent: str, limit: int
    ) -> tuple[Page[NamespaceView], Page[str]]:
        """The child namespaces and visible collection names under one parent."""
        size = clamp_limit(limit, maximum=50)
        async with self._uow.transaction(snapshot=True) as tx:
            browse = await CatalogBrowse.open(tx, actor, catalog)
            folder = await find_namespace(tx, browse.catalog, parent)
            children = await browse.children(folder.id, 50, ListOrder())
            return children, await browse.names(folder.id, size)


@dataclass(frozen=True, slots=True)
class CatalogBrowse:
    """An authorized catalog and the collection states visible in this transaction."""

    _tx: Transaction
    catalog: Catalog
    states: frozenset[State]

    @classmethod
    async def open(
        cls, tx: Transaction, actor: Actor, catalog: str, authz: Authorizer | None = None
    ) -> CatalogBrowse:
        """Require catalog read access and determine whether to include drafts."""
        authz = authz or Authorizer(tx.grants)
        found = await find_catalog(tx, authz, actor, catalog)
        scope = Scope.catalog(found.id)
        await authz.require(actor, Privilege.CATALOG_READ, scope)
        drafts = await authz.holds(actor, Privilege.COLLECTION_CREATE, scope)
        return cls(tx, found, _ALL if drafts else _SETTLED)

    async def children(
        self, parent_id: uuid.UUID | None, size: int, ordering: ListOrder, after: Position = None
    ) -> Page[NamespaceView]:
        """Return child namespaces with counts restricted to visible collections."""
        store = self._tx.namespaces
        rows = await store.children(self.catalog.id, parent_id, after, size + 1, ordering)
        page = ordering.page(rows, size, lambda ns: ns)
        views = await store.views(self.catalog, page.items, State.DRAFT in self.states)
        return Page(views, page.next_cursor)

    async def names(self, parent_id: uuid.UUID, size: int, after: str | None = None) -> Page[str]:
        """Read just the collection names with the default listing cursor."""
        names = await self._tx.collections.names(parent_id, self.states, after, size + 1)
        return page_of(names, size, lambda name: name)


async def catalog_page(
    tx: Transaction,
    visible: Visibility,
    owner_id: uuid.UUID | None,
    size: int,
    ordering: ListOrder,
    after: Position = None,
) -> Page[Catalog]:
    """List visible catalogs before loading any extra details for their views."""
    filters = (
        None if visible.everything else (visible.managed_organization_ids, visible.catalog_ids)
    )
    rows = await tx.catalogs.list(owner_id, filters, after, size + 1, ordering)
    return ordering.page(rows, size, lambda catalog: catalog)
