"""A self-contained snapshot of each authorized request and its latest outcome."""

from sqlalchemy import (
    ARRAY,
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    Index,
    Table,
    Text,
    Uuid,
    text,
)

from huron.core.metastore.tables import metadata

# The original resource IDs are historical evidence. Deleting a user or a local
# resource must neither cascade to these records nor prevent the deletion.
provision_requests = Table(
    "provision_requests",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("catalog_id", Uuid, nullable=False),
    Column("namespace_id", Uuid, nullable=False),
    Column("binding_revision", BigInteger, nullable=False),
    Column("parent_revision", BigInteger, nullable=False),
    Column("deployment", Text, nullable=False),
    Column("realm", Text, nullable=False),
    Column("native_catalog", Text, nullable=False),
    Column("native_namespace", ARRAY(Text), nullable=False),
    Column("native_identity", Text, nullable=False),
    Column("actor_subject", Text, nullable=False),
    Column("actor_display_name", Text, nullable=False),
    Column("actor_groups", ARRAY(Text), nullable=False),
    Column("actor_user_id", Uuid),
    Column("authorization_mode", Text, nullable=False),
    Column("actor_policy", Text),
    Column("kind", Text, nullable=False),
    Column("name", Text, nullable=False),
    Column("receipt", Text, nullable=False),
    Column("state", Text, nullable=False),
    Column("observed", Text, nullable=False),
    Column("group_deadline", DateTime(timezone=True)),
    CheckConstraint(
        "'00000000-0000-0000-0000-000000000000'::uuid not in (id,catalog_id,namespace_id)",
        name="ids",
    ),
    CheckConstraint(
        "binding_revision between 1 and 9007199254740991"
        " and parent_revision between 1 and 9007199254740991",
        name="revisions",
    ),
    CheckConstraint(
        "octet_length(deployment) between 1 and 64 and octet_length(realm) between 1 and 64"
        " and octet_length(native_identity) between 1 and 128 and native_catalog <> ''"
        " and octet_length(native_catalog) + octet_length(array_to_string(native_namespace,''))"
        " <= 1024 and cardinality(native_namespace) between 1 and 16"
        " and array_ndims(native_namespace) = 1 and array_lower(native_namespace,1) = 1"
        " and array_position(native_namespace,null) is null and '' <> all(native_namespace)",
        name="target",
    ),
    CheckConstraint(
        "actor_subject <> '' and authorization_mode in ('directory','internal','oidc_groups')"
        " and (cardinality(actor_groups) = 0 or (array_ndims(actor_groups) = 1"
        " and array_lower(actor_groups,1) = 1 and array_position(actor_groups,null) is null))",
        name="actor",
    ),
    CheckConstraint("kind in ('namespace','icechunk')", name="kind"),
    CheckConstraint("name ~ '[^[:space:]]' and octet_length(name) <= 1024", name="name"),
    CheckConstraint("receipt ~ '[^[:space:]]'", name="receipt"),
    CheckConstraint(
        "state in ('pending','dispatched','blocked','applied','cancelled')", name="state"
    ),
    CheckConstraint("observed in ('unknown','missing','conflict','matched')", name="observed"),
    Index(None, "namespace_id", "id"),
    Index(
        "uq_provision_requests_target",
        "namespace_id",
        "binding_revision",
        "kind",
        "name",
        unique=True,
        postgresql_where=text("state <> 'cancelled'"),
    ),
)
