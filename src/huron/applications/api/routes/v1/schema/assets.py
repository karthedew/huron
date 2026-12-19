"""Local descriptive metadata and references to its concept mappings."""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from huron.core.lake.assets.models import NativeKind, Relation


class MappingIn(BaseModel):
    """Map descriptive fields to concept IDs for one registry entry."""

    model_config = ConfigDict(extra="forbid")
    fields: dict[str, str]
    expected_version: int = Field(
        default=0, ge=0, strict=True, description="Latest mapping version. Zero starts a series."
    )


class MappingRef(BaseModel):
    """The exact mapping and registry entry for a description."""

    id: UUID
    schema_id: UUID
    version: int


class MappingOut(MappingRef):
    """A published field mapping."""

    fields: dict[str, str]
    created_at: datetime
    created_by: str


class CollectionAssetIn(BaseModel):
    """Capture metadata from the reviewed version of a settled collection."""

    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1, strict=True)
    mapping_id: UUID
    level: str = Field(min_length=1)


class NativeAssetIn(BaseModel):
    """Describe an analytical asset under the reviewed namespace binding."""

    model_config = ConfigDict(extra="forbid")
    namespace_id: UUID
    revision: int = Field(ge=1, strict=True, description="Current namespace binding revision.")
    kind: NativeKind
    reference: str = Field(min_length=1)
    mapping_id: UUID
    level: str = Field(min_length=1)
    metadata: dict[str, Any]


class AssetOut(BaseModel):
    """An immutable description of a collection, repository or table."""

    id: UUID
    catalog_id: UUID
    namespace_id: UUID
    kind: Literal["collection", "icechunk", "iceberg"]
    level: str
    reference: str
    revision: int
    mapping_id: UUID
    metadata: dict[str, Any]
    created_at: datetime
    created_by: str


class RelationshipIn(BaseModel):
    """An assertion about two local asset descriptions."""

    model_config = ConfigDict(extra="forbid")
    source_id: UUID
    target_id: UUID
    relation: Relation
    evidence: str = Field(min_length=1)


class RelationshipOut(RelationshipIn):
    """An assertion with its author, evidence and original mapping references."""

    id: UUID
    created_at: datetime
    created_by: str
    source_mapping: MappingRef
    target_mapping: MappingRef
