"""The PostgreSQL unit of work's lifecycle."""

import asyncio
import uuid

import pytest

from huron.core.metastore.postgres import PostgresStore, PostgresTransaction, lock_key
from huron.core.security.rbac import PLATFORM, Scope
from huron.pkg.errors import Conflict, Unavailable
from huron.pkg.metrics import Metrics
from tests.support.catalog import catalog, collection, namespace, organization, tree

pytestmark = pytest.mark.contract


@pytest.mark.parametrize("table", ["organizations", "catalogs", "namespaces", "collections"])
async def test_insert_rejects_a_write_suppressed_by_a_trigger(
    uow: PostgresStore, table: str
) -> None:
    """An insert that creates no row must abort the transaction."""
    org, cat, ns = await tree(uow)
    with pytest.raises(Conflict):
        async with uow.transaction() as tx:
            await tx.connection.execute(
                "create function huron.skip_insert() returns trigger language plpgsql"
                " as $$ begin return null; end $$;"
                f" create trigger skip_insert before insert on huron.{table}"
                " for each row execute function huron.skip_insert()"
            )
            if table == "organizations":
                await tx.organizations.insert(organization("other"))
            elif table == "catalogs":
                await tx.catalogs.insert(catalog(org, cat.schema_id, "other"))
            elif table == "namespaces":
                await tx.namespaces.insert(namespace(cat, "other"))
            else:
                await tx.collections.insert(collection(cat, ns, "other"))
            pytest.fail("The store reported success without inserting a record.")


async def test_ping_reflects_the_pool(database_url: str) -> None:
    store = PostgresStore(database_url)
    assert await store.ping() is False
    with pytest.raises(Unavailable):
        async with store.transaction():
            pass
    await store.connect()
    assert await store.ping() is True
    async with store.transaction() as tx:
        await tx.lock_catalog(uuid.uuid4())
    await store.close()
    await store.close()
    assert await store.ping() is False


async def test_unreachable_databases_are_unavailable() -> None:
    store = PostgresStore("postgresql://nobody@127.0.0.1:1/none")
    with pytest.raises(Unavailable):
        await store.connect()


async def test_a_broken_pool_does_not_ping(database_url: str) -> None:
    metrics = Metrics()
    store = PostgresStore(database_url, metrics=metrics)
    await store.connect()
    assert store._pool is not None
    await store._pool.close()
    assert await store.ping() is False
    assert b'huron_pool_acquire_failures_total{operation="unavailable"} 1.0' in metrics.render()


def test_lock_keys_are_stable_signed_64_bit_integers() -> None:
    value = uuid.UUID(int=1)
    assert lock_key("catalog", value) == lock_key("catalog", value)
    assert lock_key("catalog", value) != lock_key("collection", value)
    assert -(2**63) <= lock_key("catalog", value) < 2**63


@pytest.mark.parametrize(
    "scope", [PLATFORM, Scope.organization(uuid.UUID(int=1)), Scope.catalog(uuid.UUID(int=1))]
)
@pytest.mark.parametrize(("held", "requested"), [(False, True), (True, False), (True, True)])
async def test_exclusive_authority_conflicts_until_the_transaction_ends(
    uow: PostgresStore, scope: Scope, held: bool, requested: bool
) -> None:
    """A grant change must wait for a protected write, and vice versa."""
    async with (
        asyncio.timeout(5),
        uow.transaction() as contender,
        asyncio.TaskGroup() as tasks,
        uow.transaction() as holder,
    ):
        await holder.lock_authority(scope, exclusive=held)
        locks = await holder.connection.fetchval(
            "select count(*) from pg_locks where pid = pg_backend_pid() and locktype = 'advisory'"
        )
        assert locks == 1
        tasks.create_task(contender.lock_authority(scope, exclusive=requested))
        await _wait_for_lock(holder, contender)


async def test_shared_authority_and_unrelated_grant_changes_can_overlap(
    uow: PostgresStore,
) -> None:
    """Different IDs and scope types have independent keys, even for the same UUID."""
    a, b = uuid.uuid4(), uuid.uuid4()
    async with asyncio.timeout(5), uow.transaction() as first, uow.transaction() as second:
        for scope in (PLATFORM, Scope.organization(a), Scope.catalog(a)):
            await first.lock_authority(scope)
            await second.lock_authority(scope)
        await first.lock_authority(Scope.organization(b), exclusive=True)
        await second.lock_authority(Scope.catalog(b), exclusive=True)
        await first.lock_catalog(b)
        await second.lock_organization(b)


async def test_only_the_same_organization_mutex_blocks_a_resource_edit(
    uow: PostgresStore,
) -> None:
    """The organization mutex is independent of grant and catalog locks."""
    owner = uuid.uuid4()
    async with (
        asyncio.timeout(5),
        uow.transaction() as contender,
        asyncio.TaskGroup() as tasks,
        uow.transaction() as holder,
    ):
        await holder.lock_organization(owner)
        await contender.lock_authority(Scope.organization(owner), exclusive=True)
        await contender.lock_catalog(owner)
        await contender.lock_organization(uuid.uuid4())
        tasks.create_task(contender.lock_organization(owner))
        await _wait_for_lock(holder, contender)


async def test_metrics_observe_the_pool_and_queue_without_sql_text(database_url: str) -> None:
    metrics = Metrics()
    store = PostgresStore(database_url, 2, metrics=metrics, statement_cache_size=0)
    await store.collect_metrics(True)
    await store.connect()
    try:
        async with store.transaction() as tx:
            await tx.connection.fetchval("select 'secret text'")
            await store.collect_metrics(False)
            assert b"huron_pool_in_use 1.0" in metrics.render()
        await store.collect_metrics(True)
        body = metrics.render()
        assert b"huron_pool_capacity 2.0" in body
        assert b"huron_index_queue_depth" in body
        assert b"huron_pool_wait_seconds_count" in body
        assert b"huron_database_query_seconds_count" in body
        assert b"secret text" not in body
    finally:
        await store.close()


async def _wait_for_lock(holder: PostgresTransaction, contender: PostgresTransaction) -> None:
    """Observe a real wait between these connections on the same advisory key."""
    query = """
        select count(*) from pg_locks held join pg_locks waiting
        using (locktype, database, classid, objid, objsubid)
        where held.pid = pg_backend_pid() and waiting.pid = $1
          and held.locktype = 'advisory' and held.granted and not waiting.granted
    """
    while not await holder.connection.fetchval(query, contender.connection.get_server_pid()):
        pass
