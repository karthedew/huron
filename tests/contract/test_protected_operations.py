"""Order privileged administration and file audit events against revocation."""

import asyncio

import pytest

from huron.core.lake.bootstrap import Lake, bootstrap, build_lake
from huron.core.lake.errors import VersionConflict
from huron.core.metastore.postgres import PostgresStore, PostgresTransaction
from huron.core.security.rbac import PLATFORM
from huron.pkg.errors import Forbidden
from tests.support.clock import frozen
from tests.support.lake import PLATFORM_ADMIN, SETTINGS

pytestmark = pytest.mark.contract


@pytest.fixture
async def lake(uow: PostgresStore) -> Lake:
    """Start a lake on a fresh database."""
    clock = frozen()
    await bootstrap(uow, clock, SETTINGS)
    return build_lake(uow, clock, SETTINGS)


@pytest.mark.parametrize("operation", ["rotation", "publish"])
async def test_revocation_prevents_platform_changes(
    lake: Lake, uow: PostgresStore, operation: str
) -> None:
    """A waiting administrator cannot retire or issue keys after losing the role."""
    async with uow.transaction() as tx:
        keys = await tx.keys.list_keys()
        await tx.lock_authority(PLATFORM, exclusive=True)
        await tx.grants.delete_scope(PLATFORM)
        pending: asyncio.Task[object]
        if operation == "rotation":
            pending = asyncio.create_task(lake.keys.rotate(PLATFORM_ADMIN))
        else:
            pending = asyncio.create_task(
                lake.schemas.publish(
                    PLATFORM_ADMIN, None, "huron-base", None, {}, expected_version=1
                )
            )
        await _wait_for_block(tx, pending)
    with pytest.raises(Forbidden):
        await pending
    async with uow.transaction() as tx:
        assert await tx.keys.list_keys() == keys
        assert await tx.connection.fetchval("select count(*) from huron.audit") == 0


async def test_two_platform_publishers_cannot_claim_the_same_version(
    lake: Lake, uow: PostgresStore
) -> None:
    async with asyncio.timeout(10), uow.transaction() as tx:
        await tx.connection.execute("lock table huron.schemas in share mode")
        pending = [
            asyncio.create_task(
                lake.schemas.publish(
                    PLATFORM_ADMIN, None, "huron-base", None, {"type": "object"}, expected_version=1
                )
            )
            for _ in range(2)
        ]
        while (
            await tx.connection.fetchval(
                "select count(*) from pg_locks where not granted"
                " and pg_backend_pid()=any(pg_blocking_pids(pid))"
            )
            != 2
        ):
            pass
    results = await asyncio.gather(*pending, return_exceptions=True)
    assert sum(isinstance(result, VersionConflict) for result in results) == 1
    assert sum(not isinstance(result, Exception) for result in results) == 1


async def _wait_for_block(tx: PostgresTransaction, pending: asyncio.Task[object]) -> None:
    """Wait until PostgreSQL reports a blocked transaction or the operation returns."""
    async with asyncio.timeout(5):
        while not pending.done():
            if await tx.connection.fetchval(
                "select exists(select from pg_locks where not granted"
                " and pg_backend_pid() = any(pg_blocking_pids(pid)))"
            ):
                return
