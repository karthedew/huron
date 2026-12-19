"""Storage bindings, operation visibility and concurrent directory changes."""

import asyncio
import threading
import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import replace

import pytest

from huron.core.lake.audit import Action
from huron.core.lake.storage.models import Backends, Directory, Profile
from huron.core.lake.storage.operations import Provisioner, Storage
from huron.core.metastore.storage.store import MemoryDirectories
from huron.core.metastore.store import MemoryStore, MemoryTransaction
from huron.pkg.errors import Conflict, NotFound
from tests.support.lake import PLATFORM_ADMIN, SETTINGS, STRANGER, World, make_world

PROFILE = Profile("solar", "volume-one", "helio-contributors")
OTHER = Profile("lunar", "volume-two", "lunar-contributors")


def test_reservations_require_the_original_profile_and_an_enabled_filesystem() -> None:
    org = uuid.uuid4()
    root = Directory(org, org, None, "organization", PROFILE.name, PROFILE.signature, "helio")
    configured = Backends((OTHER, PROFILE), polaris=True)
    assert configured.profile(root) == PROFILE
    for changed in (replace(root, profile="unknown"), replace(root, signature="other-volume")):
        with pytest.raises(Conflict, match="operator review"):
            configured.profile(changed)
    with pytest.raises(Conflict, match="disabled"):
        replace(configured, filesystem=False).profile(root)
    with pytest.raises(Conflict, match="operator review"):
        Backends().profile(root)


async def test_repeating_a_binding_keeps_the_original_directory_and_audit(world: World) -> None:
    storage, row = await _bind(world)
    assert await storage.bind(PLATFORM_ADMIN, "helio", row.id, PROFILE.name) == row
    with pytest.raises(Conflict, match="already has a binding"):
        await storage.bind(PLATFORM_ADMIN, "helio", row.id, OTHER.name)
    assert await storage.status(PLATFORM_ADMIN, row.id) == row
    assert [e.action for e in world.store.state.audit].count(Action.STORAGE_BIND) == 1


async def test_an_organization_with_catalogs_cannot_bind_storage(seeded: World) -> None:
    storage = Storage(seeded.store, seeded.clock, Backends((PROFILE,)))
    org = (await seeded.lake.organizations.get(PLATFORM_ADMIN, "helio")).organization
    with pytest.raises(Conflict, match="empty organization"):
        await storage.bind(PLATFORM_ADMIN, org.name, org.id, PROFILE.name)
    assert not seeded.store.state.directories
    assert all(e.action != Action.STORAGE_BIND for e in seeded.store.state.audit)


@pytest.mark.parametrize("retry", [False, True])
async def test_hidden_catalog_operations_look_like_missing_operations(retry: bool) -> None:
    world = await make_world(replace(SETTINGS, profiles=(PROFILE,)))
    storage, row = await _bind(world)
    async with world.store.transaction() as tx:
        await tx.directories.update(replace(row, state="ready", inode=11))
    catalog = (await world.lake.catalogs.create(PLATFORM_ADMIN, "helio", "sun")).catalog
    with pytest.raises(NotFound) as missing:
        await storage.status(STRANGER, uuid.uuid4(), retry=retry)
    with pytest.raises(NotFound) as hidden:
        await storage.status(STRANGER, catalog.id, retry=retry)
    assert hidden.value.message == missing.value.message
    assert hidden.value.context == missing.value.context
    assert (await storage.status(PLATFORM_ADMIN, catalog.id)).state == "pending"
    assert all(e.action != Action.STORAGE_RETRY for e in world.store.state.audit)


async def test_a_late_provisioner_preserves_the_outcome_that_committed_first(world: World) -> None:
    storage, row = await _bind(world)
    owner = _WaitingOwner()
    worker = Provisioner(world.store, world.clock, PROFILE, owner)
    winner = replace(row, state="blocked")
    task = asyncio.create_task(worker.step())
    try:
        assert await asyncio.to_thread(owner.started.wait, 5)
        async with world.store.transaction() as tx:
            await tx.directories.update(winner)
    finally:
        owner.resume.set()
    with pytest.raises(Conflict, match="changed during provisioning"):
        await task
    assert await storage.status(PLATFORM_ADMIN, row.id) == winner
    assert all(e.action != Action.STORAGE_PREPARE for e in world.store.state.audit)


async def test_a_retry_cannot_replace_the_outcome_that_won_the_lock(world: World) -> None:
    _, row = await _bind(world)
    winner = replace(row, state="ready", inode=21)
    async with world.store.transaction() as tx:
        await tx.directories.update(winner)
    store = _RetryStore(world.store.state)
    stale = Storage(store, world.clock, Backends((PROFILE,)))
    with pytest.raises(Conflict, match="operation changed"):
        await stale.status(PLATFORM_ADMIN, row.id, retry=True)
    with pytest.raises(NotFound, match="directory operation not found"):
        await stale.status(STRANGER, row.id, retry=True)
    assert store.state.directories[row.id] == winner
    assert all(e.action != Action.STORAGE_RETRY for e in store.state.audit)


async def _bind(world: World) -> tuple[Storage, Directory]:
    storage = Storage(world.store, world.clock, Backends((PROFILE, OTHER)))
    org = (await world.lake.organizations.create(PLATFORM_ADMIN, "helio")).organization
    return storage, await storage.bind(PLATFORM_ADMIN, org.name, org.id, PROFILE.name)


class _WaitingOwner:
    def __init__(self) -> None:
        self.started = threading.Event()
        self.resume = threading.Event()

    def prepare(self, directory: Directory) -> int:
        """Wait until another transaction records its outcome."""
        self.started.set()
        assert self.resume.wait(5)
        return 17


class _RetryStore(MemoryStore):
    @asynccontextmanager
    async def transaction(self, *, snapshot: bool = False) -> AsyncGenerator[MemoryTransaction]:
        """Simulate a second retry between the initial read and the locked read."""
        async with super().transaction(snapshot=snapshot) as tx:
            tx.directories = _RetryDirectories(tx.state)
            yield tx


class _RetryDirectories(MemoryDirectories):
    async def get(self, resource: uuid.UUID, *, lock: bool = False) -> Directory | None:
        """Only the earlier read sees the blocked operation."""
        row = await super().get(resource, lock=lock)
        return replace(row, state="blocked", inode=None) if row and not lock else row
