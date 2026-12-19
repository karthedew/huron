"""Persistence port for namespaces."""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    import uuid
    from collections.abc import Sequence

    from huron.core.lake.catalogs.models import Catalog
    from huron.core.lake.listing import ListOrder, Position
    from huron.core.lake.namespaces.models import Namespace, NamespaceView

__all__ = ["NamespaceStore"]


class NamespaceStore(Protocol):
    """Reads and writes namespaces."""

    async def insert(self, namespace: Namespace) -> None:
        """Insert one namespace. Raise ``NameTaken`` for a duplicate ID or sibling name.

        Raise ``Conflict`` if the store skips the insert.
        """
        ...

    async def get(self, namespace_id: uuid.UUID) -> Namespace | None:
        """The namespace with ``namespace_id``."""
        ...

    async def get_by_path(self, catalog_id: uuid.UUID, path: str) -> Namespace | None:
        """The namespace at ``path`` in the catalog."""
        ...

    async def children(
        self,
        catalog_id: uuid.UUID,
        parent_id: uuid.UUID | None,
        after: Position,
        limit: int,
        ordering: ListOrder | None = None,
    ) -> Sequence[Namespace]:
        """Direct children of ``parent_id`` (``None``: the catalog root), in the requested order."""
        ...

    async def views(
        self, catalog: Catalog, namespaces: Sequence[Namespace], drafts: bool
    ) -> Sequence[NamespaceView]:
        """Attach child counts, owner and storage flags in order. Count drafts only if allowed."""
        ...

    async def child_counts(self, namespace_id: uuid.UUID) -> tuple[int, int]:
        """``(child namespaces, collections)`` directly inside the namespace, drafts included."""
        ...

    async def draft_count(self, namespace_id: uuid.UUID) -> int:
        """How many draft collections are directly inside the namespace."""
        ...

    async def update(self, namespace: Namespace) -> None:
        """Update one namespace. Raise ``NotFound`` if the original ID no longer exists."""
        ...

    async def delete(self, namespace_id: uuid.UUID) -> None:
        """Delete one namespace. Raise ``NotFound`` if the original ID no longer exists."""
        ...
