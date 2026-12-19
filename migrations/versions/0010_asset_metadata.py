"""Keep explicit local concept mappings, asset descriptions and their relationships."""

from alembic import op

revision = "0010_asset_metadata"
down_revision = "0009_backend_bindings"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Leave existing resources undescribed until an authorized user records a snapshot."""
    op.execute("""create table huron.concept_maps (
        id uuid constraint pk_concept_maps primary key,
        schema_id uuid not null constraint fk_concept_maps_schema_id references huron.schemas(id),
        version bigint not null,
        fields jsonb not null,
        created_at timestamptz not null,
        created_by text not null,
        constraint uq_concept_maps_schema_id_version unique (schema_id, version),
        constraint ck_concept_maps_version check (version between 1 and 9007199254740991),
        constraint ck_concept_maps_fields check (jsonb_typeof(fields) = 'object' and fields <> '{}'::jsonb)
    )""")
    # Live resources can disappear. Keep the original catalog and namespace IDs for visibility checks.
    op.execute("""create table huron.assets (
        id uuid constraint pk_assets primary key,
        catalog_id uuid not null,
        namespace_id uuid not null,
        kind text not null,
        level text not null,
        reference text not null,
        revision bigint not null,
        mapping_id uuid not null constraint fk_assets_mapping_id references huron.concept_maps(id),
        metadata jsonb not null,
        created_at timestamptz not null,
        created_by text not null,
        constraint ck_assets_kind check (kind in ('collection','icechunk','iceberg')),
        constraint ck_assets_level check (btrim(level) <> ''),
        constraint ck_assets_reference check (btrim(reference) <> ''),
        constraint ck_assets_revision check (revision between 1 and 9007199254740991),
        constraint ck_assets_metadata check (jsonb_typeof(metadata) = 'object')
    )""")
    op.execute("create index ix_assets_mapping_id on huron.assets(mapping_id)")
    op.execute("""create table huron.relationships (
        id uuid constraint pk_relationships primary key,
        source_id uuid not null constraint fk_relationships_source_id references huron.assets(id),
        target_id uuid not null constraint fk_relationships_target_id references huron.assets(id),
        relation text not null,
        evidence text not null,
        created_at timestamptz not null,
        created_by text not null,
        constraint ck_relationships_endpoints check (source_id <> target_id),
        constraint ck_relationships_relation check (relation in ('equivalent','derived_from','related')),
        constraint ck_relationships_evidence check (btrim(evidence) <> '')
    )""")
    op.execute("create index ix_relationships_source_id on huron.relationships(source_id)")
    op.execute("create index ix_relationships_target_id on huron.relationships(target_id)")


def downgrade() -> None:
    """Prevent the loss of any mapping, snapshot or assertion."""
    op.execute(
        "lock table huron.concept_maps, huron.assets, huron.relationships in access exclusive mode"
    )
    # Every snapshot needs a mapping and every assertion needs two snapshots.
    op.execute("""do $$ begin
        if exists(select 1 from huron.concept_maps) then
            raise exception 'cannot downgrade recorded asset metadata';
        end if;
    end $$""")
    op.execute("drop table huron.relationships")
    op.execute("drop table huron.assets")
    op.execute("drop table huron.concept_maps")
