"""Pre-index catalogs are copied without changes to versions or metadata."""

import asyncio
from dataclasses import replace

import pytest
from alembic import command

from huron.core.lake.collections.models import Collection
from huron.core.lake.discovery import Discovery, Query
from huron.core.metastore.postgres import PostgresStore
from huron.core.security.rbac import Actor, Role, Scope
from tests.support.catalog import collection, tree
from tests.support.postgres import alembic_config, migrated_database, with_database

pytestmark = pytest.mark.contract


def test_backfill_and_rollback_preserve_every_authoritative_field(database_url: str) -> None:
    with migrated_database(with_database(database_url, "postgres"), "0005_raw_directories") as url:
        record = asyncio.run(_old_catalog(url))
        config = alembic_config(url)
        command.upgrade(config, "head")
        asyncio.run(_verify(url, record, indexed=True))
        command.downgrade(config, "0005_raw_directories")
        asyncio.run(_verify(url, record, indexed=False))


async def _old_catalog(url: str) -> Collection:
    store = PostgresStore(url)
    await store.connect()
    try:
        _, cat, ns = await tree(store)
        record = replace(
            collection(
                cat,
                ns,
                "run",
                metadata={
                    "title": "Straße",
                    "description": "a " * 70000 + "radio source",
                    "keywords": ["δ-ray", 1000],
                    "labels": {"site": "Northern"},
                    "exact": 2**80 + 1,
                },
            ),
            version=9,
        )
        async with store.transaction() as tx:
            await tx.grants.replace(Scope.catalog(cat.id), Role.READER, ["readers"], "admin")
            await tx.collections.insert(record)
        return record
    finally:
        await store.close()


async def _verify(url: str, record: Collection, *, indexed: bool) -> None:
    store = PostgresStore(url)
    await store.connect()
    try:
        async with store.transaction() as tx:
            assert await tx.collections.get(record.id) == record
            if indexed:
                assert await tx.connection.fetchval("select version from huron.search_jobs") == 9
        if indexed:
            search = Discovery(store)
            reader = Actor("reader", "Reader", frozenset({"readers"}))
            for q in ("STRASSE", "radio δ", "SOURCE"):
                result = await search.search(
                    reader, Query("helio", q, labels=(("site", "Northern"),))
                )
                assert [h.id for h in result.items] == [record.id]
    finally:
        await store.close()
