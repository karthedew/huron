"""Keep original provisioning requests across link changes and recovery."""

from alembic import op

revision = "0011_provision_requests"
down_revision = "0010_asset_metadata"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Preserve independent evidence when a catalog, namespace or user disappears."""
    op.execute("""create table huron.provision_requests (
        id uuid constraint pk_provision_requests primary key,
        catalog_id uuid not null,
        namespace_id uuid not null,
        binding_revision bigint not null,
        parent_revision bigint not null,
        deployment text not null,
        realm text not null,
        native_catalog text not null,
        native_namespace text[] not null,
        native_identity text not null,
        actor_subject text not null,
        actor_display_name text not null,
        actor_groups text[] not null,
        actor_user_id uuid,
        authorization_mode text not null,
        actor_policy text,
        kind text not null,
        name text not null,
        receipt text not null,
        state text not null,
        observed text not null,
        constraint ck_provision_requests_ids check (
            '00000000-0000-0000-0000-000000000000'::uuid not in (id,catalog_id,namespace_id)),
        constraint ck_provision_requests_revisions check (
            binding_revision between 1 and 9007199254740991
            and parent_revision between 1 and 9007199254740991),
        constraint ck_provision_requests_target check (
            octet_length(deployment) between 1 and 64 and octet_length(realm) between 1 and 64
            and octet_length(native_identity) between 1 and 128 and native_catalog <> ''
            and octet_length(native_catalog) + octet_length(array_to_string(native_namespace,'')) <= 1024
            and cardinality(native_namespace) between 1 and 16
            and array_ndims(native_namespace) = 1 and array_lower(native_namespace,1) = 1
            and array_position(native_namespace,null) is null and '' <> all(native_namespace)),
        constraint ck_provision_requests_actor check (
            actor_subject <> '' and authorization_mode in ('directory','internal','oidc_groups')
            and (cardinality(actor_groups) = 0 or (array_ndims(actor_groups) = 1
            and array_lower(actor_groups,1) = 1 and array_position(actor_groups,null) is null))),
        constraint ck_provision_requests_kind check (kind in ('namespace','icechunk')),
        constraint ck_provision_requests_name check (name ~ '[^[:space:]]' and octet_length(name) <= 1024),
        constraint ck_provision_requests_receipt check (receipt ~ '[^[:space:]]'),
        constraint ck_provision_requests_state check (state in ('pending','dispatched','blocked','applied','cancelled')),
        constraint ck_provision_requests_observed check (observed in ('unknown','missing','conflict','matched'))
    )""")
    op.execute("""create unique index uq_provision_requests_target
        on huron.provision_requests(namespace_id,binding_revision,kind,name)
        where state <> 'cancelled'""")


def downgrade() -> None:
    """Refuse to discard pending work, receipts or final outcomes."""
    op.execute("lock table huron.provision_requests in access exclusive mode")
    op.execute("""do $$ begin
        if exists(select 1 from huron.provision_requests) then
            raise exception 'cannot downgrade recorded provision requests';
        end if;
    end $$""")
    op.execute("drop table huron.provision_requests")
