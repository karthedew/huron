"""Require the parent namespace and its child to belong to one catalog."""

from alembic import op

revision = "0004_catalog_membership"
down_revision = "0003_metadata_catalog"
branch_labels = None
depends_on = None

PARENTS = (("collections", "namespace_id"), ("namespaces", "parent_id"))


def upgrade() -> None:
    """Validate existing relationships and install the new keys in one transaction."""
    op.execute(
        "alter table huron.namespaces add constraint uq_namespaces_catalog_id_id"
        " unique (catalog_id,id)"
    )
    for table, column in PARENTS:
        op.execute(
            f"alter table huron.{table} add constraint fk_{table}_catalog_parent"
            f" foreign key (catalog_id,{column}) references huron.namespaces(catalog_id,id)"
        )
        op.execute(f"alter table huron.{table} drop constraint fk_{table}_{column}")


def downgrade() -> None:
    """Restore single-column references before removing the composite keys."""
    for table, column in PARENTS:
        op.execute(
            f"alter table huron.{table} add constraint fk_{table}_{column}"
            f" foreign key ({column}) references huron.namespaces(id)"
        )
        op.execute(f"alter table huron.{table} drop constraint fk_{table}_catalog_parent")
    op.execute("alter table huron.namespaces drop constraint uq_namespaces_catalog_id_id")
