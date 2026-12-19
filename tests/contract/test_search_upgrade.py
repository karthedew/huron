"""Pre-index catalogs are copied without changes to versions or metadata."""

import asyncio
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from alembic import command

from huron.applications.indexer import Indexer
from huron.core.lake.assets.models import Asset, ConceptMap
from huron.core.lake.bindings.models import Binding, NativeTarget
from huron.core.lake.collections.models import Collection, State
from huron.core.lake.discovery import Discovery, Query
from huron.core.metastore.postgres import PostgresStore
from huron.core.metastore.search.jobs import IndexQueue
from huron.core.security.rbac import Actor, Role, Scope
from tests.support.catalog import collection, tree
from tests.support.clock import START
from tests.support.postgres import alembic_config, migrated_database, with_database

pytestmark = pytest.mark.contract


def test_backfill_and_rollback_preserve_every_authoritative_field(database_url: str) -> None:
    with migrated_database(with_database(database_url, "postgres"), "0005_raw_directories") as url:
        record = asyncio.run(_old_catalog(url))
        config = alembic_config(url)
        command.upgrade(config, "head")
        asyncio.run(_verify(url, record, indexed=True))
        command.downgrade(config, "0005_raw_directories")
        asyncio.run(_verify(url, record, indexed=False))


def test_existing_descriptions_survive_backfill_two_rebuilds_and_rollback(
    database_url: str,
) -> None:
    """Rebuild both formats from the local snapshots, with no embedding credentials."""
    revision = "0011_provision_requests"
    with migrated_database(with_database(database_url, "postgres"), revision) as url:
        config = alembic_config(url)
        record, assets = asyncio.run(_descriptions(url))
        command.upgrade(config, "head")
        asyncio.run(_rebuild(url, record, assets))
        command.downgrade(config, revision)
        asyncio.run(_unchanged(url, record, assets))


async def test_unpublished_and_replaced_sources_disappear_even_with_stale_documents(
    uow: PostgresStore,
) -> None:
    """An old index row cannot override either endpoint's current identity."""
    record, assets = await _snapshots(uow)
    file, native = assets
    async with uow.transaction() as tx:
        db = tx.connection
        query = "select id from huron.asset_search"
        revision = "select revision from huron.search_revisions where kind='asset'"
        before = await db.fetchval(revision)
        assert before and {row["id"] for row in await db.fetch(query)} == {file.id, native.id}
        await tx.bindings.save(Binding(native.catalog_id, native.namespace_id, 2), 1)
        assert before != await db.fetchval(revision)
        await tx.bindings.save(_claim(native.catalog_id, native.namespace_id, 3), 2)
        assert [row["id"] for row in await db.fetch(query)] == [file.id]
        await db.execute("alter table huron.collections disable trigger search_update")
        await tx.collections.update(replace(record, version=2, state=State.INCOMPLETE))
        assert [row["id"] for row in await db.fetch(query)] == [file.id]
        await tx.collections.update(replace(record, version=3, state=State.DRAFT))
        assert not await db.fetch(query)
        assert await db.fetchval("select state from huron.collection_search") == "draft"
        assert (
            await db.fetchval("select count(*) from huron.search_documents where kind='asset'") == 2
        )
        await db.execute("alter table huron.collections enable trigger search_update")


async def test_missing_inserts_and_stale_matches_use_current_records(
    uow: PostgresStore,
) -> None:
    """Fallback must find new matches as well as suppress obsolete hits."""
    record, assets = await _snapshots(uow)
    async with uow.transaction() as tx:
        db = tx.connection
        await db.execute("alter table huron.assets disable trigger search_insert")
        await db.execute("alter table huron.collections disable trigger search_update")
        revision = "select revision from huron.search_revisions where kind=$1 and not draft"
        asset_revision = await db.fetchval(revision, "asset")
        initial = await db.fetchval(revision, "collection")
        other = replace(assets[1], id=uuid4(), reference="other")
        await tx.assets.insert_asset(other)
        assert asset_revision != await db.fetchval(revision, "asset")
        assert (
            await db.fetchval("select title from huron.asset_search where id=$1", other.id)
            == "other"
        )
        updated = replace(record, version=2, metadata={"title": "changed"})
        await tx.collections.update(updated)
        assert initial != await db.fetchval(revision, "collection")
        assert await db.fetchval("select title from huron.collection_search") == "changed"
        await tx.collections.update(replace(record, version=3))
        assert initial != await db.fetchval(revision, "collection")
        assert await db.fetchval("select title from huron.collection_search") == "Radiance"
        await db.execute("alter table huron.collections enable trigger search_update")
        await db.execute("alter table huron.assets enable trigger search_insert")
        await IndexQueue(db).reindex(1)
        assert await db.fetchval("select count(*) from huron.search_pending") == 0
        assert (
            await db.fetchval(
                "select source_revision from huron.search_documents where kind='collection'"
            )
            == 3
        )
        assert (
            await db.fetchval("select count(*) from huron.search_documents where kind='asset'") == 3
        )


async def test_offline_rebuild_replaces_orphans_after_a_restore_without_invalidation(
    uow: PostgresStore,
) -> None:
    """Recover lost sources and discard stale IDs without touching unrelated records."""
    await _snapshots(uow)
    async with uow.transaction() as tx:
        db = tx.connection
        statement = "select * from huron.search_documents order by kind,id"
        before = await db.fetch(statement)
        assert {row["kind"] for row in before if row["source_revision"] is None} == {
            "catalog",
            "namespace",
            "schema",
        }
        # This simulates a failed offline import. Serve no traffic before the rebuild.
        await db.execute("alter table huron.search_documents disable trigger invalidate_update")
        await db.execute(
            "update huron.search_documents set id=gen_random_uuid() "
            "where kind in ('asset','collection')"
        )
        await db.execute("alter table huron.search_documents enable trigger invalidate_update")
        assert not await db.fetch("select * from huron.search_pending")
        assert await IndexQueue(db).rebuild(2) == 6
        assert await db.fetch(statement) == before


async def test_worker_recovers_dropped_descriptions_without_embedding_them(
    uow: PostgresStore,
) -> None:
    """Repairs read immutable snapshots locally even if no embedding job is due."""
    _, assets = await _snapshots(uow)
    async with uow.transaction() as tx:
        db = tx.connection
        queue = IndexQueue(db)
        model = _LocalModel()
        worker = Indexer(queue, model)
        assert await worker.step()
        assert not await worker.step()
        await db.execute(
            "update huron.search_documents set source_revision=null,title='unverified' "
            "where kind='asset'"
        )
        assert await worker.step()
        assert not await worker.step()
        assert (
            await db.fetchval("select title from huron.search_documents where id=$1", assets[1].id)
            == "cube"
        )
        assert await db.fetchval("select model from huron.search_jobs") == "local"
        assert len(model.calls) == 1 and "flight" in model.calls[0]


async def test_operator_can_rebuild_lexical_rows_without_the_vector_extension(
    database_url: str,
    uow: PostgresStore,
) -> None:
    """The lexical command works with the default search provider and no external endpoint."""
    await _snapshots(uow)
    async with uow.transaction() as tx:
        await tx.connection.execute(
            "delete from huron.search_documents where kind in ('collection','asset')"
        )
    result = await asyncio.to_thread(
        subprocess.run,
        [sys.executable, "-B", "-m", "huron.applications.indexer", "--reindex"],
        env={
            "HURON_DATABASE_URL": database_url,
            "HURON_STORE": "postgres",
            "HURON_INSTANCE_ID": str(uuid4()),
            "HURON_ISSUER": "https://huron.test",
            "HURON_COMPANY_ISSUER": "https://company.test",
            "HURON_COMPANY_AUDIENCE": "huron",
            "PYTHONPATH": str(Path(__file__).resolve().parents[2] / "src"),
        },
        capture_output=True,
        check=True,
        text=True,
        timeout=30,
    )
    assert result.stdout.strip() == "Rebuilt 3 search records"
    async with uow.transaction() as tx:
        assert not await tx.connection.fetch("select * from huron.search_pending")
        assert (
            await tx.connection.fetchval(
                "select count(*) from huron.search_documents where kind in ('asset','collection')"
            )
            == 3
        )


class _LocalModel:
    model = "local"

    def __init__(self) -> None:
        self.calls: list[str] = []

    async def embed(self, text: str) -> tuple[float, ...]:
        self.calls.append(text)
        return (1.0,)


async def _descriptions(url: str) -> tuple[Collection, tuple[Asset, Asset]]:
    store = PostgresStore(url)
    await store.connect()
    try:
        return await _snapshots(store)
    finally:
        await store.close()


def _claim(catalog: UUID, namespace: UUID, revision: int) -> Binding:
    return Binding(
        catalog, namespace, revision, NativeTarget("site", "realm", "native", ("sky",), "original")
    )


async def _snapshots(store: PostgresStore) -> tuple[Collection, tuple[Asset, Asset]]:
    _, cat, ns = await tree(store)
    record = collection(
        cat, ns, "flight", metadata={"title": "Radiance", "description": "from orbit"}
    )
    mapping = ConceptMap(uuid4(), cat.schema_id, 1, {"band": "urn:band"}, START, "author")
    file = Asset(
        uuid4(),
        cat.id,
        ns.id,
        "collection",
        "original",
        str(record.id),
        1,
        mapping.id,
        record.metadata,
        START,
        "author",
    )
    native = replace(
        file,
        id=uuid4(),
        kind="icechunk",
        level="calibrated",
        reference="cube",
        metadata={"band": "red", "keywords": ["orbit", 4], "labels": {"sensor": "telescope"}},
    )
    async with store.transaction() as tx:
        await tx.collections.insert(record)
        await tx.bindings.save(_claim(cat.id, ns.id, 1), 0)
        await tx.assets.insert_mapping(mapping)
        await tx.assets.insert_asset(file)
        await tx.assets.insert_asset(native)
    return record, (file, native)


async def _rebuild(url: str, record: Collection, assets: tuple[Asset, Asset]) -> None:
    store = PostgresStore(url)
    await store.connect()
    try:
        async with store.transaction() as tx:
            db = tx.connection
            statement = "select * from huron.asset_search order by level"
            expected = await db.fetch(statement)
            assert len(expected) == 2
            native, file = expected
            assert native["id"] == assets[1].id and native["title"] == "cube"
            assert native["path"] == f"heliophysics.solar-wind.{assets[1].id}"
            assert native["labels"] == {"sensor": "telescope"}
            assert await db.fetchval(
                "select terms @@ to_tsquery('simple',"
                "'icechunk & calibrated & red & orbit & telescope') "
                "from huron.asset_search where id=$1",
                native["id"],
            )
            assert file["id"] == assets[0].id and file["excerpt"] == "from orbit"
            collection_rows = await db.fetch("select * from huron.collection_search")
            assert [row["id"] for row in collection_rows] == [record.id]
            queue = IndexQueue(db)
            for action in ("delete from", "update"):
                suffix = " set title='forged'" if action == "update" else ""
                await db.execute(
                    f"{action} huron.search_documents{suffix} where kind in ('asset','collection')"
                )
                assert await db.fetch(statement) == expected
                assert await db.fetch("select * from huron.collection_search") == collection_rows
                assert await queue.reindex(1) == 1
                assert await db.fetch(statement) == expected
                assert await db.fetch("select * from huron.collection_search") == collection_rows
                assert await db.fetchval("select count(*) from huron.search_pending") == 0
                assert (
                    await db.fetchval(
                        "select count(*) from huron.search_documents"
                        " where kind='asset' and title<>'forged'"
                    )
                    == 2
                )
                assert await db.fetchval("select id from huron.search_jobs") == record.id
                assert await db.fetchval("select count(*) from huron.search_jobs") == 1
    finally:
        await store.close()


async def _unchanged(url: str, record: Collection, assets: tuple[Asset, Asset]) -> None:
    store = PostgresStore(url)
    await store.connect()
    try:
        async with store.transaction() as tx:
            assert await tx.collections.get(record.id) == record
            for asset in assets:
                assert await tx.assets.get_asset(asset.id) == asset
            assert not await tx.connection.fetch(
                "select from huron.search_documents where kind='asset'"
            )
            await tx.collections.update(replace(record, version=2, metadata={"title": "change"}))
            assert (
                await tx.connection.fetchval(
                    "select title from huron.search_documents where kind='collection'"
                )
                == "change"
            )
    finally:
        await store.close()


async def _old_catalog(url: str) -> Collection:
    store = PostgresStore(url)
    await store.connect()
    try:
        _, cat, ns = await tree(store)
        record = replace(
            collection(
                cat,
                ns,
                "run",
                metadata={
                    "title": "Straße",
                    "description": "a " * 70000 + "radio source",
                    "keywords": ["δ-ray", 1000],
                    "labels": {"site": "Northern"},
                    "exact": 2**80 + 1,
                },
            ),
            version=9,
        )
        async with store.transaction() as tx:
            await tx.grants.replace(Scope.catalog(cat.id), Role.READER, ["readers"], "admin")
            await tx.collections.insert(record)
        return record
    finally:
        await store.close()


async def _verify(url: str, record: Collection, *, indexed: bool) -> None:
    store = PostgresStore(url)
    await store.connect()
    try:
        async with store.transaction() as tx:
            assert await tx.collections.get(record.id) == record
            if indexed:
                assert await tx.connection.fetchval("select version from huron.search_jobs") == 9
        if indexed:
            search = Discovery(store)
            reader = Actor("reader", "Reader", frozenset({"readers"}))
            for q in ("STRASSE", "radio δ", "SOURCE"):
                result = await search.search(
                    reader, Query("helio", q, labels=(("site", "Northern"),))
                )
                assert [h.id for h in result.items] == [record.id]
    finally:
        await store.close()
