"""Exercise a separate PostgreSQL owner connection, fencing and restart."""

import asyncio
import os
import stat
from contextlib import suppress
from dataclasses import replace
from pathlib import Path

import pytest

from huron.applications.api.runtime import build_runtime
from huron.applications.storage.owner import DirectoryOwner, run_owner
from huron.core.lake.storage.operations import Provisioner
from huron.pkg.errors import Conflict, NotFound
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


@pytest.mark.skipif(
    os.geteuid() == 0 or os.getegid() == 0, reason="owner tests require non-root identities"
)
async def test_disabling_the_filesystem_preserves_pending_work_and_skips_polaris_catalogs(
    database_url: str, tmp_path: Path
) -> None:
    """Resume the original directory request only after restoring the correct volume."""
    await truncate(database_url)
    database = {"store": "postgres", "database_url": database_url}
    raw = profile(tmp_path)
    initial = await build_runtime(settings(**database, raw_profiles={"demo": raw}))
    try:
        org = (await initial.lake.organizations.create(PLATFORM_ADMIN, "alpha")).organization
        pending = await initial.lake.storage.bind(PLATFORM_ADMIN, "alpha", org.id, "demo")
        assert pending.state == "pending"
    finally:
        await initial.close()

    disabled = settings(**database, filesystem_enabled=False, polaris_enabled=True)
    offline = await build_runtime(disabled)
    try:
        catalog = await offline.lake.catalogs.create(
            PLATFORM_ADMIN, "alpha", "remote", backend="polaris"
        )
        assert not catalog.storage
        assert not (tmp_path / "alpha").exists()
    finally:
        await offline.close()

    wrong = raw.model_copy(update={"filesystem": "replacement"})
    with pytest.raises(Conflict, match="profile"):
        await build_runtime(
            settings(**database, raw_profiles={"demo": wrong}, polaris_enabled=True)
        )

    enabled = settings(**database, raw_profiles={"demo": raw}, polaris_enabled=True)
    restored = await build_runtime(enabled)
    try:
        lake = restored.lake
        assert await lake.storage.status(PLATFORM_ADMIN, org.id) == pending
        assert await lake.catalogs.get(PLATFORM_ADMIN, "remote") == catalog
        with pytest.raises(NotFound):
            await lake.storage.status(PLATFORM_ADMIN, catalog.catalog.id)
        volume = temporary_volume(raw)
        with volume.open(reader=False) as root:
            owner = DirectoryOwner(root, volume)
            worker = Provisioner(restored.store, restored.clock, raw.identity("demo"), owner)
            prepared = await worker.step()
            assert prepared == replace(
                pending, state="ready", inode=(tmp_path / "alpha").stat().st_ino
            )
            assert await worker.step() is None
        assert await lake.storage.status(PLATFORM_ADMIN, org.id) == prepared
        assert not (tmp_path / "alpha" / "remote").exists()
    finally:
        await restored.close()

    offline = await build_runtime(disabled)
    try:
        with pytest.raises(Conflict):
            await offline.lake.catalogs.create(PLATFORM_ADMIN, "alpha", "inherited")
        with pytest.raises(NotFound):
            await offline.lake.catalogs.get(PLATFORM_ADMIN, "inherited")
    finally:
        await offline.close()
