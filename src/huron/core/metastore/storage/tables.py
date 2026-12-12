"""The directory queue and observed filesystem identities."""

from sqlalchemy import (
    CheckConstraint,
    Column,
    ForeignKey,
    Index,
    Table,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB

from huron.core.metastore.tables import metadata

directories = Table(
    "directories",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("organization_id", Uuid, ForeignKey("huron.organizations.id"), nullable=False),
    Column("catalog_id", Uuid, ForeignKey("huron.catalogs.id")),
    Column("kind", Text, nullable=False),
    Column("profile", Text, nullable=False),
    Column("signature", Text, nullable=False),
    Column("path", Text, nullable=False),
    Column("state", Text, nullable=False),
    Column("parents", JSONB, nullable=False),
    Column("inode", Text),
    UniqueConstraint("profile", "path"),
    CheckConstraint("state in ('pending','blocked','ready')", name="state"),
    CheckConstraint("kind in ('organization','catalog','namespace','collection')", name="kind"),
    CheckConstraint("(state='ready')=(inode is not null)", name="identity"),
    Index(
        "uq_directories_profile",
        "profile",
        unique=True,
        postgresql_where=text("kind='organization'"),
    ),
    Index(
        "uq_directories_signature",
        "signature",
        unique=True,
        postgresql_where=text("kind='organization'"),
    ),
    Index(None, "organization_id"),
    Index(None, "catalog_id"),
    Index(None, "profile", "state", "id"),
)
