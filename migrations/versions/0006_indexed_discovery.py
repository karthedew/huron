"""Transactionally project searchable fields and queue embedding work."""

from alembic import op

revision = "0006_indexed_discovery"
down_revision = "0005_raw_directories"
branch_labels = None
depends_on = None

# Each projection has the same fields. The source table remains authoritative.
_SOURCES = {
    "catalog": """
        select id,organization_id,id as catalog_id,name as catalog,name as path,
          coalesce(nullif(display_name,''),name) as title,description,
          '' as keywords,'' as state,schema_id,null::jsonb as labels from {rows}
    """,
    "namespace": """
        select n.id,c.organization_id,n.catalog_id,c.name as catalog,c.name||'.'||n.path as path,
          n.name as title,'' as description,'' as keywords,'' as state,
          null::uuid as schema_id,null::jsonb as labels
        from {rows} n join huron.catalogs c on c.id=n.catalog_id
    """,
    "schema": """
        select id,organization_id,null::uuid as catalog_id,'' as catalog,
          (case when organization_id is null then 'platform.' else 'organization.' end)
          ||name||'.v'||version as path,name||' v'||version as title,
          huron.search_text(document->'description') as description,'' as keywords,'' as state,
          null::uuid as schema_id,null::jsonb as labels from {rows}
    """,
    "collection": """
        select a.id,c.organization_id,a.catalog_id,c.name as catalog,a.identifier as path,
          coalesce(nullif(huron.search_text(a.metadata->'title'),''),a.name) as title,
          huron.search_text(a.metadata->'description') as description,
          coalesce((select string_agg(huron.search_text(item),' ')
            from jsonb_array_elements(case when jsonb_typeof(a.metadata->'keywords')='array'
              then a.metadata->'keywords' else '[]'::jsonb end) as t(item)),'') as keywords,
          a.state,a.schema_id,
          case when jsonb_typeof(a.metadata->'labels')='object' then a.metadata->'labels' end as labels
        from {rows} a join huron.catalogs c on c.id=a.catalog_id
    """,
}

# Avoid tsvector's size limit on an unusually long description or keyword array.
# Keep the normalized words of such fields for the exact fallback condition.
_PROJECT = """
    insert into huron.search_documents
    with source as ({source}),
    inputs as materialized (
      select *,huron.search_fold(title) as folded,
        huron.search_words(path||' '||title) as heading,
        huron.search_words(keywords) as tags,
        huron.search_words(description) as body from source
    ), words as materialized (
      select *,huron.search_vector(heading) as h,huron.search_vector(tags) as t,
        huron.search_vector(body) as b from inputs
    )
    select '{kind}',id,organization_id,catalog_id,catalog,path,
        left(title,200),left(description,300),state,schema_id,labels,
        left(folded,200),split_part(path,'.',-1),
        case when state<>'draft' then path||' '||left(folded,200) end,
        case when state='draft' then path||' '||left(folded,200) end,
        h,h||t,h||t||b,
        case when length(heading)>65536 then heading end,
        case when length(heading)>65536 or length(tags)>65536 then heading||tags end,
        case when greatest(length(heading),length(tags),length(body))>65536 then heading||tags||body end
    from words
"""

_QUEUE = """
    insert into huron.search_jobs (id,version,queued_at,next_attempt)
    select id,version,now(),now() from {rows} where state<>'draft'
    on conflict (id) do update set version=excluded.version,queued_at=now(),next_attempt=now(),
        attempts=0,lease=null,model=null,embedding=null
"""


def upgrade() -> None:
    """Backfill without updating any authoritative record or waiting for an embedding."""
    op.execute("create extension if not exists pg_trgm")
    op.execute("""create table huron.search_documents (
        kind text not null,id uuid not null,organization_id uuid,catalog_id uuid,
        catalog text not null,path text collate "C" not null,title text not null,
        excerpt text not null,state text not null,schema_id uuid,labels jsonb,
        title_key text collate "C" not null,name_key text collate "C" not null,
        spelling text,draft_spelling text,names tsvector not null,terms tsvector not null,
        body tsvector not null,extra_names text,extra_terms text,extra_body text,
        constraint pk_search_documents primary key(kind,id)
    )""")
    op.execute("""create table huron.search_revisions (
        kind text not null,owner uuid not null,draft boolean not null,
        revision uuid not null,semantic uuid,
        constraint pk_search_revisions primary key(kind,owner,draft)
    )""")
    op.execute("""create table huron.search_jobs (
        id uuid constraint pk_search_jobs primary key
            constraint fk_search_jobs_id references huron.collections(id) on delete cascade,
        version integer not null,queued_at timestamptz not null,next_attempt timestamptz,
        attempts integer not null default 0,lease uuid,model text,embedding real[]
    )""")
    _functions()
    # Install triggers before copying. PostgreSQL holds the source locks until commit.
    for kind in _SOURCES:
        _triggers(kind)
    for kind, source in _SOURCES.items():
        rows = f"huron.{kind}s"
        op.execute(_PROJECT.format(kind=kind, source=source.format(rows=rows)))
    op.execute(_QUEUE.format(rows="huron.collections"))
    _indexes()
    op.execute("analyze huron.search_documents")
    op.execute("analyze huron.search_jobs")


def downgrade() -> None:
    """Discard only projections. Leave the database-wide extension to its owner."""
    for kind in _SOURCES:
        for verb in ("insert", "update", "delete"):
            op.execute(f"drop trigger search_{verb} on huron.{kind}s")
        op.execute(f"drop function huron.search_{kind}()")
    for table in ("jobs", "revisions", "documents"):
        op.execute(f"drop table huron.search_{table}")
    for fn in (
        "revise_search()",
        "search_vector(text)",
        "search_words(text)",
        "search_fold(text)",
        "search_text(jsonb)",
    ):
        op.execute(f"drop function huron.{fn}")


def _functions() -> None:
    op.execute("""create function huron.search_text(value jsonb) returns text
        language sql immutable parallel safe as $$
        select case when jsonb_typeof(value)='string' then value#>>'{}' else '' end
        $$""")
    op.execute("""create function huron.search_fold(value text) returns text
        language sql immutable parallel safe as $$
        select replace(replace(lower(normalize(value,NFKC)),'ß','ss'),'ς','σ')
        $$""")
    op.execute("""create function huron.search_words(value text) returns text
        language sql immutable parallel safe as $$
        select ' '||regexp_replace(huron.search_fold(value),'[^[:alnum:]]+',' ','g')||' '
        $$""")
    op.execute("""create function huron.search_vector(value text) returns tsvector
        language sql immutable parallel safe as $$
        select case when length(value)>65536 then ''::tsvector else
            array_to_tsvector(array(select left(word,256) from unnest(string_to_array(value,' ')) word
                                     where word<>'')) end
        $$""")
    op.execute("""create function huron.revise_search() returns trigger language plpgsql as $$
        begin
          insert into huron.search_revisions(kind,owner,draft,revision)
          select kind,owner,draft,gen_random_uuid() from (
            select distinct case when organization_id is null then 'platform' else kind end as kind,
              coalesce(catalog_id,organization_id,'00000000-0000-0000-0000-000000000000') as owner,
              state='draft' as draft from changed
          ) scopes order by kind,owner,draft
          on conflict (kind,owner,draft) do update set revision=excluded.revision;
          return null;
        end $$""")
    for verb, which in (("insert", "new"), ("delete", "old")):
        op.execute(f"""create trigger revise_{verb} after {verb} on huron.search_documents
            referencing {which} table as changed for each statement
            execute function huron.revise_search()""")


def _triggers(kind: str) -> None:
    project = _PROJECT.format(kind=kind, source=_SOURCES[kind].format(rows="incoming"))
    queue = ""
    if kind == "collection":
        queue = (
            """
            if TG_OP = 'UPDATE' then
                delete from huron.search_jobs j using incoming a where a.id=j.id and a.state='draft';
            end if;
        """
            + _QUEUE.format(rows="incoming")
            + ";"
        )
    op.execute(f"""create function huron.search_{kind}() returns trigger language plpgsql as $$
        begin
          if TG_OP <> 'INSERT' then
            delete from huron.search_documents d using outgoing a
              where d.kind='{kind}' and d.id=a.id;
          end if;
          if TG_OP <> 'DELETE' then
            {project};
            {queue}
          end if;
          return null;
        end $$""")
    for verb, tables in (
        ("insert", "new table as incoming"),
        ("delete", "old table as outgoing"),
        ("update", "old table as outgoing new table as incoming"),
    ):
        op.execute(f"""create trigger search_{verb} after {verb} on huron.{kind}s
            referencing {tables} for each statement execute function huron.search_{kind}()""")


def _indexes() -> None:
    for key in ("path,kind,id", "catalog_id,path", "schema_id", "name_key", "title_key"):
        op.execute(
            f"create index ix_search_documents_{key.replace(',', '_')} on huron.search_documents({key})"
        )
    for key in ("names", "labels jsonb_path_ops"):
        op.execute(
            f"create index ix_search_documents_{key.split()[0]} on huron.search_documents using gin({key})"
        )
    for key, column, condition in (
        ("published", "spelling", "state<>'draft'"),
        ("drafts", "draft_spelling", "state='draft'"),
    ):
        op.execute(
            f"create index ix_search_documents_body_{key} on huron.search_documents using gin(body) where {condition}"
        )
        op.execute(
            f"create index ix_search_documents_{key} on huron.search_documents using gin({column} gin_trgm_ops) where {condition}"
        )
    for key in ("extra_names", "extra_body"):
        op.execute(
            f"create index ix_search_documents_{key} on huron.search_documents(id) where {key} is not null"
        )
    op.execute(
        "create index ix_search_jobs_next_attempt_id on huron.search_jobs(next_attempt,id) where next_attempt is not null"
    )
