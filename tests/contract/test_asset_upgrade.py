"""Keep historical descriptions independent of live catalog resources."""

import asyncio
from dataclasses import replace

import pytest
from alembic import command
from sqlalchemy.exc import DBAPIError

from huron.core.lake.assets.models import Asset, ConceptMap, Relationship
from huron.core.lake.audit import Action
from huron.core.lake.bindings.models import Binding, NativeTarget
from huron.core.lake.bootstrap import bootstrap, build_lake
from huron.core.lake.catalogs.models import Catalog
from huron.core.lake.errors import VersionConflict
from huron.core.lake.schemas.models import BASE_SCHEMA_NAME
from huron.core.lake.transaction import UnitOfWork
from huron.core.metastore.postgres import PostgresStore
from huron.pkg.errors import Conflict, Invalid
from huron.pkg.identifiers import new_id
from tests.support.catalog import tree
from tests.support.clock import START, frozen
from tests.support.lake import PLATFORM_ADMIN, SETTINGS
from tests.support.postgres import alembic_config, migrated_database, with_database

pytestmark = pytest.mark.contract

_BEFORE = "0009_backend_bindings"
_AFTER = "0010_asset_metadata"


def test_upgrade_keeps_existing_links_without_inferring_descriptive_records(
    database_url: str,
) -> None:
    """The new tables start empty even when a catalog has a Polaris target."""
    with migrated_database(with_database(database_url, "postgres"), _BEFORE) as url:
        config = alembic_config(url)
        catalog, claim = asyncio.run(_seed(url))
        command.upgrade(config, _AFTER)
        asyncio.run(_check_upgrade(url, catalog, claim))
        with pytest.raises(DBAPIError, match="cannot downgrade recorded asset metadata"):
            command.downgrade(config, _BEFORE)


async def test_concurrent_mapping_publications_commit_one_version_and_one_audit(
    uow: PostgresStore,
) -> None:
    """Hold both publications after their version checks until both inserts are pending."""
    clock = frozen()
    await bootstrap(uow, clock, SETTINGS)
    lake = build_lake(uow, clock, SETTINGS)
    async with uow.transaction() as tx:
        profile = await tx.schemas.latest(None, BASE_SCHEMA_NAME)
        assert profile
        schema_id = profile.id

    async def publish(concept: str) -> ConceptMap | VersionConflict:
        try:
            return await lake.schemas.publish_mapping(PLATFORM_ADMIN, schema_id, {"title": concept})
        except VersionConflict as error:
            return error

    async with asyncio.timeout(10), asyncio.TaskGroup() as group, uow.transaction() as tx:
        await tx.connection.execute("lock table huron.concept_maps in share mode")
        first = group.create_task(publish("urn:first"))
        second = group.create_task(publish("urn:second"))
        while (
            await tx.connection.fetchval(
                "select count(*) from pg_locks where not granted"
                " and relation='huron.concept_maps'::regclass and mode='RowExclusiveLock'"
                " and pg_backend_pid()=any(pg_blocking_pids(pid))"
            )
            != 2
        ):
            assert not first.done() and not second.done()

    results = [first.result(), second.result()]
    (winner,) = [result for result in results if isinstance(result, ConceptMap)]
    (loser,) = [result for result in results if isinstance(result, VersionConflict)]
    assert (loser.status, loser.current_version) == (412, 1)
    assert await lake.schemas.mapping(PLATFORM_ADMIN, winner.id) == winner
    async with uow.transaction() as tx:
        assert await tx.assets.latest_version(schema_id) == 1
        events = await tx.connection.fetch(
            "select object_id from huron.audit where action=$1", str(Action.MAPPING_PUBLISH)
        )
        assert [event["object_id"] for event in events] == [winner.id]


async def test_mapping_versions_are_unique_and_reads_keep_the_original_fields(
    binding_store: UnitOfWork,
) -> None:
    """A later mapping can add a field without mutating either copy of an older mapping."""
    _, catalog, _ = await tree(binding_store)
    first = ConceptMap(new_id(), catalog.schema_id, 1, {"band": "urn:band"}, START, "alice")
    second = replace(first, id=new_id(), version=2, fields={"channel": "urn:band"})
    async with binding_store.transaction() as tx:
        assert await tx.assets.get_mapping(first.id) is None
        assert await tx.assets.latest_version(catalog.schema_id) == 0
        await tx.assets.insert_mapping(first)
        first.fields.clear()
        saved = await tx.assets.get_mapping(first.id)
        assert saved and saved.fields == {"band": "urn:band"}
        saved.fields.clear()
        await tx.assets.insert_mapping(second)
    with pytest.raises(VersionConflict) as conflict:
        async with binding_store.transaction() as tx:
            await tx.assets.insert_mapping(replace(second, id=new_id(), version=1))
    assert conflict.value.current_version == 2
    for invalid in (
        replace(second, id=new_id(), version=0),
        replace(second, id=new_id(), version=3, fields={}),
        replace(second, id=new_id(), schema_id=new_id()),
    ):
        with pytest.raises(Invalid):
            async with binding_store.transaction() as tx:
                await tx.assets.insert_mapping(invalid)
    async with binding_store.transaction() as tx:
        saved = await tx.assets.get_mapping(first.id)
        assert saved and saved.fields == {"band": "urn:band"}
        assert await tx.assets.get_mapping(second.id) == second
        assert await tx.assets.latest_version(catalog.schema_id) == 2


async def test_descriptions_and_evidence_survive_local_resource_deletion(
    binding_store: UnitOfWork,
) -> None:
    """Keep exact IDs and distinct assertions about the same pair of assets."""
    _, catalog, namespace = await tree(binding_store)
    mapping = ConceptMap(new_id(), catalog.schema_id, 1, {"band": "urn:band"}, START, "alice")
    source = Asset(
        new_id(),
        catalog.id,
        namespace.id,
        "icechunk",
        "calibrated",
        "sample",
        1,
        mapping.id,
        {"band": ["red"]},
        START,
        "bob",
    )
    target = replace(source, id=new_id(), reference="summary", kind="iceberg", metadata={})
    first = Relationship(new_id(), source.id, target.id, "related", "run 1", START, "carol")
    second = replace(first, id=new_id(), evidence="run 2", created_by="dave")
    async with binding_store.transaction() as tx:
        assert await tx.assets.get_asset(source.id) is None
        assert await tx.assets.get_relationship(first.id) is None
        await tx.assets.insert_mapping(mapping)
        await tx.assets.insert_asset(source)
        source.metadata["band"].append("blue")
        saved = await tx.assets.get_asset(source.id)
        assert saved and saved.metadata == {"band": ["red"]}
        saved.metadata["band"].clear()
        await tx.assets.insert_asset(target)
        await tx.assets.insert_relationship(first)
        await tx.assets.insert_relationship(second)
    with pytest.raises(Conflict):
        async with binding_store.transaction() as tx:
            await tx.assets.insert_asset(replace(source, reference="replacement"))
    with pytest.raises(Conflict):
        async with binding_store.transaction() as tx:
            await tx.assets.insert_relationship(replace(first, evidence="replacement"))
    async with binding_store.transaction() as tx:
        await tx.namespaces.delete(namespace.id)
        await tx.catalogs.delete(catalog.id)
    async with binding_store.transaction() as tx:
        assert await tx.assets.get_asset(source.id) == replace(source, metadata={"band": ["red"]})
        assert await tx.assets.get_asset(target.id) == target
        assert await tx.assets.get_relationship(first.id) == first
        assert await tx.assets.get_relationship(second.id) == second


async def test_descriptions_and_relationships_require_valid_references(
    binding_store: UnitOfWork,
) -> None:
    """A missing map, nonexistent endpoint or self-reference cannot become history."""
    _, catalog, namespace = await tree(binding_store)
    mapping = ConceptMap(new_id(), catalog.schema_id, 1, {"band": "urn:band"}, START, "alice")
    source = Asset(
        new_id(),
        catalog.id,
        namespace.id,
        "icechunk",
        "original",
        "run",
        1,
        mapping.id,
        {},
        START,
        "alice",
    )
    target = replace(source, id=new_id(), reference="other")
    async with binding_store.transaction() as tx:
        await tx.assets.insert_mapping(mapping)
    for bad_asset in (
        replace(source, mapping_id=new_id()),
        replace(source, revision=0),
        replace(source, level=" "),
        replace(source, reference=""),
    ):
        with pytest.raises(Invalid):
            async with binding_store.transaction() as tx:
                await tx.assets.insert_asset(bad_asset)
    async with binding_store.transaction() as tx:
        await tx.assets.insert_asset(source)
        await tx.assets.insert_asset(target)
    edge = Relationship(new_id(), source.id, target.id, "equivalent", "run 1", START, "alice")
    for bad_assertion in (
        replace(edge, source_id=new_id()),
        replace(edge, target_id=new_id()),
        replace(edge, target_id=source.id),
        replace(edge, evidence=""),
    ):
        with pytest.raises(Invalid):
            async with binding_store.transaction() as tx:
                await tx.assets.insert_relationship(bad_assertion)
    async with binding_store.transaction() as tx:
        assert await tx.assets.get_relationship(edge.id) is None


async def _seed(url: str) -> tuple[Catalog, Binding]:
    store = PostgresStore(url)
    await store.connect()
    try:
        _, catalog, _ = await tree(store)
        target = NativeTarget("local", "science", "native", (), "9007199254740993")
        claim = Binding(catalog.id, None, 1, target)
        async with store.transaction() as tx:
            await tx.bindings.save(claim, 0)
        return catalog, claim
    finally:
        await store.close()


async def _check_upgrade(url: str, catalog: Catalog, claim: Binding) -> None:
    store = PostgresStore(url)
    await store.connect()
    try:
        async with store.transaction() as tx:
            assert await tx.catalogs.get(catalog.id) == catalog
            assert await tx.bindings.get(catalog.id) == claim
            for table in ("concept_maps", "assets", "relationships"):
                assert await tx.connection.fetchval(f"select count(*) from huron.{table}") == 0
            mapping = ConceptMap(new_id(), catalog.schema_id, 1, {"a": "urn:a"}, START, "alice")
            await tx.assets.insert_mapping(mapping)
    finally:
        await store.close()
