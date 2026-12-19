"""A multi-collection schema change must not deadlock with the index worker."""

import asyncio
from dataclasses import replace
from uuid import UUID

import pytest

from huron.core.lake.collections.models import State
from huron.core.metastore.postgres import PostgresStore
from huron.core.metastore.search.jobs import IndexQueue
from tests.support.catalog import collection, tree

pytestmark = pytest.mark.contract


@pytest.mark.parametrize("operation", ["repair", "complete", "rebuild", "reindex"])
async def test_worker_and_schema_recomputation_keep_both_new_revisions(
    uow: PostgresStore, operation: str
) -> None:
    """Schema checks visit a then b. The worker's first batch starts at b."""
    _, catalog, ns = await tree(uow)
    first = replace(collection(catalog, ns, "a"), id=UUID(int=2))
    second = replace(collection(catalog, ns, "b"), id=UUID(int=1))
    async with uow.transaction() as setup:
        await setup.collections.insert(first)
        await setup.collections.insert(second)
        db = setup.connection
        if operation == "repair":
            await db.execute(
                "update huron.search_documents set title='stale' where id=$1", second.id
            )
        await db.execute("update huron.search_jobs set next_attempt=null where id=$1", first.id)
        job = await IndexQueue(db).claim()
        assert job and job.id == second.id

    pid: asyncio.Future[int] = asyncio.get_running_loop().create_future()

    async def work() -> None:
        async with uow.transaction() as worker:
            pid.set_result(await worker.connection.fetchval("select pg_backend_pid()"))
            queue = IndexQueue(worker.connection)
            if operation == "repair":
                await queue.repair()
            elif operation == "rebuild":
                await queue.rebuild(1)
            elif operation == "reindex":
                await queue.reindex(1)
            else:
                assert job
                await queue.complete(job, "test", (0.0, 1.0))

    async with asyncio.timeout(15), asyncio.TaskGroup() as tasks, uow.transaction() as writer:
        await writer.lock_catalog(catalog.id)
        await writer.collections.update(replace(first, state=State.INCOMPLETE, version=2))
        task = tasks.create_task(work())
        # Resume the writer only once the worker waits for it or skips the busy row.
        worker_pid = await pid
        while not task.done() and not await writer.connection.fetchval(
            "select pg_backend_pid()=any(pg_blocking_pids($1))", worker_pid
        ):
            await asyncio.sleep(0.01)
        await writer.collections.update(replace(second, state=State.INCOMPLETE, version=2))

    async with uow.transaction() as check:
        rows = await check.connection.fetch(
            "select id,source_revision from huron.collection_search where state='incomplete'"
        )
        assert {r["id"]: r["source_revision"] for r in rows} == {first.id: 2, second.id: 2}
        assert not await check.connection.fetch(
            "select id from huron.search_jobs where version<>2 or embedding is not null"
        )
