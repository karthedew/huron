"""Exercise checkout deadlines, cleanup and reuse with real PostgreSQL connections."""

import asyncio
from datetime import timedelta

import asyncpg
import pytest

from huron.core.metastore.postgres import PostgresStore
from huron.pkg.errors import Unavailable
from huron.pkg.metrics import Metrics
from tests.support.api import service
from tests.support.postgres import truncate
from tests.support.queries import RecordedStore

pytestmark = pytest.mark.contract


async def test_wait_timeout_leaves_the_owner_and_the_next_request_usable(database_url: str) -> None:
    await truncate(database_url)
    metrics = Metrics()
    store = PostgresStore(database_url, 1, pool_acquire_timeout_seconds=0.1, metrics=metrics)
    await store.connect()
    async with service(store=store) as api:
        headers = await api.headers("alice")
        async with store.transaction() as holder:
            pid = await holder.connection.fetchval("select pg_backend_pid()")
            name = await holder.connection.fetchval("show application_name")
            await holder.connection.execute("set application_name = 'one request'")
            failed = await api.client.get("/api/v1/context", headers=headers)
            assert failed.status_code == 503
            assert failed.json()["code"] == "DEPENDENCY_UNAVAILABLE"
            assert await holder.connection.fetchval("select 1") == 1
            api.clock.advance(timedelta(minutes=1))
            readiness = await api.client.get("/readyz")
            assert readiness.status_code == 503
            assert readiness.json()["checks"] == {"database": False, "signing_keys": False}
        assert b'huron_pool_acquire_failures_total{operation="timeout"} 2.0' in metrics.render()
        async with store.transaction() as next_tx:
            assert await next_tx.connection.fetchval("select pg_backend_pid()") == pid
            assert await next_tx.connection.fetchval("show application_name") == name
        assert (await api.client.get("/api/v1/context", headers=headers)).status_code == 200


async def test_cancelled_waiters_and_transactions_release_the_only_slot(database_url: str) -> None:
    metrics = Metrics()
    store = PostgresStore(database_url, 1, metrics=metrics)
    await store.connect()
    started = asyncio.Event()

    async def hold() -> None:
        async with store.transaction() as tx:
            await tx.connection.execute("create temporary table cancelled_work (n int)")
            started.set()
            await asyncio.Event().wait()

    holder = asyncio.create_task(hold())
    try:
        await asyncio.wait_for(started.wait(), timeout=5)
        waiter = asyncio.create_task(store.ping())
        await asyncio.sleep(0)
        await store.collect_metrics(False)
        assert b"huron_pool_acquiring 1.0" in metrics.render()
        for task in (waiter, holder):
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        await store.collect_metrics(False)
        body = metrics.render()
        assert b"huron_pool_acquiring 0.0" in body
        assert b"huron_pool_in_use 0.0" in body
        assert b"huron_pool_acquire_failures_total" not in body
        for phase in ("wait", "hold", "release"):
            assert f'huron_pool_{phase}_seconds_count{{operation=""}} 1.0'.encode() in body
        async with store.transaction() as tx:
            assert await tx.connection.fetchval("select to_regclass('cancelled_work')") is None
    finally:
        holder.cancel()
        await asyncio.gather(holder, return_exceptions=True)
        await store.close()


async def test_read_only_isolation_ends_with_the_snapshot(database_url: str) -> None:
    store = PostgresStore(database_url, 1)
    await store.connect()
    try:
        async with store.transaction(snapshot=True) as tx:
            assert await tx.connection.fetchval("show transaction_isolation") == "repeatable read"
            assert await tx.connection.fetchval("show transaction_read_only") == "on"
        async with store.transaction() as tx:
            assert await tx.connection.fetchval("show transaction_read_only") == "off"
            assert await tx.connection.fetchval("show transaction_isolation") == "read committed"
    finally:
        await store.close()


async def test_startup_opens_the_configured_number_of_connections(database_url: str) -> None:
    probe = await asyncpg.connect(database_url)
    store = PostgresStore(database_url, 4, pool_min_size=3)
    sql = "select count(*) from pg_stat_activity where datname = current_database()"
    try:
        before = await probe.fetchval(sql)
        await store.connect()
        assert await probe.fetchval(sql) == before + 3
    finally:
        await store.close()
        await probe.close()


async def test_simultaneous_key_cache_misses_share_one_read(uow: PostgresStore) -> None:
    store = RecordedStore(uow)
    async with service(store=store, key_cache_seconds=60) as api:
        for _ in range(2):
            initial = store.acquisitions
            keys = await asyncio.gather(*(api.runtime.ring() for _ in range(20)))
            assert len({ring.current.kid for ring in keys}) == 1
            assert store.acquisitions == initial + 1
            await api.runtime.ring(refresh=True)
            await api.runtime.ring()
            assert store.acquisitions == initial + 2
            api.clock.advance(timedelta(seconds=60))


async def test_disabled_key_cache_reads_each_time(uow: PostgresStore) -> None:
    store = RecordedStore(uow)
    async with service(store=store, key_cache_seconds=0) as api:
        initial = store.acquisitions
        await api.runtime.ring()
        await api.runtime.ring()
        assert store.acquisitions == initial + 2


async def test_waiters_share_a_failed_key_read_and_recover(database_url: str) -> None:
    await truncate(database_url)
    metrics = Metrics()
    store = PostgresStore(database_url, 1, pool_acquire_timeout_seconds=0.1, metrics=metrics)
    await store.connect()
    async with service(store=store) as api:
        async with store.transaction():
            reads = [asyncio.create_task(api.runtime.ring()) for _ in range(10)]
            await asyncio.sleep(0)
            reads[0].cancel()
            results = await asyncio.gather(*reads, return_exceptions=True)
            assert isinstance(results[0], asyncio.CancelledError)
            assert all(isinstance(error, Unavailable) for error in results[1:])
        assert b'huron_pool_acquire_failures_total{operation="timeout"} 1.0' in metrics.render()
        assert (await api.runtime.ring()).current.kid
