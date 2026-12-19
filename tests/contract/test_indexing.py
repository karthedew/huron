"""Search index durability and optional pgvector ranking against real PostgreSQL."""

from __future__ import annotations

from dataclasses import replace
from uuid import UUID

import asyncpg
import pytest

from huron.applications.indexer import Indexer
from huron.core.lake.bootstrap import bootstrap, build_lake
from huron.core.lake.collections.models import State, Update
from huron.core.lake.discovery import Discovery, Query, SearchOptions
from huron.core.metastore.postgres import PostgresStore
from huron.core.metastore.search.jobs import IndexQueue
from huron.core.metastore.search.postgres import PostgresDiscovery
from huron.core.security.rbac import Actor, Role, Scope
from huron.pkg.errors import NotFound
from huron.pkg.metrics import Metrics
from huron.pkg.paging import InvalidCursor
from tests.support.catalog import catalog, collection, namespace, tree
from tests.support.clock import frozen
from tests.support.discovery import GROUP, survey, withdraw
from tests.support.lake import PLATFORM_ADMIN, SETTINGS
from tests.support.queries import RecordedStore

pytestmark = pytest.mark.contract


async def test_suggestions_and_pages_bound_transferred_rows_and_queries(uow: PostgresStore) -> None:
    org, cat, ns = await tree(uow)
    reader = Actor("reader", "Reader", frozenset({"team"}))
    async with uow.transaction() as tx:
        await tx.grants.replace(Scope.catalog(cat.id), Role.READER, ["team"], "admin")
        for i in range(60):
            await tx.collections.insert(
                collection(cat, ns, f"run{i}", metadata={"title": f"Plasma field {i}"})
            )
    # Warm the driver's array type codecs before counting application statements.
    await Discovery(uow).suggest(reader, org.name, "field")
    metrics = Metrics()
    store = RecordedStore(uow)
    discovery = Discovery(store, SearchOptions(metrics=metrics))
    suggestions = await discovery.suggest(reader, org.name, "field")
    assert len(suggestions.items) == 5 and suggestions.next_cursor is None
    assert 0 < len(store.statements) <= 4
    store.statements.clear()
    page = await discovery.search(reader, Query(org.name, "plasma"), limit=25)
    assert len(page.items) == 25 and page.next_cursor
    assert 0 < len(store.statements) <= 4
    store.statements.clear()
    correction = await discovery.search(reader, Query(org.name, "plasmaa"))
    assert not correction.items and correction.suggestion == "plasma"
    assert 0 < len(store.statements) <= 6
    totals = metrics.render()
    assert b'huron_search_candidates_total{operation="suggestions"} 5.0' in totals
    assert b'huron_search_candidates_total{operation="lexical"} 26.0' in totals
    for literal in ("%", "_", "!"):
        assert not (await discovery.suggest(reader, org.name, literal)).items


async def test_discovery_settings_expire_at_commit(uow: PostgresStore, database_url: str) -> None:
    org, _, _ = await tree(uow)
    # Use one session without a pool reset so it cannot hide settings that leak past commit.
    db = await asyncpg.connect(database_url)
    try:
        await db.execute(
            "set plan_cache_mode = force_generic_plan; set pg_trgm.word_similarity_threshold = 0.7"
        )
        async with db.transaction(isolation="repeatable_read", readonly=True):
            discovery = PostgresDiscovery(db)
            assert await discovery.organization_id("missing") is None
            assert await discovery.organization_id(org.name) == org.id
            assert await db.fetchval("show plan_cache_mode") == "force_custom_plan"
            assert await db.fetchval("show pg_trgm.word_similarity_threshold") == "0.4"
        assert await db.fetchval("show plan_cache_mode") == "force_generic_plan"
        assert await db.fetchval("show pg_trgm.word_similarity_threshold") == "0.7"
    finally:
        await db.close()


async def test_draft_heading_pages_finish_with_published_description_matches(
    uow: PostgresStore,
) -> None:
    org, cat, ns = await tree(uow)
    author = Actor("author", "Author", frozenset({"team"}))
    reader = Actor("reader", "Reader", frozenset({"readers"}))
    published = collection(cat, ns, "first", metadata={"description": "aurora"})
    drafts = [
        collection(cat, ns, f"day{i}", state=State.DRAFT, metadata={"title": "winter aurora"})
        for i in range(5)
    ]
    async with uow.transaction() as tx:
        await tx.grants.replace(Scope.catalog(cat.id), Role.CONTRIBUTOR, ["team"], "admin")
        await tx.grants.replace(Scope.catalog(cat.id), Role.READER, ["readers"], "admin")
        for record in [published, *drafts]:
            await tx.collections.insert(record)
    discovery = Discovery(uow)
    query = Query(org.name, "aurora", drafts=True)
    first = await discovery.search(author, query, limit=2)
    assert first.next_cursor
    second = await discovery.search(author, query, first.next_cursor, limit=2)
    assert second.next_cursor
    last = await discovery.search(author, query, second.next_cursor, limit=2)
    assert last.next_cursor is None
    assert [item.id for item in first.items + second.items + last.items] == [
        record.id for record in [*drafts, published]
    ]
    denied = await discovery.search(reader, query)
    assert [item.id for item in denied.items] == [published.id]


async def test_queue_retries_stale_work_and_transactional_deletes(
    uow: PostgresStore, database_url: str
) -> None:
    _, cat, ns = await tree(uow)
    record = collection(
        cat,
        ns,
        "ace",
        metadata={
            "title": "Plasma",
            "description": "Solar wind",
            "keywords": ["ions", {"secret": "hidden"}],
            "instrument": "SWEPAM",
            "mission": "ACE",
            "labels": {"secret": "hidden"},
            "unapproved": "hidden",
        },
    )
    draft = collection(cat, ns, "draft", state=State.DRAFT)
    db = await asyncpg.connect(database_url)
    try:
        queue = IndexQueue(db)
        with pytest.raises(RuntimeError):
            async with uow.transaction() as tx:
                await tx.collections.insert(record)
                assert await queue.claim() is None
                raise RuntimeError("rollback")
        assert await queue.claim() is None
        async with uow.transaction() as tx:
            await tx.collections.insert(record)
            await tx.collections.insert(draft)
        one = await queue.claim()
        assert one and one.id == record.id
        assert "hidden" not in one.text and "secret" not in one.text
        assert all(t in one.text for t in ("Plasma", "Solar wind", "ions", "SWEPAM", "ACE"))
        assert await queue.claim() is None
        await db.execute("update huron.search_jobs set next_attempt=now()")
        two = await queue.claim()
        assert two and two.lease != one.lease
        assert not await queue.complete(one, "old", (1.0, 0.0))
        assert await queue.retry(two)
        assert not await queue.retry(two)
        assert await queue.claim() is None
        async with uow.transaction() as tx:
            await tx.collections.update(replace(record, version=2))
        three = await queue.claim()
        assert three and three.version == 2
        async with uow.transaction() as tx:
            await tx.collections.update(replace(record, version=3))
        assert not await queue.complete(three, "old", (1.0, 0.0))
        four = await queue.claim()
        assert four and await queue.complete(four, "old", (1.0, 0.0))
        assert not await queue.complete(four, "old", (1.0, 0.0))
        with pytest.raises(ValueError):
            await queue.reindex(0)
        assert await queue.reindex(1) == 1
        worker = Indexer(queue, _Model(None))
        assert await worker.step()
        assert not await worker.step()
        assert await queue.reindex(1) == 1
        five = await queue.claim()
        assert five and five.version == 3
        async with uow.transaction() as tx:
            await tx.collections.delete(record.id)
        assert not await queue.complete(five, "new", (1.0, 0.0))
        assert await queue.reindex() == 0
        assert await queue.claim() is None
    finally:
        await db.close()


async def test_hybrid_is_permission_filtered_versioned_and_deterministic(
    uow: PostgresStore, database_url: str
) -> None:
    org, cat, ns = await tree(uow)
    reader = Actor("observer", "Observer", frozenset({"team"}))
    hidden = catalog(org, cat.schema_id, "private")
    secret = namespace(hidden, "secret")
    first = collection(cat, ns, "ace", metadata={"title": "Plasma", "labels": {"site": "A"}})
    second = collection(cat, ns, "psp", metadata={"title": "Heliosphere"})
    async with uow.transaction() as tx:
        if not await tx.connection.fetchval(
            "select exists(select from pg_available_extensions where name='vector')"
        ):
            pytest.skip("the PostgreSQL server has no pgvector extension")
        await tx.connection.execute("create extension if not exists vector")
        await tx.grants.replace(Scope.catalog(cat.id), Role.READER, ["team"], "admin")
        await tx.catalogs.insert(hidden)
        await tx.namespaces.insert(secret)
        await tx.collections.insert(collection(hidden, secret, "hidden"))
        await tx.collections.insert(first)
        await tx.collections.insert(second)
    model = _Model((1.0, 0.0))
    query = Query(org.name, "stellar outflow")
    search = Discovery(uow, SearchOptions(embeddings=model))
    assert not (await search.search(reader, query)).items
    db = await asyncpg.connect(database_url)
    try:
        queue = IndexQueue(db)
        worker = Indexer(queue, model)
        for _ in range(3):
            assert await worker.step()
        assert not await worker.step()
        page = await search.search(reader, query)
        assert [hit.id for hit in page.items] == [first.id, second.id]
        assert page.items[0].reason == "Semantic"
        exact = await search.search(reader, Query(org.name, second.identifier))
        assert exact.items[0].id == second.id and exact.items[0].reason == "Exact path"
        filtered = await search.search(reader, replace(query, labels=(("site", "A"),)))
        assert [h.id for h in filtered.items] == [first.id]
        assert not (await search.search(reader, replace(query, kind="namespace"))).items
        assert not (await search.suggest(reader, org.name, "stellar")).items
        first_page = await search.search(reader, query, limit=1)
        assert first_page.next_cursor
        rest = await search.search(reader, query, first_page.next_cursor, 1)
        assert first_page.items + rest.items == page.items
        model.model = "new"
        assert not (await search.search(reader, query)).items
        model.model = "science-v1"
        assert await queue.reindex(1) == 3
        with pytest.raises(InvalidCursor):
            await search.search(reader, query, first_page.next_cursor, 1)
        for _ in range(3):
            assert await worker.step()
        counted = await search.search(reader, replace(query, facets=True), limit=1)
        assert dict(counted.facets) == {"collection": 2}
        async with uow.transaction() as tx:
            await tx.collections.update(replace(first, version=2))
        assert [hit.id for hit in (await search.search(reader, query)).items] == [second.id]
        model.vector = None
        assert not (await search.search(reader, query)).items
        assert (await search.search(reader, Query(org.name, "plasm"))).items[0].id == first.id
        model.vector = (1.0, 0.0)
        async with uow.transaction() as tx:
            await tx.grants.replace(Scope.catalog(cat.id), Role.READER, [], "admin")
        with pytest.raises(NotFound):
            await search.search(reader, query)
    finally:
        await db.close()


async def test_semantic_limit_applies_after_visibility_and_dimension_checks(
    uow: PostgresStore,
) -> None:
    org, cat, ns = await tree(uow)
    hidden = catalog(org, cat.schema_id, "ahead")
    private = namespace(hidden, "secret")
    reader = Actor("observer", "Observer", frozenset({"team"}))
    async with uow.transaction() as tx:
        if not await tx.connection.fetchval(
            "select exists(select from pg_available_extensions where name='vector')"
        ):
            pytest.skip("the PostgreSQL server has no pgvector extension")
        await tx.connection.execute("create extension if not exists vector")
        await tx.grants.replace(Scope.catalog(cat.id), Role.READER, ["team"], "admin")
        await tx.catalogs.insert(hidden)
        await tx.namespaces.insert(private)
        await tx.collections.insert(collection(hidden, private, "ahead"))
        incompatible = collection(cat, ns, "different")
        await tx.collections.insert(incompatible)
        for index in reversed(range(101)):
            await tx.collections.insert(collection(cat, ns, f"run{index:03}"))
        await tx.connection.execute(
            """update huron.search_jobs set model='science-v1', next_attempt=null,
               embedding=case when id=$1 then array[1,0,0] else array[1,0] end""",
            incompatible.id,
        )
    discovery = Discovery(uow, SearchOptions(embeddings=_Model((1.0, 0.0))))
    query = Query(org.name, "outflow")
    paths = []
    cursor = None
    for _ in range(4):
        page = await discovery.search(reader, query, cursor, 25)
        paths.extend(hit.path for hit in page.items)
        cursor = page.next_cursor
    assert paths == [f"{cat.name}.{ns.path}.run{index:03}" for index in range(100)]
    assert cursor is None


async def test_revoke_during_index_lag_filters_the_entire_search(uow: PostgresStore) -> None:
    settings = replace(SETTINGS, polaris_enabled=True)
    clock = frozen()
    await bootstrap(uow, clock, settings)
    lake = build_lake(uow, clock, settings)
    assert PLATFORM_ADMIN.user_id
    async with uow.transaction() as tx:
        await tx.grants.remember_user(PLATFORM_ADMIN.user_id, "test", PLATFORM_ADMIN.subject)
    sample = await survey(lake)
    reader = Actor("observer", "Observer", frozenset({GROUP}))
    query = Query("earth", "flight", drafts=True, facets=True)
    first = await lake.discovery.search(reader, query, limit=2)
    assert dict(first.facets) == {"asset": 4, "collection": 2} and first.next_cursor
    assert (await lake.discovery.suggest(reader, "earth", "aard")).items[0].id == sample.summary.id
    async with uow.transaction() as tx:
        await tx.connection.execute(
            "delete from huron.search_documents where kind='asset' and id=$1", sample.calibrated.id
        )
        await tx.connection.execute(
            "update huron.search_documents set title='Forged' where kind='asset' and id=$1",
            sample.cube.id,
        )
    await withdraw(lake)
    with pytest.raises(InvalidCursor):
        await lake.discovery.search(reader, query, first.next_cursor, 2)
    assert not (await lake.discovery.suggest(reader, "earth", "aard")).items
    assert not (await lake.discovery.search(reader, Query("earth", "aardvar"))).suggestion
    with pytest.raises(NotFound):
        await lake.assets.relationship(reader, sample.edge)
    assert not (await lake.assets.relationships(reader, sample.calibrated.id, 1, None)).items
    visible = await lake.discovery.search(reader, query, limit=2)
    assert len(visible.items) == 2 and visible.next_cursor
    assert dict(visible.facets) == {"asset": 3, "collection": 1}
    tail = await lake.discovery.search(reader, query, visible.next_cursor, 2)
    assert len(tail.items) == 2 and not tail.next_cursor and tail.facets == visible.facets
    hits = (*visible.items, *tail.items)
    source = UUID(sample.original.reference)
    assert {hit.id for hit in hits} == {
        sample.calibrated.id,
        sample.cube.id,
        sample.original.id,
        source,
    }
    assert all(hit.title != "Forged" for hit in hits)
    assert dict(
        (await lake.discovery.search(reader, Query("earth", facets=True, kind="asset"))).facets
    ) == {"asset": 3}
    assets = await lake.discovery.search(reader, Query("earth", "infrared", kind="asset"))
    assert {hit.level for hit in assets.items} == {"original", "calibrated"}
    assert {hit.asset_kind for hit in assets.items} == {"icechunk", "collection"}
    async with uow.transaction() as tx:
        await tx.connection.execute("alter table huron.collections disable trigger search_update")
    version = sample.original.revision
    for title in ("Vanished", "Flight observation"):
        record = await lake.collections.update(
            PLATFORM_ADMIN, source, version, Update(metadata_patch={"title": title})
        )
        version = record.collection.version
        if title == "Vanished":
            new = await lake.discovery.search(reader, Query("earth", "vanished"))
            assert [row.id for row in new.items] == [source]
            assert len((await lake.discovery.search(reader, query)).items) == 3
    async with uow.transaction() as tx:
        await tx.connection.execute("alter table huron.collections enable trigger search_update")
    with pytest.raises(InvalidCursor):
        await lake.discovery.search(reader, query, visible.next_cursor, 2)
    authoritative = await lake.discovery.search(reader, query)
    assert authoritative.items == hits
    for step in ("lexical", "hybrid"):
        async with uow.transaction() as tx:
            queue = IndexQueue(tx.connection)
            if step == "lexical":
                assert await queue.rebuild(1) == 6
            else:
                assert await queue.reindex(2) == 1
        assert await lake.discovery.search(reader, query) == authoritative


class _Model:
    def __init__(self, vector: tuple[float, ...] | None) -> None:
        self.vector = vector
        self.model = "science-v1"

    async def embed(self, text: str) -> tuple[float, ...] | None:
        return self.vector
