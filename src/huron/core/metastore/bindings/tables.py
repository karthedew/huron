"""Current claims and unlink revisions for Polaris resources."""

from sqlalchemy import (
    ARRAY,
    BigInteger,
    CheckConstraint,
    Column,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Table,
    Text,
    UniqueConstraint,
    Uuid,
)

from huron.core.metastore.tables import metadata

backend_bindings = Table(
    "backend_bindings",
    metadata,
    Column("resource_id", Uuid, primary_key=True),
    Column("catalog_id", Uuid, ForeignKey("huron.catalogs.id", ondelete="CASCADE"), nullable=False),
    Column("namespace_id", Uuid),
    Column("revision", BigInteger, nullable=False),
    Column("state", Text, nullable=False),
    Column("deployment", Text),
    Column("realm", Text),
    Column("native_catalog", Text),
    Column("native_namespace", ARRAY(Text)),
    Column("native_identity", Text),
    ForeignKeyConstraint(
        ["catalog_id", "namespace_id"],
        ["huron.namespaces.catalog_id", "huron.namespaces.id"],
        name="fk_backend_bindings_catalog_namespace",
        ondelete="CASCADE",
    ),
    CheckConstraint("resource_id = coalesce(namespace_id, catalog_id)", name="resource"),
    CheckConstraint("revision between 1 and 9007199254740991", name="revision"),
    CheckConstraint(
        "(state = 'unlinked' and num_nonnulls(deployment, realm, native_catalog,"
        " native_namespace, native_identity) = 0)"
        " or (state = 'unverified' and num_nulls(deployment, realm, native_catalog,"
        " native_namespace, native_identity) = 0)",
        name="state",
    ),
    CheckConstraint(
        "octet_length(deployment) between 1 and 64 and octet_length(realm) between 1 and 64"
        " and octet_length(native_identity) between 1 and 128 and native_catalog <> ''"
        " and octet_length(native_catalog) + octet_length(array_to_string(native_namespace, ''))"
        " <= 1024 and ((namespace_id is null and cardinality(native_namespace) = 0)"
        " or (namespace_id is not null and cardinality(native_namespace) between 1 and 16"
        " and array_ndims(native_namespace) = 1 and array_lower(native_namespace, 1) = 1"
        " and array_position(native_namespace, null) is null and '' <> all(native_namespace)))",
        name="target",
    ),
    UniqueConstraint(
        "deployment",
        "realm",
        "native_catalog",
        "native_namespace",
        name="uq_backend_bindings_target",
    ),
    UniqueConstraint("deployment", "realm", "native_identity", name="uq_backend_bindings_identity"),
    Index(None, "catalog_id", "namespace_id"),
)
