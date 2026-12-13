"""Exercise a separate PostgreSQL owner connection, fencing and restart."""

import asyncio
import os
import stat
from contextlib import suppress
from pathlib import Path

import pytest

from huron.applications.api.runtime import build_runtime
from huron.applications.storage.owner import run_owner
from tests.support.api import settings
from tests.support.lake import PLATFORM_ADMIN
from tests.support.postgres import truncate
from tests.support.volume import profile, temporary_volume

pytestmark = pytest.mark.integration


@pytest.mark.skipif(
    os.geteuid() == 0 or os.getegid() == 0, reason="owner tests require non-root identities"
)
async def test_owner_holds_the_volume_lock_and_recovers_pending_work(
    database_url: str, tmp_path: Path
) -> None:
    await truncate(database_url)
    raw = profile(tmp_path)
    volume = temporary_volume(raw)
    config = settings(store="postgres", database_url=database_url, raw_profiles={"demo": raw})
    runtime = await build_runtime(config)
    try:
        lake = runtime.lake
        org = (await lake.organizations.create(PLATFORM_ADMIN, "alpha")).organization
        await lake.storage.bind(PLATFORM_ADMIN, "alpha", org.id, "demo")
        task = asyncio.create_task(run_owner(database_url, raw.identity("demo"), volume))
        try:
            async with asyncio.timeout(15):
                while (await lake.storage.status(PLATFORM_ADMIN, org.id)).state == "pending":
                    if task.done():
                        await task
                    await asyncio.sleep(0.05)
            status = await lake.storage.status(PLATFORM_ADMIN, org.id)
            assert status.state == "ready"
            assert stat.S_IMODE((tmp_path / "alpha").stat().st_mode) == 0o2750
            async with asyncio.timeout(10):
                with pytest.raises(BlockingIOError):
                    await run_owner(database_url, raw.identity("demo"), volume)
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
    finally:
        await runtime.close()
    restarted = await build_runtime(config)
    try:
        assert await restarted.lake.storage.status(PLATFORM_ADMIN, org.id) == status
    finally:
        await restarted.close()
