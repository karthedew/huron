"""The PostgreSQL unit of work's lifecycle."""

import uuid

import pytest

from huron.core.metastore.postgres import PostgresStore, lock_key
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
