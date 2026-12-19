"""Active authorization settings, users and role assignments."""

from __future__ import annotations

from sqlalchemy import (
    ARRAY,
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Table,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)

from huron.core.metastore.tables import metadata

__all__ = ["authorization_config", "grants", "user_grants", "users"]

authorization_config = Table(
    "authorization_config",
    metadata,
    Column("singleton", Boolean, primary_key=True),
    Column("revision", BigInteger, nullable=False),
    Column("fingerprint", Text, nullable=False),
    Column("platform_admin_group", Text, nullable=False),
    # A configured administrator can sign in for the first time after startup.
    Column("platform_admin_user_id", Uuid),
    Column("policy", Text),
    Column("declared_names", ARRAY(Text)),
    Column("owns_group", Boolean, nullable=False),
    CheckConstraint("singleton", name="singleton"),
    CheckConstraint("revision between 1 and 9007199254740991", name="revision"),
)

users = Table(
    "users",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("issuer", Text, nullable=False),
    Column("subject", Text, nullable=False),
    UniqueConstraint("issuer", "subject"),
)

user_grants = Table(
    "user_grants",
    metadata,
    Column("id", Uuid, primary_key=True, server_default=text("gen_random_uuid()")),
    Column("organization_id", Uuid, ForeignKey("huron.organizations.id", ondelete="CASCADE")),
    Column("catalog_id", Uuid, ForeignKey("huron.catalogs.id", ondelete="CASCADE")),
    Column("role", Text, nullable=False),
    Column("user_id", Uuid, ForeignKey("huron.users.id"), nullable=False),
    UniqueConstraint(
        "organization_id", "catalog_id", "role", "user_id", postgresql_nulls_not_distinct=True
    ),
    CheckConstraint(
        "(num_nonnulls(organization_id, catalog_id) = 0 and role = 'platform_admin')"
        " or (organization_id is not null and catalog_id is null and role = 'org_admin')"
        " or (num_nonnulls(organization_id, catalog_id) = 1"
        " and role in ('catalog_admin', 'contributor', 'reader'))",
        name="role_scope",
    ),
    Index(None, "user_id"),
    Index(None, "catalog_id"),
)

grants = Table(
    "grants",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("scope_type", Text, nullable=False),
    Column("scope_id", Uuid, nullable=True),
    Column("role", Text, nullable=False),
    Column("ldap_group", Text, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("created_by", Text, nullable=False),
    UniqueConstraint(
        "scope_type", "scope_id", "role", "ldap_group", postgresql_nulls_not_distinct=True
    ),
    CheckConstraint("(scope_type = 'platform') = (scope_id is null)", name="scope_id"),
    CheckConstraint(
        "(role = 'platform_admin' and scope_type = 'platform')"
        " or (role = 'org_admin' and scope_type = 'organization')"
        " or (role in ('catalog_admin', 'contributor', 'reader')"
        " and scope_type in ('organization', 'catalog'))",
        name="role_scope",
    ),
    Index(None, "ldap_group"),
    Index(None, "scope_type", "scope_id"),
)
