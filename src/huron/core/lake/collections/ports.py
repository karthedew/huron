"""Persistence port for collections."""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    import uuid
    from collections.abc import Collection as Container
    from collections.abc import Sequence

    from huron.core.lake.catalogs.models import Catalog
    from huron.core.lake.collections.models import Collection, CollectionView, Search, State
    from huron.core.lake.listing import ListOrder, Position

__all__ = ["CollectionStore"]


class CollectionStore(Protocol):
    """Reads and writes collections."""

    async def insert(self, collection: Collection) -> None:
        """Insert one collection. Raise ``NameTaken`` for a duplicate ID or sibling name.

        Raise ``Conflict`` if the store skips the insert.
        """
        ...

    async def get(self, collection_id: uuid.UUID) -> Collection | None:
        """The collection with ``collection_id``."""
        ...

    async def get_by_identifier(self, identifier: str) -> Collection | None:
        """The collection with the dotted ``identifier``."""
        ...

    async def lock(self, collection_id: uuid.UUID) -> Collection | None:
        """The collection, locked for update until the transaction ends."""
        ...

    async def update(self, collection: Collection) -> None:
        """Update one collection. Raise ``NotFound`` if the original ID no longer exists."""
        ...

    async def delete(self, collection_id: uuid.UUID) -> None:
        """Delete one collection. Raise ``NotFound`` if the original ID no longer exists."""
        ...

    async def list_in_namespace(
        self,
        namespace_id: uuid.UUID,
        states: Container[State],
        after: Position,
        limit: int,
        ordering: ListOrder | None = None,
    ) -> Sequence[Collection]:
        """Collections directly in a namespace in ``states``, in the requested order."""
        ...

    async def views(
        self, catalog: Catalog, collections: Sequence[Collection]
    ) -> Sequence[CollectionView]:
        """Attach names, exact schema references and storage status in the supplied order."""
        ...

    async def names(
        self, namespace_id: uuid.UUID, states: Container[State], after: str | None, limit: int
    ) -> Sequence[str]:
        """List only the visible names for the explorer, in default browse order."""
        ...

    async def list_in_catalog(
        self, catalog_id: uuid.UUID, states: Container[State]
    ) -> Sequence[Collection]:
        """Every collection of a catalog in ``states``, sorted by identifier."""
        ...

    async def search(
        self,
        catalog_id: uuid.UUID,
        query: Search,
        after: str | None,
        limit: int,
    ) -> Sequence[Collection]:
        """Collections matching ``query``, sorted by identifier."""
        ...
