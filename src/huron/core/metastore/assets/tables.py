"""Immutable field mappings, local descriptions and assertion evidence."""

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Table,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB

from huron.core.metastore.tables import metadata

__all__ = ["assets", "concept_maps", "relationships"]

concept_maps = Table(
    "concept_maps",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("schema_id", Uuid, ForeignKey("huron.schemas.id"), nullable=False),
    Column("version", BigInteger, nullable=False),
    Column("fields", JSONB, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("created_by", Text, nullable=False),
    UniqueConstraint("schema_id", "version"),
    CheckConstraint("version between 1 and 9007199254740991", name="version"),
    CheckConstraint("jsonb_typeof(fields) = 'object' and fields <> '{}'::jsonb", name="fields"),
)

assets = Table(
    "assets",
    metadata,
    Column("id", Uuid, primary_key=True),
    # Historical addresses survive deletion of their live catalog or namespace.
    Column("catalog_id", Uuid, nullable=False),
    Column("namespace_id", Uuid, nullable=False),
    Column("kind", Text, nullable=False),
    Column("level", Text, nullable=False),
    Column("reference", Text, nullable=False),
    Column("revision", BigInteger, nullable=False),
    Column("mapping_id", Uuid, ForeignKey("huron.concept_maps.id"), nullable=False, index=True),
    Column("metadata", JSONB, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("created_by", Text, nullable=False),
    Index(None, "namespace_id", "id"),
    CheckConstraint("kind in ('collection','icechunk','iceberg')", name="kind"),
    CheckConstraint("btrim(level) <> ''", name="level"),
    CheckConstraint("btrim(reference) <> ''", name="reference"),
    CheckConstraint("revision between 1 and 9007199254740991", name="revision"),
    CheckConstraint("jsonb_typeof(metadata) = 'object'", name="metadata"),
)

relationships = Table(
    "relationships",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("source_id", Uuid, ForeignKey("huron.assets.id"), nullable=False),
    Column("target_id", Uuid, ForeignKey("huron.assets.id"), nullable=False),
    Column("relation", Text, nullable=False),
    Column("evidence", Text, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("created_by", Text, nullable=False),
    Index(None, "source_id", "id"),
    Index(None, "target_id", "id"),
    CheckConstraint("source_id <> target_id", name="endpoints"),
    CheckConstraint("relation in ('equivalent','derived_from','related')", name="relation"),
    CheckConstraint("btrim(evidence) <> ''", name="evidence"),
)
