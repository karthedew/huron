"""Visible search projections for the in-memory and PostgreSQL catalogs."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from huron.core.lake.collections.models import State
from huron.core.lake.discovery import Candidate

if TYPE_CHECKING:
    import uuid
    from collections.abc import AsyncIterator, Iterator

    from huron.core.lake.catalogs.models import Catalog
    from huron.core.lake.discovery import Query, SearchScope
    from huron.core.metastore.memory import MemoryState
    from huron.core.metastore.rows import Db

__all__ = ["MemoryDiscovery", "PostgresDiscovery"]


class MemoryDiscovery:
    """Project only authorized objects from the current transaction."""

    def __init__(self, state: MemoryState) -> None:
        self._state = state

    async def candidates(self, scope: SearchScope, query: Query) -> AsyncIterator[Candidate]:
        """Return visible projections ordered by ID, matching the SQL stream."""
        catalogs = {
            c.id: c
            for c in self._state.catalogs.values()
            if c.organization_id == scope.organization_id
            and (scope.catalogs is None or c.id in scope.catalogs)
        }
        rows = list(self._collections(scope, query, catalogs))
        if not query.labels:
            rows.extend(self._objects(scope, catalogs, query.schema_id))
        for item in sorted(rows, key=lambda row: (row.id, row.kind)):
            yield item

    def _objects(
        self, scope: SearchScope, catalogs: dict[uuid.UUID, Catalog], schema_id: uuid.UUID | None
    ) -> Iterator[Candidate]:
        for cat in catalogs.values():
            if schema_id and cat.schema_id != schema_id:
                continue
            yield Candidate(
                cat.id,
                cat.version,
                "catalog",
                cat.name,
                cat.name,
                cat.display_name,
                cat.description,
            )
        if schema_id:
            return
        for ns in self._state.namespaces.values():
            if ns.catalog_id in catalogs:
                catalog = catalogs[ns.catalog_id].name
                yield Candidate(
                    ns.id, ns.version, "namespace", catalog, catalog + "." + ns.path, ns.name
                )
        if scope.include_schemas:
            yield from self._schemas(scope)

    def _schemas(self, scope: SearchScope) -> Iterator[Candidate]:
        for schema in self._state.schemas.values():
            if schema.organization_id in {None, scope.organization_id}:
                name = schema.name + " v" + str(schema.version)
                prefix = "platform" if schema.organization_id is None else "organization"
                yield Candidate(
                    schema.id,
                    schema.version,
                    "schema",
                    "",
                    prefix + "." + schema.name + ".v" + str(schema.version),
                    name,
                    _text(schema.document.get("description")),
                )

    def _collections(
        self, scope: SearchScope, query: Query, catalogs: dict[uuid.UUID, Catalog]
    ) -> Iterator[Candidate]:
        for c in self._state.collections.values():
            if c.catalog_id not in catalogs or (query.schema_id and c.schema_id != query.schema_id):
                continue
            if c.state == State.DRAFT and not _include_draft(scope, query, c.catalog_id):
                continue
            labels = c.metadata.get("labels", {})
            if query.labels and not _matches(labels, query):
                continue
            yield Candidate(
                c.id,
                c.version,
                "collection",
                catalogs[c.catalog_id].name,
                c.identifier,
                _text(c.metadata.get("title")) or c.name,
                _text(c.metadata.get("description")),
                str(c.state),
                _keywords(c.metadata.get("keywords")),
            )


class PostgresDiscovery:
    """One permission-filtered query, streaming projected fields in stable order."""

    def __init__(self, db: Db) -> None:
        self._db = db

    async def candidates(self, scope: SearchScope, query: Query) -> AsyncIterator[Candidate]:
        """Exclude unreadable catalogs and drafts before returning any candidate."""
        async for r in self._db.cursor(
            _SQL,
            scope.organization_id,
            scope.catalogs,
            scope.drafts if query.drafts else (),
            dict(query.labels),
            scope.include_schemas,
            query.schema_id,
            prefetch=32,
        ):
            yield Candidate(
                r["id"],
                r["version"],
                r["kind"],
                r["catalog"],
                r["path"],
                _text(r["title"]) or r["name"],
                _text(r["description"]),
                r["state"],
                _keywords(r["keywords"]),
            )


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _keywords(value: Any) -> str:
    return " ".join(_text(t) for t in value) if isinstance(value, list) else ""


def _matches(labels: Any, query: Query) -> bool:
    return isinstance(labels, dict) and all(labels.get(k) == v for k, v in query.labels)


def _include_draft(scope: SearchScope, query: Query, catalog_id: uuid.UUID) -> bool:
    return query.drafts and (scope.drafts is None or catalog_id in scope.drafts)


_SQL = """
with visible as (
 select * from huron.catalogs where organization_id=$1 and ($2::uuid[] is null or id=any($2))
)
select id,version,'catalog' as kind,name as catalog,name as path,name,
 to_jsonb(display_name) as title,to_jsonb(description) as description,'' as state,
 null::jsonb as keywords
from visible where $4::jsonb='{}'::jsonb and ($6::uuid is null or schema_id=$6)
union all
select n.id,n.version,'namespace',c.name,c.name||'.'||n.path,n.name,
 to_jsonb(n.name),null,'',null
from huron.namespaces n join visible c on c.id=n.catalog_id
where $6::uuid is null and $4::jsonb='{}'::jsonb
union all
select a.id,a.version,'collection',c.name,a.identifier,a.name,a.metadata->'title',
 a.metadata->'description',a.state::text,a.metadata->'keywords'
from huron.collections a join visible c on c.id=a.catalog_id
where (a.state<>'draft' or $3::uuid[] is null or c.id=any($3))
and ($6::uuid is null or a.schema_id=$6)
and ($4::jsonb='{}'::jsonb or a.metadata->'labels' @> $4::jsonb)
union all
select s.id,s.version,'schema','',
 (case when s.organization_id is null then 'platform.' else 'organization.' end)
 ||s.name||'.v'||s.version,
 s.name,to_jsonb(s.name||' v'||s.version),s.document->'description','',null
from huron.schemas s
where $5 and $6::uuid is null and (s.organization_id is null or s.organization_id=$1)
order by id,kind
"""
