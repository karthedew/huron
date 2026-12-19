"""Storage guarantees for optional Polaris claims and preexisting catalogs."""

import asyncio
from dataclasses import replace

import pytest
from alembic import command
from sqlalchemy.exc import DBAPIError

from huron.core.lake.audit import Action
from huron.core.lake.bindings.models import Binding, NativeTarget
from huron.core.lake.bootstrap import bootstrap, build_lake
from huron.core.lake.catalogs.models import Catalog
from huron.core.lake.errors import VersionConflict
from huron.core.lake.namespaces.models import Namespace
from huron.core.lake.transaction import UnitOfWork
from huron.core.metastore.postgres import PostgresStore
from huron.pkg.errors import Conflict, Invalid
from tests.support.catalog import catalog, tree
from tests.support.clock import frozen
from tests.support.lake import PLATFORM_ADMIN, SETTINGS
from tests.support.postgres import alembic_config, migrated_database, with_database

pytestmark = pytest.mark.contract

_BEFORE = "0008_authorization_config"
_AFTER = "0009_backend_bindings"
_TARGET = NativeTarget("local", "science", "native", (), "9007199254740993")


def test_populated_upgrade_and_rollback_preserve_unlinked_catalogs(database_url: str) -> None:
    """Restore the previous schema and upgrade again without inferring a Polaris link."""
    with migrated_database(with_database(database_url, "postgres"), _BEFORE) as url:
        config = alembic_config(url)
        records = asyncio.run(_seed(url))
        command.upgrade(config, _AFTER)
        asyncio.run(_check_records(url, *records, upgraded=True))
        command.downgrade(config, _BEFORE)
        asyncio.run(_check_records(url, *records, upgraded=False))
        command.upgrade(config, _AFTER)
        asyncio.run(_check_records(url, *records, upgraded=True))
        asyncio.run(_record_unlink(url, records[0]))
        with pytest.raises(DBAPIError, match="cannot downgrade recorded binding revisions"):
            command.downgrade(config, _BEFORE)
        asyncio.run(_check_records(url, *records, upgraded=True, revision=2))


@pytest.mark.parametrize(
    "other",
    [replace(_TARGET, catalog="alias"), replace(_TARGET, identity="replacement")],
    ids=["same-identity", "same-name"],
)
async def test_only_the_winning_claim_is_audited_after_both_writers_reach_the_insert(
    uow: PostgresStore, other: NativeTarget
) -> None:
    """Force the two catalog transactions to compete on each independent unique constraint."""
    settings = replace(SETTINGS, polaris_enabled=True)
    clock = frozen()
    await bootstrap(uow, clock, settings)
    lake = build_lake(uow, clock, settings)
    names = ("north", "south")
    for name in names:
        await lake.organizations.create(PLATFORM_ADMIN, name)
        await lake.catalogs.create(PLATFORM_ADMIN, name, name)

    async def claim(name: str, native: NativeTarget) -> Binding | Conflict:
        current = await lake.bindings.get(PLATFORM_ADMIN, name)
        try:
            return await lake.bindings.link(PLATFORM_ADMIN, name, current.fingerprint(), native)
        except Conflict as error:
            return error

    async with asyncio.timeout(10), asyncio.TaskGroup() as group, uow.transaction() as tx:
        await tx.connection.execute("lock table huron.backend_bindings in share mode")
        first = group.create_task(claim("north", _TARGET))
        second = group.create_task(claim("south", other))
        while (
            await tx.connection.fetchval(
                "select count(*) from pg_locks where not granted"
                " and relation='huron.backend_bindings'::regclass and mode='RowExclusiveLock'"
                " and pg_backend_pid()=any(pg_blocking_pids(pid))"
            )
            != 2
        ):
            assert not first.done() and not second.done()

    results = [first.result(), second.result()]
    (winner,) = [result for result in results if isinstance(result, Binding)]
    (loser,) = [result for result in results if isinstance(result, Conflict)]
    assert loser.status == 409
    events = []
    for name in names:
        current = await lake.bindings.get(PLATFORM_ADMIN, name)
        assert current == (
            winner if current.catalog_id == winner.catalog_id else Binding(current.catalog_id, None)
        )
        page = await lake.audit.for_catalog(PLATFORM_ADMIN, name)
        events.extend(entry for entry in page.items if entry.action == Action.BINDING_LINK)
    assert [entry.object_id for entry in events] == [winner.catalog_id]


async def test_save_requires_the_current_revision_and_advances_it_once(
    binding_store: UnitOfWork,
) -> None:
    """A delayed insert, update or unlink cannot claim a newer revision."""
    store = binding_store
    _, cat, _ = await tree(store)
    claim = Binding(cat.id, None, 1, _TARGET)
    unlink = Binding(cat.id, None, 2)
    async with store.transaction() as tx:
        assert await tx.bindings.get(cat.id) == Binding(cat.id, None)
    with pytest.raises(VersionConflict) as error:
        await _save(store, unlink, 1)
    assert error.value.current_version == 0
    with pytest.raises(Invalid):
        await _save(store, replace(claim, revision=2), 0)
    await _save(store, claim, 0)
    with pytest.raises(VersionConflict) as error:
        await _save(store, claim, 0)
    assert error.value.current_version == 1
    async with store.transaction() as tx:
        assert await tx.bindings.get(cat.id) == claim
        await tx.bindings.save(unlink, 1)
    with pytest.raises(VersionConflict) as error:
        await _save(store, unlink, 1)
    assert error.value.current_version == 2
    async with store.transaction() as tx:
        assert await tx.bindings.get(cat.id) == unlink


async def test_save_rejects_a_missing_or_foreign_local_parent(binding_store: UnitOfWork) -> None:
    """The adapter enforces membership even when called without a management operation."""
    store = binding_store
    org, first, ns = await tree(store)
    second = catalog(org, first.schema_id, "other")
    native = replace(_TARGET, namespace=("native.child",), identity="child")
    with pytest.raises(Invalid):
        await _save(store, Binding(second.id, None, 1, _TARGET), 0)
    async with store.transaction() as tx:
        await tx.catalogs.insert(second)
    with pytest.raises(Invalid):
        await _save(store, Binding(second.id, ns.id, 1, native), 0)
    with pytest.raises(Invalid):
        await _save(store, Binding(first.id, ns.id, 1, _TARGET), 0)
    await _save(store, Binding(first.id, ns.id, 1, native), 0)
    async with store.transaction() as tx:
        assert await tx.bindings.get(second.id, ns.id) == Binding(second.id, ns.id)
        assert not await tx.bindings.has_children(Binding(second.id, None))
        assert await tx.bindings.has_children(Binding(first.id, None))
        await tx.bindings.save(Binding(first.id, ns.id, 2), 1)
        assert not await tx.bindings.has_children(Binding(first.id, None))
        await tx.namespaces.delete(ns.id)
        assert await tx.bindings.get(first.id, ns.id) == Binding(first.id, ns.id)


async def _save(store: UnitOfWork, binding: Binding, expected: int) -> None:
    async with store.transaction() as tx:
        await tx.bindings.save(binding, expected)


async def _seed(url: str) -> tuple[Catalog, Catalog, Namespace]:
    store = PostgresStore(url)
    await store.connect()
    try:
        org, first, ns = await tree(store)
        second = catalog(org, first.schema_id, "other")
        async with store.transaction() as tx:
            await tx.catalogs.insert(second)
        return first, second, ns
    finally:
        await store.close()


async def _record_unlink(url: str, first: Catalog) -> None:
    store = PostgresStore(url)
    await store.connect()
    try:
        await _save(store, Binding(first.id, None, 1, _TARGET), 0)
        await _save(store, Binding(first.id, None, 2), 1)
    finally:
        await store.close()


async def _check_records(
    url: str, first: Catalog, second: Catalog, ns: Namespace, *, upgraded: bool, revision: int = 0
) -> None:
    store = PostgresStore(url)
    await store.connect()
    try:
        async with store.transaction() as tx:
            assert await tx.catalogs.get(first.id) == first
            assert await tx.catalogs.get(second.id) == second
            assert await tx.namespaces.get(ns.id) == ns
            present = await tx.connection.fetchval(
                "select to_regclass('huron.backend_bindings') is not null"
            )
            assert present is upgraded
            if upgraded:
                assert await tx.bindings.get(first.id) == Binding(first.id, None, revision)
                assert await tx.bindings.get(second.id) == Binding(second.id, None)
                assert await tx.bindings.get(first.id, ns.id) == Binding(first.id, ns.id)
    finally:
        await store.close()
