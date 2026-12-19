"""Keep the active authorization revision and the administrator it configured."""

from alembic import op

revision = "0008_authorization_config"
down_revision = "0007_browse_indexes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Leave the first revision to startup, which knows the existing administrator."""
    op.execute("""create table huron.authorization_config (
        singleton boolean constraint pk_authorization_config primary key,
        revision bigint not null,
        fingerprint text not null,
        platform_admin_group text not null,
        platform_admin_user_id uuid,
        policy text,
        declared_names text[],
        owns_group boolean not null,
        constraint ck_authorization_config_singleton check (singleton),
        constraint ck_authorization_config_revision check (revision between 1 and 9007199254740991)
    )""")


def downgrade() -> None:
    """Prevent an older replica from restoring grants after a downgrade."""
    op.execute("lock table huron.authorization_config in access exclusive mode")
    op.execute("""do $$ begin
        if exists(select 1 from huron.authorization_config) then
            raise exception 'cannot downgrade an active authorization revision';
        end if;
    end $$""")
    op.execute("drop table huron.authorization_config")
