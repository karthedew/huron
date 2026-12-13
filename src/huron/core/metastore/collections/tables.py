"""The ``collections`` table."""

from __future__ import annotations

from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Table,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB

from huron.core.metastore.tables import metadata

__all__ = ["collections"]

collections = Table(
    "collections",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("catalog_id", Uuid, ForeignKey("huron.catalogs.id"), nullable=False),
    Column("namespace_id", Uuid, nullable=False),
    ForeignKeyConstraint(
        ["catalog_id", "namespace_id"],
        ["huron.namespaces.catalog_id", "huron.namespaces.id"],
        name="fk_collections_catalog_parent",
    ),
    Column("name", Text, nullable=False),
    Column("identifier", Text, nullable=False, unique=True),
    Column("state", Text, nullable=False),
    Column("version", Integer, nullable=False),
    Column("metadata", JSONB, nullable=False),
    Column("schema_override", JSONB, nullable=True),
    Column("schema_id", Uuid, ForeignKey("huron.schemas.id"), index=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("created_by", Text, nullable=False),
    Column("creator_id", Uuid, ForeignKey("huron.users.id")),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    Column("activated_at", DateTime(timezone=True), nullable=True),
    UniqueConstraint("namespace_id", "name"),
    CheckConstraint("state in ('draft', 'active', 'incomplete')", name="state"),
    Index(None, "catalog_id", "identifier"),
    # Keep name a column: Alembic reflects the collation as a column modifier.
    Index(
        "ix_collections_browse",
        "namespace_id",
        "name",
        postgresql_ops={"name": 'COLLATE "C"'},
        postgresql_include=["state"],
    ),
    Index(None, "catalog_id", "state"),
    Index(
        "ix_collections_metadata",
        "metadata",
        postgresql_using="gin",
        postgresql_ops={"metadata": "jsonb_path_ops"},
    ),
)
