"""Keep the old inventory as an archive and add account grants and collection schema pins."""

from alembic import op

revision = "0003_metadata_catalog"
down_revision = "0002_organization_catalog_roles"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Move old inventory rows intact, without accessing storage."""
    op.execute("create schema huron_file_archive")
    for table in ("files", "commits"):
        op.execute(f"alter table huron.{table} drop constraint fk_{table}_collection_id")
        op.execute(f"alter table huron.{table} set schema huron_file_archive")
    op.execute("alter table huron.collections drop column file_count")
    op.execute(
        "alter table huron.collections add schema_id uuid"
        " constraint fk_collections_schema_id references huron.schemas(id)"
    )
    op.execute("create index ix_collections_schema_id on huron.collections(schema_id)")
    op.execute(
        "create table huron.users (id uuid constraint pk_users primary key,"
        " issuer text not null, subject text not null,"
        " constraint uq_users_issuer_subject unique (issuer, subject))"
    )
    op.execute(
        "create table huron.user_grants (id uuid default gen_random_uuid() constraint pk_user_grants primary key,"
        " organization_id uuid constraint fk_user_grants_organization_id references huron.organizations(id) on delete cascade,"
        " catalog_id uuid constraint fk_user_grants_catalog_id references huron.catalogs(id) on delete cascade,"
        " role text not null, user_id uuid not null constraint fk_user_grants_user_id references huron.users(id),"
        " constraint uq_user_grants_organization_id_catalog_id_role_user_id unique nulls not distinct"
        " (organization_id,catalog_id,role,user_id), constraint ck_user_grants_role_scope check ("
        " (num_nonnulls(organization_id,catalog_id)=0 and role='platform_admin') or"
        " (organization_id is not null and catalog_id is null and role='org_admin') or"
        " (num_nonnulls(organization_id,catalog_id)=1 and role in ('catalog_admin','contributor','reader'))))"
    )
    op.execute("create index ix_user_grants_user_id on huron.user_grants(user_id)")
    op.execute("create index ix_user_grants_catalog_id on huron.user_grants(catalog_id)")
    op.execute(
        "alter table huron.collections add creator_id uuid constraint fk_collections_creator_id references huron.users(id)"
    )


def downgrade() -> None:
    """Restore the inventory. PostgreSQL refuses orphaned archive rows without deleting them."""
    for table in ("commits", "files"):
        op.execute(f"alter table huron_file_archive.{table} set schema huron")
        cascade = " on delete cascade" if table == "commits" else ""
        op.execute(
            f"alter table huron.{table} add constraint fk_{table}_collection_id"
            f" foreign key (collection_id) references huron.collections(id){cascade}"
        )
    op.execute("drop schema huron_file_archive")
    op.execute("alter table huron.collections add file_count integer not null default 0")
    op.execute(
        "update huron.collections c set file_count = f.n from"
        " (select collection_id, count(*) n from huron.files group by collection_id) f"
        " where c.id=f.collection_id"
    )
    op.execute("alter table huron.collections alter file_count drop default")
    op.execute(
        "alter table huron.collections add constraint ck_collections_file_count check (file_count >= 0)"
    )
    op.execute("alter table huron.collections drop column schema_id")
    op.execute("alter table huron.collections drop column creator_id")
    op.execute("drop table huron.user_grants")
    op.execute("drop table huron.users")
