"""The store contract against the in-memory store."""

import pytest

from huron.core.metastore.store import MemoryStore
from tests.contract.suite import *  # noqa: F403


@pytest.fixture
def uow() -> MemoryStore:
    """An empty in-memory store."""
    return MemoryStore()


async def test_closing_the_memory_store_is_harmless(uow: MemoryStore) -> None:
    await uow.close()


async def test_snapshot_changes_do_not_reach_the_next_transaction(uow: MemoryStore) -> None:
    from tests.support.catalog import organization

    org = organization()
    async with uow.transaction(snapshot=True) as tx:
        await tx.organizations.insert(org)
    async with uow.transaction() as tx:
        assert await tx.organizations.get(org.id) is None
