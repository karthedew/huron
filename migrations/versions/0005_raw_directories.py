"""Reserve paths for explicitly bound organizations without touching legacy data."""

from alembic import op

revision = "0005_raw_directories"
down_revision = "0004_catalog_membership"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create an empty directory queue."""
    op.execute("""create table huron.directories (
        id uuid constraint pk_directories primary key,
        organization_id uuid not null constraint fk_directories_organization_id references huron.organizations(id),
        catalog_id uuid constraint fk_directories_catalog_id references huron.catalogs(id),
        kind text not null, profile text not null, signature text not null,
        path text not null, state text not null, parents jsonb not null, inode text,
        constraint uq_directories_profile_path unique(profile,path),
        constraint ck_directories_state check (state in ('pending','blocked','ready')),
        constraint ck_directories_kind check (kind in ('organization','catalog','namespace','collection')),
        constraint ck_directories_identity check ((state='ready')=(inode is not null))
    )""")
    op.execute(
        "create unique index uq_directories_profile on huron.directories(profile) where kind='organization'"
    )
    op.execute(
        "create unique index uq_directories_signature on huron.directories(signature) where kind='organization'"
    )
    for key in ("organization_id", "catalog_id", "profile,state,id"):
        op.execute(
            f"create index ix_directories_{key.replace(',', '_')} on huron.directories({key})"
        )


def downgrade() -> None:
    """Prevent loss of an existing reservation, including a pending write."""
    op.execute("lock table huron.directories in access exclusive mode")
    op.execute("""do $$ begin
        if exists(select 1 from huron.directories) then
            raise exception 'preserve and reconcile registered directories before rollback';
        end if;
    end $$""")
    op.execute("drop table huron.directories")
