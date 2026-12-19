"""Bounded discovery over the transactionally maintained PostgreSQL index."""

from __future__ import annotations

from dataclasses import replace
from difflib import get_close_matches
from typing import TYPE_CHECKING, Any

from huron.core.lake.discovery import Hit, Results
from huron.core.lake.discovery.ranking import normalized, words_of
from huron.pkg.paging import encode_cursor

if TYPE_CHECKING:
    import uuid

    import asyncpg

    from huron.core.lake.discovery import Query, SearchPage, SearchScope
    from huron.core.metastore.rows import Db


class PostgresDiscovery:
    """Search one snapshot of grants and documents. Return at most one lookahead row."""

    def __init__(self, db: Db) -> None:
        self._db = db

    async def organization_id(self, name: str) -> uuid.UUID | None:
        """Find the organization and set search options for this transaction only."""
        # The best indexes depend on the prefix and visibility scope. Set both options
        # in the lookup so that even a spelling correction needs no setup round trip.
        organization_id: uuid.UUID | None = await self._db.fetchval(
            """select id,
                      set_config('plan_cache_mode', 'force_custom_plan', true),
                      set_config('pg_trgm.word_similarity_threshold', '0.4', true)
               from huron.organizations where name = $1""",
            name,
        )
        return organization_id

    async def search(self, scope: SearchScope, query: Query, page: SearchPage) -> Results:
        """Apply visibility and structured filters inside every candidate query."""
        params = _filters(scope, query)
        if page.suggestions:
            hits = await self._lexical(params, query, page)
            page.observe(len(hits), "suggestions")
            return Results(tuple(map(_hit, hits)), None, None, scope.drafts != ())
        version = await self._db.fetchrow(_REVISION, *params[:4], page.vector is not None)
        assert version is not None
        hybrid = bool(page.vector and version["vector"])
        stamp = page.fingerprint(str((version["stamp"], hybrid)))
        if hybrid:
            hits = await self._hybrid(params, query, page)
        else:
            hits = await self._lexical(params, query, page)
        page.observe(len(hits), "hybrid" if hybrid else "lexical")
        suggestion = None
        if not hits and page.after is None and page.options.fuzzy:
            suggestion = await self._suggestion(params, query.text, page)
        result = _page(hits, page.limit, stamp, suggestion, scope.drafts != ())
        if query.facets:
            facets = await self._facets(params, query, page, hybrid)
            return replace(result, facets=facets)
        return result

    async def _facets(
        self, params: tuple[Any, ...], query: Query, page: SearchPage, hybrid: bool
    ) -> tuple[tuple[str, int], ...]:
        """Count each visible match once before the cursor and page limit."""
        text = normalized(query.text.strip())
        if hybrid:
            rows = await self._hybrid(params, query, page, counts=True)
        elif text:
            words = words_of(text)
            rows = await self._db.fetch(
                _LEXICAL_COUNTS, *params, text, _prefix(text), _tsquery(words), _patterns(words)
            )
        else:
            rows = await self._db.fetch(_BROWSE_COUNTS, *params)
        return tuple((row["kind"], row["total"]) for row in rows)

    async def _lexical(
        self, params: tuple[Any, ...], query: Query, page: SearchPage
    ) -> list[asyncpg.Record]:
        limit = page.limit if page.suggestions else page.limit + 1
        key = page.after or (-1, "", "", "")
        if not query.text.strip():
            return await self._db.fetch(_BROWSE, *params, *key, limit)
        q = normalized(query.text.strip())
        args = (*params, *key, limit, q, _prefix(q))
        rows = await self._db.fetch(_QUICK_PREFIX if page.suggestions else _PREFIX, *args)
        words = words_of(q)
        if len(rows) < limit and words:
            rest = (
                *params,
                *key,
                limit - len(rows),
                q,
                _prefix(q),
                _tsquery(words),
                _patterns(words),
            )
            rows.extend(await self._words(page, rest))
        return rows

    async def _words(self, page: SearchPage, args: tuple[Any, ...]) -> list[asyncpg.Record]:
        if page.suggestions:
            return await self._db.fetch(_NAMES, *args)
        if args[2] == ():
            return await self._db.fetch(_PUBLISHED_WORDS, *args)
        if page.after is None or page.after[0] <= 2:
            # A common word inside a heading can fill the entire next page before
            # description matches are relevant. A partial probe proves no such thing.
            leading = await self._db.fetch(_LEADING, *args)
            if leading:
                return leading
        return await self._db.fetch(_WORDS, *args)

    async def _suggestion(self, params: tuple[Any, ...], text: str, page: SearchPage) -> str | None:
        terms = words_of(text)
        if len(terms) != 1 or not 3 <= len(terms[0]) <= 48:
            return None
        # A trigram shortlist keeps the edit comparison independent of catalog size.
        rows = await self._db.fetch(
            _SPELL if params[2] != () else _PUBLISHED_SPELL, *params, terms[0]
        )
        page.observe(len(rows), "spelling")
        vocabulary = {
            word for row in rows for word in words_of(row["spelling"]) if 3 <= len(word) <= 48
        }
        return next(iter(get_close_matches(terms[0], vocabulary, n=1, cutoff=0.77)), None)

    async def _hybrid(
        self, params: tuple[Any, ...], query: Query, page: SearchPage, *, counts: bool = False
    ) -> list[asyncpg.Record]:
        provider = page.options.embeddings
        assert provider and page.vector
        q = normalized(query.text.strip())
        words = words_of(q)
        start = page.after or (-(2**63), "", "", "")
        bounds = () if counts else (*start, page.limit + 1)
        return await self._db.fetch(
            _HYBRID_COUNTS if counts else _HYBRID,
            *params,
            *bounds,
            q,
            _prefix(q),
            _tsquery(words),
            _patterns(words),
            provider.model,
            list(page.vector),
            page.options.min_similarity,
            page.options.rrf_k,
        )


def _filters(scope: SearchScope, query: Query) -> tuple[Any, ...]:
    return (
        scope.organization_id,
        scope.catalogs,
        scope.drafts if query.drafts else (),
        scope.include_schemas and not query.schema_id,
        query.kind,
        query.schema_id,
        dict(query.labels) if query.labels else None,
    )


def _unpaged(statement: str) -> str:
    """Omit the five cursor and limit arguments when counting all matches."""
    for index in range(13, 21):
        statement = statement.replace(f"${index}", f"${index - 5}")
    return statement


def _prefix(value: str) -> str:
    return value.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"


def _patterns(words: list[str]) -> list[str]:
    # Only alphanumeric terms enter LIKE. Preserve the first word boundary in long fields.
    return [f"% {word}%" for word in words]


def _tsquery(words: list[str]) -> str:
    # words_of permits only alphanumeric characters. No input can append operators.
    return " & ".join(f"'{word}':*" for word in words)


def _page(
    rows: list[asyncpg.Record], limit: int, stamp: str, suggestion: str | None, drafts: bool
) -> Results:
    cursor = None
    if len(rows) > limit:
        last = rows[limit - 1]
        cursor = encode_cursor([stamp, last["rank"], last["path"], last["kind"], str(last["id"])])
    return Results(tuple(map(_hit, rows[:limit])), cursor, suggestion, drafts)


def _hit(row: asyncpg.Record) -> Hit:
    return Hit(
        row["id"],
        row["kind"],
        row["catalog"],
        row["path"],
        row["title"],
        row["excerpt"],
        row["state"],
        row["reason"],
        row["asset_kind"],
        row["level"],
    )


# Only catalog and schema revision rows contribute, never individual documents.
_REVISION = """
    select string_agg(r.revision::text||
             (case when $5::boolean then coalesce(r.semantic::text,'') else '' end),
             ',' order by r.kind,r.owner,r.draft) as stamp,
           case when $5 then to_regtype('vector') is not null else false end as vector
    from huron.search_revisions r
    where (r.kind not in ('schema','platform') and r.owner in (
        select id from huron.catalogs where organization_id=$1
          and ($2::uuid[] is null or id=any($2)))
        and (not r.draft or $3::uuid[] is null or r.owner=any($3)))
      or ($4 and (r.kind='platform' or (r.kind='schema' and r.owner=$1)))
"""

_VISIBLE = """
    with documents as not materialized (
      select d.*,null::text as asset_kind,null::text as level from huron.search_documents d
      where kind in ('catalog','namespace','schema')
      union all
      select c.*,null::text,null::text from huron.collection_search c
      union all
      select * from huron.asset_search
    ), visible as not materialized (
      select * from documents
      where ((organization_id=$1 and catalog_id is not null
              and ($2::uuid[] is null or catalog_id=any($2)))
          or ($4 and kind='schema' and (organization_id=$1 or organization_id is null)))
        and (state<>'draft' or $3::uuid[] is null or (cardinality($3)>0 and catalog_id=any($3)))
        and ($5::text is null or kind=$5)
        and ($6::uuid is null or schema_id=$6)
        and ($7::jsonb is null or labels @> $7)
    )
"""

# PostgreSQL and Python compare ASCII identifiers in the same order (C collation).
_FIELDS = "id,kind,catalog,path,title,excerpt,state,asset_kind,level"
_AFTER = """
    where (rank,path,kind,id::text) > ($8::bigint,$9::text,$10::text,$11::text)
    order by rank,path,kind,id
    limit $12
"""
_BROWSE = (
    _VISIBLE
    + f"""
    select * from (select {_FIELDS},4::bigint as rank,'Browse' as reason from visible) hits
"""
    + _AFTER
)
_STARTS = "(title_key like $14 escape '!' or name_key like $14 escape '!')"
_QUICK_STARTS = f"(path like $14 escape '!' or {_STARTS})"


def _prefix_statement(fields: str, starts: str) -> str:
    # Common terms can fill a page from the path index before word ranking.
    return (
        _VISIBLE
        + f"""
    select * from (
       (select {fields},0::bigint as rank,'Exact path' as reason from visible where path=$13)
       union all
       (select {fields},1::bigint as rank,'Name' as reason from visible
        where path<>$13 and {starts}
          and (1::bigint,path,kind,id::text) > ($8::bigint,$9::text,$10::text,$11::text)
        order by path,kind,id limit $12)
    ) hits
    {_AFTER}
"""
    )


def _contains(column: str) -> str:
    return f"""({column} @@ $15::text::tsquery or
        (extra_{column} is not null and extra_{column} like all($16::text[])))"""


_PREFIX = _prefix_statement(_FIELDS, _STARTS)
_QUICK_FIELDS = "id,kind,catalog,path,title,'' as excerpt,state,asset_kind,level"
_QUICK_PREFIX = _prefix_statement(_QUICK_FIELDS, _QUICK_STARTS)
_NAMES = (
    _VISIBLE
    + f"""
    , matches as materialized (
      select {_QUICK_FIELDS},
        2::bigint as rank,'Path or title' as reason from visible
      where path<>$13 and not {_QUICK_STARTS} and {_contains("names")}
    ) select * from matches
"""
    + _AFTER
)
_LEADING = (
    _VISIBLE
    + f"""
    , sample as materialized (
      select * from visible
      where (2::bigint,path,kind,id::text) > ($8::bigint,$9::text,$10::text,$11::text)
      order by path,kind,id limit 512
    ), leaders as materialized (
      select {_FIELDS},2::bigint as rank,'Path, title or keywords' as reason
      from sample where path<>$13 and not {_STARTS} and {_contains("terms")}
      order by path,kind,id limit $12
    )
    select * from leaders where (select count(*) from leaders)=$12 order by path,kind,id
"""
)


def _matching(condition: str, drafts: bool = True) -> str:
    # Each state branch can use its own partial GIN index.
    published = f"select * from visible where state<>'draft' and ({condition})"
    if not drafts:
        return published
    return published + f" union all select * from visible where state='draft' and ({condition})"


def _word_statement(drafts: bool) -> str:
    return (
        _VISIBLE
        + f"""
    select *,case when rank=2 then 'Path, title or keywords' else 'Description' end as reason
    from (
      select {_FIELDS},case when {_contains("terms")} then 2 else 3 end::bigint as rank
      from ({_matching(_contains("body"), drafts)}) matching
      where path<>$13 and not {_STARTS}
    ) hits
"""
        + _AFTER
    )


_WORDS = _word_statement(True)
_PUBLISHED_WORDS = _word_statement(False)
# A term common only in drafts can make the planner predict many visible hits
# and walk the entire path index. Keep published and draft trigrams separate.
_PUBLISHED = """
    select spelling from visible where state<>'draft' and spelling %> $8::text
    order by catalog_id,path limit 64
"""
_PUBLISHED_SPELL = _VISIBLE + _PUBLISHED
_SPELL = (
    _VISIBLE
    + f"""
    ({_PUBLISHED}) union all
    (select draft_spelling as spelling from visible
     where state='draft' and draft_spelling %> $8::text
     order by catalog_id,path limit 64)
"""
)


# Exact vector comparison after permission and model filtering. A global approximate
# shortlist could let inaccessible neighbors displace authorized matches.
# Materialize only the distance and tie breakers. This avoids storing a copy of
# every embedding and lets the sort keep just 100 rows before numbering them.
_HYBRID_MATCHES = _matching(
    f"path=$13 or {_STARTS} or (cardinality($16::text[])>0 and {_contains('body')})"
)
_FUSION = (
    _VISIBLE
    + f""",
    lexical as (
      select id,kind,path,
        case when path=$13 then 0 when {_STARTS} then 1
             when {_contains("terms")} then 2 else 3 end as tier
      from ({_HYBRID_MATCHES}) matching
    ), positions as (
      select id,kind,tier,row_number() over (order by tier,path,kind,id) as position from lexical
    ), distances as materialized (
      select v.id,v.path,j.embedding::vector <=> ($18::real[])::vector as distance
      from visible v join huron.search_jobs j on v.id=j.id
      join huron.collections c on c.id=j.id and c.version=j.version and c.state<>'draft'
      where v.kind='collection' and j.version=v.source_revision and j.model=$17
        and j.embedding is not null
        and cardinality(j.embedding)=cardinality($18::real[])
    ), shortlist as (
      select id,path,distance from distances where distance<=1.0-$19::double precision
      order by distance,path,id limit 100
    ), nearest as (
      select id,'collection' as kind,row_number() over(order by distance,path,id) as position
      from shortlist
    ), fused as (
      select id,kind,tier,
        case when tier=0 then -3000000000000::bigint else
          round(-1000000000000*(coalesce(1.0/($20::int+l.position),0)
                                +coalesce(1.0/($20::int+n.position),0)))::bigint end as rank
      from positions l full join nearest n using (id,kind)
    )
"""
)

_HYBRID = (
    _FUSION
    + f"""
    select {_FIELDS},rank,
      case tier when 0 then 'Exact path' when 1 then 'Name'
        when 2 then 'Path, title or keywords' when 3 then 'Description'
        else 'Semantic' end as reason
    from fused join visible using (id,kind)
"""
    + _AFTER
)


_GROUP = " group by kind order by kind"
_BROWSE_COUNTS = _VISIBLE + " select kind,count(*) as total from visible" + _GROUP
_LEXICAL_COUNTS = _unpaged(
    _VISIBLE + f" select kind,count(*) as total from ({_HYBRID_MATCHES}) hits" + _GROUP
)
_HYBRID_COUNTS = _unpaged(_FUSION + " select kind,count(*) as total from fused" + _GROUP)
