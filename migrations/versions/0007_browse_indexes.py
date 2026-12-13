"""Index the existing browse order and isolate catalog-local identifier scans."""

from alembic import op

revision = "0007_browse_indexes"
down_revision = "0006_indexed_discovery"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Support keyset reads in the C collation used by the API."""
    op.execute(
        'create index ix_collections_browse on huron.collections(namespace_id, name collate "C") include (state)'
    )
    op.execute(
        "create index ix_collections_catalog_id_identifier on huron.collections(catalog_id, identifier)"
    )
    op.execute(
        'create index ix_namespaces_browse on huron.namespaces(catalog_id, parent_id, name collate "C")'
    )
    op.execute("drop index huron.ix_namespaces_catalog_id_parent_id")


def downgrade() -> None:
    """Restore the original namespace index and remove the new browse indexes."""
    op.execute(
        "create index ix_namespaces_catalog_id_parent_id on huron.namespaces(catalog_id, parent_id)"
    )
    op.execute("drop index huron.ix_namespaces_browse")
    op.execute("drop index huron.ix_collections_catalog_id_identifier")
    op.execute("drop index huron.ix_collections_browse")
