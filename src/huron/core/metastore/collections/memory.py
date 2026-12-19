"""In-memory collections."""

from __future__ import annotations

import copy
from dataclasses import replace
from typing import TYPE_CHECKING

from huron.core.lake.collections.models import CollectionView
from huron.core.lake.errors import NameTaken
from huron.core.lake.listing import ListOrder, Position
from huron.pkg.errors import Invalid, NotFound

if TYPE_CHECKING:
    import uuid
    from collections.abc import Collection as Container
    from collections.abc import Sequence

    from huron.core.lake.catalogs.models import Catalog
    from huron.core.lake.collections.models import Collection, Search, State
    from huron.core.metastore.memory import MemoryState

__all__ = ["MemoryCollections", "matches"]


def matches(collection: Collection, query: Search) -> bool:
    """Whether ``collection`` satisfies a search; shared with tests of other adapters."""
    if collection.state not in query.states:
        return False
    labels = collection.metadata.get("labels")
    labels = labels if isinstance(labels, dict) else {}
    if any(labels.get(key) != value for key, value in query.labels):
        return False
    if not query.q:
        return True
    needle = query.q.casefold()
    haystack = (
        collection.identifier,
        str(collection.metadata.get("title", "")),
        str(collection.metadata.get("description", "")),
    )
    return any(needle in text.casefold() for text in haystack)


class MemoryCollections:
    """Collections in a :class:`MemoryState`, with sibling exclusion against namespaces."""

    def __init__(self, state: MemoryState) -> None:
        self._state = state

    async def insert(self, collection: Collection) -> None:
        """Store a collection."""
        parent_id = collection.namespace_id
        parent = self._state.namespaces.get(parent_id)
        if parent is None or parent.catalog_id != collection.catalog_id:
            raise Invalid("the parent namespace must be in the same catalog")
        taken = any(
            c.identifier == collection.identifier for c in self._state.collections.values()
        ) or any(
            n.parent_id == collection.namespace_id and n.name == collection.name
            for n in self._state.namespaces.values()
        )
        if collection.id in self._state.collections or taken:
            raise NameTaken(f"{collection.identifier!r} is in use", {"name": collection.name})
        self._state.collections[collection.id] = _copy(collection)

    async def get(self, collection_id: uuid.UUID) -> Collection | None:
        """The collection with ``collection_id``."""
        found = self._state.collections.get(collection_id)
        return None if found is None else _copy(found)

    async def get_by_identifier(self, identifier: str) -> Collection | None:
        """The collection with ``identifier``."""
        found = next(
            (c for c in self._state.collections.values() if c.identifier == identifier), None
        )
        return None if found is None else _copy(found)

    async def lock(self, collection_id: uuid.UUID) -> Collection | None:
        """Transactions are serialized, so locking is reading."""
        return await self.get(collection_id)

    async def update(self, collection: Collection) -> None:
        """Replace the stored row."""
        if collection.id not in self._state.collections:
            raise NotFound("collection not found")
        self._state.collections[collection.id] = _copy(collection)

    async def delete(self, collection_id: uuid.UUID) -> None:
        """Remove a collection."""
        if self._state.collections.pop(collection_id, None) is None:
            raise NotFound("collection not found")

    async def list_in_namespace(
        self,
        namespace_id: uuid.UUID,
        states: Container[State],
        after: Position,
        limit: int,
        ordering: ListOrder | None = None,
    ) -> Sequence[Collection]:
        """Collections in a namespace in the requested order."""
        rows = (
            c
            for c in self._state.collections.values()
            if c.namespace_id == namespace_id and c.state in states
        )
        return [_copy(c) for c in (ordering or ListOrder()).rows(rows, after, limit)]

    async def views(
        self, catalog: Catalog, collections: Sequence[Collection]
    ) -> Sequence[CollectionView]:
        """Attach names, exact schema references and storage status in the supplied order."""
        return tuple(
            CollectionView(
                c,
                self._state.organizations[catalog.organization_id].name,
                catalog.name,
                self._state.namespaces[c.namespace_id].path,
                self._state.schemas[c.schema_id or catalog.schema_id].ref,
                storage=directory.state
                if (directory := self._state.directories.get(c.id))
                else None,
            )
            for c in collections
        )

    async def names(
        self, namespace_id: uuid.UUID, states: Container[State], after: str | None, limit: int
    ) -> Sequence[str]:
        """List only the visible names for the explorer, in default browse order."""
        return sorted(
            c.name
            for c in self._state.collections.values()
            if c.namespace_id == namespace_id
            and c.state in states
            and (after is None or c.name > after)
        )[:limit]

    async def list_in_catalog(
        self, catalog_id: uuid.UUID, states: Container[State]
    ) -> Sequence[Collection]:
        """Every collection of a catalog in ``states``."""
        rows = sorted(
            (
                c
                for c in self._state.collections.values()
                if c.catalog_id == catalog_id and c.state in states
            ),
            key=lambda c: c.identifier,
        )
        return [_copy(c) for c in rows]

    async def search(
        self, catalog_id: uuid.UUID, query: Search, after: str | None, limit: int
    ) -> Sequence[Collection]:
        """Collections matching ``query`` sorted by identifier."""
        rows = sorted(
            (
                c
                for c in self._state.collections.values()
                if c.catalog_id == catalog_id
                and matches(c, query)
                and (after is None or c.identifier > after)
            ),
            key=lambda c: c.identifier,
        )
        return [_copy(c) for c in rows[:limit]]


def _copy(collection: Collection) -> Collection:
    return replace(
        collection,
        metadata=copy.deepcopy(collection.metadata),
        schema_override=copy.deepcopy(collection.schema_override),
    )
