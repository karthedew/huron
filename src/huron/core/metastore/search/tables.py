"""Read projections, scope revisions and the durable embedding queue."""

from sqlalchemy import (
    ARRAY,
    REAL,
    BigInteger,
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Table,
    Text,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR

from huron.core.metastore.tables import metadata

documents = Table(
    "search_documents",
    metadata,
    Column("kind", Text, primary_key=True),
    Column("id", Uuid, primary_key=True),
    Column("organization_id", Uuid),
    Column("catalog_id", Uuid),
    Column("catalog", Text, nullable=False),
    Column("path", Text(collation="C"), nullable=False),
    Column("title", Text, nullable=False),
    Column("excerpt", Text, nullable=False),
    Column("state", Text, nullable=False),
    Column("schema_id", Uuid, index=True),
    Column("labels", JSONB),
    Column("title_key", Text(collation="C"), nullable=False, index=True),
    Column("name_key", Text(collation="C"), nullable=False, index=True),
    Column("spelling", Text),
    Column("draft_spelling", Text),
    Column("names", TSVECTOR, nullable=False),
    Column("terms", TSVECTOR, nullable=False),
    Column("body", TSVECTOR, nullable=False),
    Column("extra_names", Text),
    Column("extra_terms", Text),
    Column("extra_body", Text),
    Column("source_revision", BigInteger),
    Index(None, "path", "kind", "id"),
    Index(None, "catalog_id", "path"),
    Index(None, "names", postgresql_using="gin"),
    Index(
        "ix_search_documents_body_published",
        "body",
        postgresql_using="gin",
        postgresql_where=text("state<>'draft'"),
    ),
    Index(
        "ix_search_documents_body_drafts",
        "body",
        postgresql_using="gin",
        postgresql_where=text("state='draft'"),
    ),
    Index(None, "labels", postgresql_using="gin", postgresql_ops={"labels": "jsonb_path_ops"}),
    Index(
        "ix_search_documents_published",
        "spelling",
        postgresql_using="gin",
        postgresql_ops={"spelling": "gin_trgm_ops"},
        postgresql_where=text("state<>'draft'"),
    ),
    Index(
        "ix_search_documents_drafts",
        "draft_spelling",
        postgresql_using="gin",
        postgresql_ops={"draft_spelling": "gin_trgm_ops"},
        postgresql_where=text("state='draft'"),
    ),
    Index("ix_search_documents_extra_body", "id", postgresql_where=text("extra_body is not null")),
    Index(
        "ix_search_documents_extra_names", "id", postgresql_where=text("extra_names is not null")
    ),
)

pending = Table(
    "search_pending",
    metadata,
    Column("kind", Text, primary_key=True),
    Column("id", Uuid, primary_key=True),
)

revisions = Table(
    "search_revisions",
    metadata,
    Column("kind", Text, primary_key=True),
    Column("owner", Uuid, primary_key=True),
    Column("draft", Boolean, primary_key=True),
    Column("revision", Uuid, nullable=False),
    Column("semantic", Uuid),
)

jobs = Table(
    "search_jobs",
    metadata,
    Column("id", Uuid, ForeignKey("huron.collections.id", ondelete="CASCADE"), primary_key=True),
    Column("version", Integer, nullable=False),
    Column("queued_at", DateTime(timezone=True), nullable=False),
    Column("next_attempt", DateTime(timezone=True)),
    Column("attempts", Integer, nullable=False, server_default=text("0")),
    Column("lease", Uuid),
    Column("model", Text),
    Column("embedding", ARRAY(REAL)),
    Index(None, "next_attempt", "id", postgresql_where=text("next_attempt is not null")),
)
