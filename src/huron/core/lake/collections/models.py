"""Collections: metadata records at the leaves of the catalog hierarchy."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import uuid
    from datetime import datetime

    from huron.core.lake.schemas.models import SchemaRef

__all__ = ["UNSET", "Collection", "CollectionView", "Search", "State", "Unset", "Update"]


class State(StrEnum):
    """The lifecycle state of a collection."""

    DRAFT = "draft"
    ACTIVE = "active"
    INCOMPLETE = "incomplete"


class Unset:
    """Marks an update field the caller did not send."""

    def __repr__(self) -> str:
        return "UNSET"


UNSET = Unset()


@dataclass(frozen=True, slots=True)
class Collection:
    """A collection row."""

    id: uuid.UUID
    catalog_id: uuid.UUID
    namespace_id: uuid.UUID
    name: str
    identifier: str
    state: State
    version: int
    metadata: dict[str, Any]
    schema_override: dict[str, Any] | None
    created_at: datetime
    created_by: str
    updated_at: datetime
    activated_at: datetime | None = None
    schema_id: uuid.UUID | None = None
    creator_id: uuid.UUID | None = None

    @property
    def settled(self) -> bool:
        """Whether the collection has been activated."""
        return self.state is not State.DRAFT


@dataclass(frozen=True, slots=True)
class Search:
    """Filters of a catalog search: free text, exact labels and states."""

    q: str | None = None
    labels: tuple[tuple[str, str], ...] = ()
    states: frozenset[State] = frozenset({State.ACTIVE, State.INCOMPLETE})


@dataclass(frozen=True, slots=True)
class Update:
    """Changes to metadata, the registry pin or the inline override. ``UNSET`` keeps a field."""

    metadata_patch: dict[str, Any] | Unset = UNSET
    schema_override: dict[str, Any] | Unset | None = UNSET
    schema_id: uuid.UUID | Unset | None = UNSET


@dataclass(frozen=True, slots=True)
class CollectionView:
    """A collection as the API shows it."""

    collection: Collection
    organization: str
    catalog: str
    namespace_path: str
    schema: SchemaRef
    problems: list[dict[str, str]] = field(default_factory=list)
    storage: str | None = None

    def as_dict(self) -> dict[str, Any]:
        """Render for the API."""
        c = self.collection
        return {
            "id": str(c.id),
            "identifier": c.identifier,
            "organization": self.organization,
            "catalog": self.catalog,
            "namespace": self.namespace_path,
            "name": c.name,
            "state": str(c.state),
            "version": c.version,
            "metadata": c.metadata,
            "schema_override": c.schema_override,
            "schema": self.schema.as_dict(),
            "schema_id": str(c.schema_id) if c.schema_id else None,
            "created_at": c.created_at.isoformat(),
            "created_by": c.created_by,
            "updated_at": c.updated_at.isoformat(),
            "activated_at": None if c.activated_at is None else c.activated_at.isoformat(),
            "problems": self.problems,
            **({"storage": self.storage} if self.storage else {}),
        }
