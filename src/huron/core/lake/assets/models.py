"""Immutable references to descriptions, concept maps and relationship evidence."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    import uuid
    from datetime import datetime

__all__ = ["Asset", "ConceptMap", "NativeKind", "Relation", "Relationship", "RelationshipView"]

type NativeKind = Literal["icechunk", "iceberg"]
type Relation = Literal["equivalent", "derived_from", "related"]


@dataclass(frozen=True, slots=True)
class ConceptMap:
    """One reviewed mapping from a resolved profile's field names to local concept IDs."""

    id: uuid.UUID
    schema_id: uuid.UUID
    version: int
    fields: dict[str, str]
    created_at: datetime
    created_by: str

    def reference(self) -> dict[str, Any]:
        """Keep the exact profile and mapping version with each relationship endpoint."""
        return {"id": str(self.id), "schema_id": str(self.schema_id), "version": self.version}

    def as_dict(self) -> dict[str, Any]:
        """Return the mapping and its author."""
        return {
            **self.reference(),
            "fields": self.fields,
            "created_at": self.created_at.isoformat(),
            "created_by": self.created_by,
        }


@dataclass(frozen=True, slots=True)
class Asset:
    """A local description pinned to a collection version or namespace binding revision."""

    id: uuid.UUID
    catalog_id: uuid.UUID
    namespace_id: uuid.UUID
    kind: Literal["collection", "icechunk", "iceberg"]
    level: str
    reference: str
    revision: int
    mapping_id: uuid.UUID
    metadata: dict[str, Any]
    created_at: datetime
    created_by: str

    def as_dict(self) -> dict[str, Any]:
        """Return the captured metadata without interpreting the data format."""
        return {
            "id": str(self.id),
            "catalog_id": str(self.catalog_id),
            "namespace_id": str(self.namespace_id),
            "kind": self.kind,
            "level": self.level,
            "reference": self.reference,
            "revision": self.revision,
            "mapping_id": str(self.mapping_id),
            "metadata": self.metadata,
            "created_at": self.created_at.isoformat(),
            "created_by": self.created_by,
        }


@dataclass(frozen=True, slots=True)
class Relationship:
    """An author's assertion about two particular asset descriptions."""

    id: uuid.UUID
    source_id: uuid.UUID
    target_id: uuid.UUID
    relation: Relation
    evidence: str
    created_at: datetime
    created_by: str


@dataclass(frozen=True, slots=True)
class RelationshipView:
    """An assertion with the original concept references for each endpoint."""

    relationship: Relationship
    source_mapping: ConceptMap
    target_mapping: ConceptMap

    def as_dict(self) -> dict[str, Any]:
        """Render both references without resolving newer mapping versions."""
        edge = self.relationship
        return {
            "id": str(edge.id),
            "source_id": str(edge.source_id),
            "target_id": str(edge.target_id),
            "relation": edge.relation,
            "evidence": edge.evidence,
            "created_at": edge.created_at.isoformat(),
            "created_by": edge.created_by,
            "source_mapping": self.source_mapping.reference(),
            "target_mapping": self.target_mapping.reference(),
        }
