"""Retain verified group evidence deadlines across provisioning worker restarts."""

from alembic import op

revision = "0013_provision_group_deadline"
down_revision = "0012_asset_search"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Leave old requests without a deadline. The worker cancels pending group requests."""
    op.execute("alter table huron.provision_requests add column group_deadline timestamptz")


def downgrade() -> None:
    """Protect recorded evidence and pending requests from workers that ignore expiry."""
    op.execute("lock table huron.provision_requests in access exclusive mode")
    op.execute("""do $$ begin
        if exists(select 1 from huron.provision_requests
                  where group_deadline is not null
                     or (authorization_mode = 'oidc_groups' and state = 'pending')) then
            raise exception 'cannot downgrade provision group evidence or pending group requests';
        end if;
    end $$""")
    op.execute("alter table huron.provision_requests drop column group_deadline")
