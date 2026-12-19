"""Keep searchable snapshots and a durable set of missing or untrusted projections."""

from alembic import op

revision = "0012_asset_search"
down_revision = "0011_provision_requests"
branch_labels = None
depends_on = None

_EVENTS = {
    "insert": "new table as incoming",
    "update": "old table as outgoing new table as incoming",
    "delete": "old table as outgoing",
}

# Keep the same fields and ranks as 0006. Project from the source for both repairs
# and reads of untrusted rows. A join to pending IDs must precede expensive folding.
_SOURCES = {
    "collection": """
        select a.id,c.organization_id,a.catalog_id,c.name as catalog,a.identifier as path,
          a.name as fallback,a.metadata,a.state,a.schema_id,a.version::bigint as source_revision,
          '' as attributes
        from huron.collections a join huron.catalogs c on c.id=a.catalog_id
    """,
    "asset": """
        select a.id,c.organization_id,a.catalog_id,c.name as catalog,
          c.name||'.'||n.path||'.'||a.id as path,a.reference as fallback,a.metadata,
          '' as state,m.schema_id,a.revision as source_revision,
          concat_ws(' ',a.kind,a.level,a.reference,
              (select string_agg(huron.search_text(value),' ') from jsonb_each(a.metadata)
               where key not in ('title','description')),
              (select string_agg(huron.search_text(value),' ') from jsonb_each(
                  case when jsonb_typeof(a.metadata->'labels')='object'
                   then a.metadata->'labels' else '{}'::jsonb end))) as attributes
        from huron.assets a join huron.catalogs c on c.id=a.catalog_id
        join huron.namespaces n on (n.catalog_id,n.id)=(a.catalog_id,a.namespace_id)
        join huron.concept_maps m on m.id=a.mapping_id
    """,
}

_PROJECT = """
    create view huron.{kind}_projection as
    with source as ({source}), fields as (
        select *,coalesce(nullif(huron.search_text(metadata->'title'),''),fallback) as title,
          huron.search_text(metadata->'description') as description,
          case when jsonb_typeof(metadata->'labels')='object' then metadata->'labels' end as labels,
          concat_ws(' ',attributes,(select string_agg(huron.search_text(item),' ')
            from jsonb_array_elements(case when jsonb_typeof(metadata->'keywords')='array'
              then metadata->'keywords' else '[]'::jsonb end) as t(item))) as keywords
        from source
    ), inputs as (
        select *,huron.search_fold(title) as folded,
          huron.search_words(path||' '||title) as heading,
          huron.search_words(keywords) as tags,huron.search_words(description) as body
        from fields
    ), words as (
        select *,huron.search_vector(heading) as h,huron.search_vector(tags) as t,
          huron.search_vector(body) as b from inputs
    )
    select '{kind}'::text as kind,id,organization_id,catalog_id,catalog,path collate "C" as path,
        left(title,200) as title,left(description,300) as excerpt,state,schema_id,labels,
        left(folded,200) collate "C" as title_key,split_part(path,'.',-1) collate "C" as name_key,
        case when state<>'draft' then path||' '||left(folded,200) end as spelling,
        case when state='draft' then path||' '||left(folded,200) end as draft_spelling,
        h as names,h||t as terms,h||t||b as body,
        case when length(heading)>65536 then heading end as extra_names,
        case when length(heading)>65536 or length(tags)>65536 then heading||tags end as extra_terms,
        case when greatest(length(heading),length(tags),length(body))>65536
          then heading||tags||body end as extra_body,
        source_revision
    from words
"""

# Restrict each authoritative read to a pending ID before allowing outer word
# predicates. Flattening this lateral join can cause a scan of every source row.
_CURRENT = """
    select d.* from huron.search_documents d where d.kind='{kind}'
        and not exists(select from huron.search_pending p where p.kind='{kind}' and p.id=d.id)
    union all
    select d.* from huron.search_pending p cross join lateral (
        select * from huron.{kind}_projection d where d.id=p.id offset 0
    ) d where p.kind='{kind}'
"""

_ASSETS = """
    select d.*,a.kind as asset_kind,a.level
    from ({current}) d join huron.assets a
      on (a.id,a.catalog_id,a.revision)=(d.id,d.catalog_id,d.source_revision)
    where (a.kind='collection' and exists (
        select from huron.collections c where c.state<>'draft'
          and c.catalog_id=a.catalog_id and c.namespace_id=a.namespace_id
          and c.id=case when pg_input_is_valid(a.reference,'pg_catalog.uuid')
                        then a.reference::uuid end
    )) or (a.kind<>'collection' and exists (
        select from huron.backend_bindings b where b.resource_id=a.namespace_id
          and b.catalog_id=a.catalog_id and b.namespace_id=a.namespace_id
          and b.revision=a.revision and b.state<>'unlinked'
    ))
"""

_QUEUE = """
    if tg_op='UPDATE' then
        delete from huron.search_jobs j using incoming a where a.id=j.id and a.state='draft';
    end if;
    insert into huron.search_jobs (id,version,queued_at,next_attempt)
    select id,version,now(),now() from incoming where state<>'draft'
    on conflict (id) do update set version=excluded.version,queued_at=now(),next_attempt=now(),
        attempts=0,lease=null,model=null,embedding=null;
"""


def upgrade() -> None:
    """Install independent invalidation before allowing new source transactions."""
    op.execute(
        "lock table huron.assets,huron.collections,huron.backend_bindings in share row exclusive mode"
    )
    for table in ("assets", "provision_requests"):
        op.execute(f"create index ix_{table}_namespace_id_id on huron.{table}(namespace_id,id)")
    for endpoint in ("source_id", "target_id"):
        op.execute(
            f"create index ix_relationships_{endpoint}_id on huron.relationships({endpoint},id)"
        )
        op.execute(f"drop index huron.ix_relationships_{endpoint}")
    op.execute("alter table huron.search_documents add column source_revision bigint")
    op.execute("""create table huron.search_pending (
        kind text not null,id uuid not null,constraint pk_search_pending primary key(kind,id)
    )""")
    op.execute("delete from huron.search_documents where kind='collection'")
    for kind, source in _SOURCES.items():
        op.execute(_PROJECT.format(kind=kind, source=source))
        current = _CURRENT.format(kind=kind)
        if kind == "asset":
            current = _ASSETS.format(current=current)
        op.execute(f"create view huron.{kind}_search as {current}")
        op.execute(f"insert into huron.search_documents select * from huron.{kind}_projection")
        _materialize(kind)
    for event, tables in _EVENTS.items():
        _invalidate(event, tables)
    op.execute("analyze huron.search_documents")
    op.execute("analyze huron.search_pending")


def downgrade() -> None:
    """Restore the 0006 projection triggers and keep every authoritative record."""
    for event, tables in _EVENTS.items():
        for table in ("collections", "assets", "search_documents", "backend_bindings"):
            op.execute(f"drop trigger invalidate_{event} on huron.{table}")
        op.execute(f"drop function huron.invalidate_{event}()")
        for table in ("collections", "assets"):
            op.execute(f"drop trigger search_{event} on huron.{table}")
        op.execute(f"""create trigger search_{event} after {event} on huron.collections
            referencing {tables} for each statement execute function huron.search_collection()""")
    # A pre-upgrade reader has no dirty set and therefore needs complete lexical rows.
    op.execute("delete from huron.search_documents where kind in ('asset','collection')")
    op.execute("insert into huron.search_documents select * from huron.collection_projection")
    op.execute("delete from huron.search_revisions where kind='asset'")
    for kind in _SOURCES:
        op.execute(f"drop function huron.project_{kind}()")
        op.execute(f"drop view huron.{kind}_search")
        op.execute(f"drop view huron.{kind}_projection")
    op.execute("drop table huron.search_pending")
    op.execute("alter table huron.search_documents drop column source_revision")
    for endpoint in ("source_id", "target_id"):
        op.execute(f"create index ix_relationships_{endpoint} on huron.relationships({endpoint})")
        op.execute(f"drop index huron.ix_relationships_{endpoint}_id")
    for table in ("assets", "provision_requests"):
        op.execute(f"drop index huron.ix_{table}_namespace_id_id")


def _materialize(kind: str) -> None:
    op.execute(f"""create function huron.project_{kind}() returns trigger language plpgsql as $$
        begin
          if tg_op <> 'INSERT' then
            delete from huron.search_documents d using outgoing a
              where d.kind='{kind}' and d.id=a.id;
            delete from huron.search_pending p using outgoing a
              where p.kind='{kind}' and p.id=a.id;
          end if;
          if tg_op <> 'DELETE' then
            insert into huron.search_documents
              select d.* from huron.{kind}_projection d join incoming a on a.id=d.id;
            delete from huron.search_pending p using incoming a
              where p.kind='{kind}' and p.id=a.id;
          end if;
          return null;
        end $$""")
    for event, tables in _EVENTS.items():
        if kind == "collection":
            op.execute(f"drop trigger search_{event} on huron.collections")
        op.execute(f"""create trigger search_{event} after {event} on huron.{kind}s
            referencing {tables} for each statement execute function huron.project_{kind}()""")


def _invalidate(event: str, tables: str) -> None:
    # The invalidator runs before search_* in trigger name order. Only a successful
    # source projection or explicit repair clears a pending ID. Direct document
    # changes are untrusted even if the caller copied the correct revision.
    rows = {
        "insert": "select * from incoming",
        "delete": "select * from outgoing",
        "update": "select * from incoming union all select * from outgoing",
    }[event]
    op.execute(f"""create function huron.invalidate_{event}() returns trigger language plpgsql as $$
        begin
          if tg_table_name='search_documents' then
            insert into huron.search_pending(kind,id)
            select distinct kind,id from ({rows}) changes where kind in ('asset','collection')
            order by kind,id on conflict do nothing;
            return null;
          end if;
          if tg_table_name<>'backend_bindings' then
            insert into huron.search_pending(kind,id)
            select distinct tg_argv[0],id from ({rows}) changes order by id
            on conflict (kind,id) do update set id=excluded.id;
          end if;
          if tg_table_name='collections' then
            if tg_op<>'DELETE' then
              {_QUEUE}
            end if;
            insert into huron.search_revisions(kind,owner,draft,revision)
            select 'collection',catalog_id,draft,gen_random_uuid() from (
              select distinct catalog_id,state='draft' as draft from ({rows}) changes
            ) scopes order by catalog_id,draft
            on conflict (kind,owner,draft) do update set revision=excluded.revision;
          else
            insert into huron.search_revisions(kind,owner,draft,revision)
            select 'asset',catalog_id,false,gen_random_uuid() from (
              select distinct catalog_id from ({rows}) changes
            ) scopes order by catalog_id
            on conflict (kind,owner,draft) do update set revision=excluded.revision;
          end if;
          return null;
        end $$""")
    for table, kind in (
        ("assets", "asset"),
        ("collections", "collection"),
        ("backend_bindings", "asset"),
        ("search_documents", ""),
    ):
        direct = "when (pg_trigger_depth()=0)" if table == "search_documents" else ""
        op.execute(f"""create trigger invalidate_{event} after {event} on huron.{table}
            referencing {tables} for each statement {direct}
            execute function huron.invalidate_{event}('{kind}')""")
