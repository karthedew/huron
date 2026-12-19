"""Record explicit Polaris claims and keep revisions after unlinking."""

from alembic import op

revision = "0009_backend_bindings"
down_revision = "0008_authorization_config"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Leave existing catalogs and namespaces unlinked at revision zero."""
    op.execute("""create table huron.backend_bindings (
        resource_id uuid constraint pk_backend_bindings primary key,
        catalog_id uuid not null constraint fk_backend_bindings_catalog_id
            references huron.catalogs(id) on delete cascade,
        namespace_id uuid,
        revision bigint not null,
        state text not null,
        deployment text,
        realm text,
        native_catalog text,
        native_namespace text[],
        native_identity text,
        constraint fk_backend_bindings_catalog_namespace foreign key (catalog_id, namespace_id)
            references huron.namespaces(catalog_id, id) on delete cascade,
        constraint ck_backend_bindings_resource check (resource_id = coalesce(namespace_id, catalog_id)),
        constraint ck_backend_bindings_revision check (revision between 1 and 9007199254740991),
        constraint ck_backend_bindings_state check (
            (state = 'unlinked' and num_nonnulls(deployment, realm, native_catalog, native_namespace, native_identity) = 0)
            or (state = 'unverified' and num_nulls(deployment, realm, native_catalog, native_namespace, native_identity) = 0)
        ),
        constraint ck_backend_bindings_target check (
            octet_length(deployment) between 1 and 64 and octet_length(realm) between 1 and 64
            and octet_length(native_identity) between 1 and 128 and native_catalog <> ''
            and octet_length(native_catalog) + octet_length(array_to_string(native_namespace, '')) <= 1024
            and ((namespace_id is null and cardinality(native_namespace) = 0)
                or (namespace_id is not null and cardinality(native_namespace) between 1 and 16
                    and array_ndims(native_namespace) = 1 and array_lower(native_namespace, 1) = 1
                    and array_position(native_namespace, null) is null and '' <> all(native_namespace)))
        ),
        constraint uq_backend_bindings_target unique (deployment, realm, native_catalog, native_namespace),
        constraint uq_backend_bindings_identity unique (deployment, realm, native_identity)
    )""")
    op.execute(
        "create index ix_backend_bindings_catalog_id_namespace_id"
        " on huron.backend_bindings(catalog_id, namespace_id)"
    )


def downgrade() -> None:
    """Never discard a claim or reset a revision retained for stale clients."""
    op.execute("lock table huron.backend_bindings in access exclusive mode")
    op.execute("""do $$ begin
        if exists(select 1 from huron.backend_bindings) then
            raise exception 'cannot downgrade recorded binding revisions';
        end if;
    end $$""")
    op.execute("drop table huron.backend_bindings")
