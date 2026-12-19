"""In-memory namespaces."""

from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING

from huron.core.lake.errors import NameTaken
from huron.core.lake.listing import ListOrder, Position
from huron.core.lake.namespaces.models import NamespaceView
from huron.pkg.errors import Invalid, NotFound

if TYPE_CHECKING:
    import uuid
    from collections.abc import Sequence

    from huron.core.lake.catalogs.models import Catalog
    from huron.core.lake.namespaces.models import Namespace
    from huron.core.metastore.memory import MemoryState

__all__ = ["MemoryNamespaces"]


class MemoryNamespaces:
    """Namespaces in a :class:`MemoryState`, with sibling exclusion against collections."""

    def __init__(self, state: MemoryState) -> None:
        self._state = state

    async def insert(self, namespace: Namespace) -> None:
        """Store a namespace."""
        parent_id = namespace.parent_id
        if parent_id is not None:
            parent = self._state.namespaces.get(parent_id)
            if parent is None or parent.catalog_id != namespace.catalog_id:
                raise Invalid("the parent namespace must be in the same catalog")
        if namespace.id in self._state.namespaces or self._name_taken(namespace):
            raise NameTaken(f"{namespace.path!r} is in use", {"name": namespace.name})
        self._state.namespaces[namespace.id] = namespace

    async def get(self, namespace_id: uuid.UUID) -> Namespace | None:
        """The namespace with ``namespace_id``."""
        return self._state.namespaces.get(namespace_id)

    async def get_by_path(self, catalog_id: uuid.UUID, path: str) -> Namespace | None:
        """The namespace at ``path``."""
        return next(
            (
                n
                for n in self._state.namespaces.values()
                if n.catalog_id == catalog_id and n.path == path
            ),
            None,
        )

    async def children(
        self,
        catalog_id: uuid.UUID,
        parent_id: uuid.UUID | None,
        after: Position,
        limit: int,
        ordering: ListOrder | None = None,
    ) -> Sequence[Namespace]:
        """Direct children in the requested order."""
        rows = (
            n
            for n in self._state.namespaces.values()
            if n.catalog_id == catalog_id and n.parent_id == parent_id
        )
        return (ordering or ListOrder()).rows(rows, after, limit)

    async def views(
        self, catalog: Catalog, namespaces: Sequence[Namespace], drafts: bool
    ) -> Sequence[NamespaceView]:
        """Attach child counts, owner and storage flags in order. Count drafts only if allowed."""
        children = Counter(n.parent_id for n in self._state.namespaces.values())
        collections = Counter(
            c.namespace_id for c in self._state.collections.values() if drafts or c.settled
        )
        return tuple(
            NamespaceView(
                n,
                catalog.name,
                self._state.organizations[catalog.organization_id].name,
                children[n.id],
                collections[n.id],
                n.id in self._state.directories,
            )
            for n in namespaces
        )

    async def child_counts(self, namespace_id: uuid.UUID) -> tuple[int, int]:
        """``(child namespaces, collections)``."""
        namespaces = sum(1 for n in self._state.namespaces.values() if n.parent_id == namespace_id)
        collections = sum(
            1 for c in self._state.collections.values() if c.namespace_id == namespace_id
        )
        return namespaces, collections

    async def draft_count(self, namespace_id: uuid.UUID) -> int:
        """How many drafts are directly inside the namespace."""
        return sum(
            1
            for c in self._state.collections.values()
            if c.namespace_id == namespace_id and not c.settled
        )

    async def update(self, namespace: Namespace) -> None:
        """Replace the stored row."""
        if namespace.id not in self._state.namespaces:
            raise NotFound("namespace not found")
        self._state.namespaces[namespace.id] = namespace

    async def delete(self, namespace_id: uuid.UUID) -> None:
        """Remove a namespace."""
        if self._state.namespaces.pop(namespace_id, None) is None:
            raise NotFound("namespace not found")
        self._state.bindings.pop(namespace_id, None)

    def _name_taken(self, namespace: Namespace) -> bool:
        return any(
            n.catalog_id == namespace.catalog_id and n.path == namespace.path
            for n in self._state.namespaces.values()
        ) or any(
            c.namespace_id == namespace.parent_id and c.name == namespace.name
            for c in self._state.collections.values()
        )
