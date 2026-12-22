"""Durable original targets and duplicate protection through cancellation and recovery."""

import asyncio
from dataclasses import replace
from uuid import UUID

import asyncpg
import pytest
from alembic import command
from sqlalchemy.exc import DBAPIError

from huron.core.lake.bindings.models import Binding, NativeTarget
from huron.core.lake.provision import Intent
from huron.core.lake.transaction import UnitOfWork
from huron.core.metastore.postgres import PostgresStore
from huron.core.security.rbac import Actor
from huron.pkg.errors import Conflict, Invalid, NotFound
from huron.pkg.identifiers import new_id
from tests.support.catalog import tree
from tests.support.clock import START
from tests.support.postgres import alembic_config, migrated_database, with_database

pytestmark = pytest.mark.contract


@pytest.mark.parametrize("mode", ["directory", "internal", "oidc_groups"])
async def test_provision_preserves_the_actor_target_and_receipt(
    binding_store: UnitOfWork, mode: str
) -> None:
    """Only observed state and progress can change after an insert."""
    request = _request()
    actor = replace(
        request.actor,
        authorization_mode=mode,
        group_deadline=START if mode == "oidc_groups" else None,
    )
    request = replace(request, actor=actor)
    namespace = request.binding.namespace_id
    assert namespace
    async with binding_store.transaction() as tx:
        assert await tx.provision.get(request.id) is None
        assert not await tx.provision.outstanding(namespace)
        await tx.provision.insert(request)
    async with binding_store.transaction() as tx:
        assert await tx.provision.get(request.id) == request
        assert await tx.provision.outstanding(namespace)
        assert not await tx.provision.outstanding(new_id())
        other = replace(_request(), id=request.id, state="dispatched")
        await tx.provision.save(other)
    async with binding_store.transaction() as tx:
        assert await tx.provision.get(request.id) == replace(request, state="dispatched")
        assert await tx.provision.outstanding(namespace)
        await tx.provision.save(replace(request, state="blocked", observed="conflict"))
        assert await tx.provision.outstanding(namespace)
        result = replace(request, state="applied", observed="matched")
        await tx.provision.save(result)
    async with binding_store.transaction() as tx:
        assert await tx.provision.get(request.id) == result
        assert not await tx.provision.outstanding(namespace)
    with pytest.raises(Conflict):
        async with binding_store.transaction() as tx:
            await tx.provision.insert(replace(request, id=new_id()))


async def test_only_cancellation_releases_a_requested_name(binding_store: UnitOfWork) -> None:
    """Protect a target even if an older cancelled intent attempts to return."""
    request = _request()
    again = replace(request, id=new_id(), receipt="second")
    async with binding_store.transaction() as tx:
        await tx.provision.insert(request)
    for duplicate in (again, replace(request, name="other")):
        with pytest.raises(Conflict):
            async with binding_store.transaction() as tx:
                await tx.provision.insert(duplicate)
    cancelled = replace(request, state="cancelled", observed="missing")
    async with binding_store.transaction() as tx:
        await tx.provision.save(cancelled)
        assert not await tx.provision.outstanding(request.binding.resource_id)
        await tx.provision.insert(again)
        await tx.provision.insert(replace(request, id=new_id(), kind="namespace"))
        revised = replace(request.binding, revision=request.binding.revision + 1)
        await tx.provision.insert(replace(request, id=new_id(), binding=revised))
    with pytest.raises(Conflict):
        async with binding_store.transaction() as tx:
            await tx.provision.save(request)
    async with binding_store.transaction() as tx:
        assert await tx.provision.get(request.id) == cancelled
        assert await tx.provision.get(again.id) == again


async def test_history_survives_unlink_and_local_deletion(binding_store: UnitOfWork) -> None:
    """Retain final evidence independently of the current namespace and catalog."""
    _, catalog, space = await tree(binding_store)
    request = _request()
    original = replace(request.binding, catalog_id=catalog.id, namespace_id=space.id, revision=1)
    result = replace(request, binding=original, state="applied", observed="matched")
    async with binding_store.transaction() as tx:
        await tx.bindings.save(original, 0)
        await tx.provision.insert(result)
        await tx.bindings.save(replace(original, revision=2, target=None), 1)
        await tx.namespaces.delete(space.id)
        await tx.catalogs.delete(catalog.id)
    async with binding_store.transaction() as tx:
        assert await tx.provision.get(request.id) == result


async def test_invalid_missing_and_rolled_back_requests_leave_no_records(
    binding_store: UnitOfWork,
) -> None:
    """Reject missing identity, invalid names and incomplete evidence in either store."""
    request = _request()
    for invalid in (
        replace(request, binding=replace(request.binding, target=None)),
        replace(request, binding=replace(request.binding, parent_revision=None)),
        replace(request, binding=replace(request.binding, namespace_id=None)),
        replace(request, id=UUID(int=0)),
        replace(request, actor=replace(request.actor, subject="")),
        replace(request, name="\t"),
        replace(request, name="é" * 513),
        replace(request, receipt=" "),
    ):
        with pytest.raises(Invalid):
            async with binding_store.transaction() as tx:
                await tx.provision.insert(invalid)
    with pytest.raises(NotFound):
        async with binding_store.transaction() as tx:
            await tx.provision.save(request)
    with pytest.raises(RuntimeError, match="abort"):
        async with binding_store.transaction() as tx:
            await tx.provision.insert(request)
            raise RuntimeError("abort")
    async with binding_store.transaction() as tx:
        assert await tx.provision.get(request.id) is None


async def test_request_index_arbitrates_concurrent_insertions(uow: PostgresStore) -> None:
    """Concurrent submissions cannot bypass the partial unique index."""
    request = _request()

    async def submit(intent: Intent) -> Intent | None:
        try:
            async with uow.transaction() as tx:
                await tx.provision.insert(intent)
            return intent
        except Conflict:
            return None

    results = await asyncio.gather(submit(request), submit(replace(request, id=new_id())))
    (winner,) = [result for result in results if result]
    async with uow.transaction() as tx:
        assert await tx.provision.get(winner.id) == winner


async def test_postgres_rejects_unusable_provision_evidence(uow: PostgresStore) -> None:
    """Enforce the binding shape and supported operations even outside the adapter."""
    async with uow.transaction() as tx:
        await tx.provision.insert(_request())
    for change in (
        "binding_revision=0",
        "parent_revision=0",
        "kind='delete'",
        "state='lost'",
        "observed='stale'",
        "receipt=' '",
        "name=repeat('é',513)",
        "native_namespace='{}'",
        "actor_groups=array[null]::text[]",
        "authorization_mode='unknown'",
    ):
        with pytest.raises(asyncpg.CheckViolationError):
            async with uow.transaction() as tx:
                await tx.connection.execute("update huron.provision_requests set " + change)


def test_provision_downgrade_refuses_even_cancelled_history(database_url: str) -> None:
    """A clean downgrade works until the first durable request commits."""
    with migrated_database(with_database(database_url, "postgres"), "0010_asset_metadata") as url:
        config = alembic_config(url)
        command.upgrade(config, "0011_provision_requests")
        command.downgrade(config, "0010_asset_metadata")
        command.upgrade(config, "head")
        actor = Actor("member", "A reader", frozenset())
        intent = replace(_request(), actor=actor, state="cancelled")
        asyncio.run(_history(url, intent, write=True))
        with pytest.raises(DBAPIError, match="cannot downgrade recorded provision requests"):
            command.downgrade(config, "0010_asset_metadata")
        asyncio.run(_history(url, intent, write=False))


def test_upgrade_keeps_group_requests_and_receipts_without_inventing_deadlines(
    database_url: str,
) -> None:
    """Unknown expiry remains absent, even on work that must be inspected after restart."""
    revision = "0012_asset_search"
    with migrated_database(with_database(database_url, "postgres"), revision) as url:
        config = alembic_config(url)
        legacy = asyncio.run(_legacy_requests(url))
        command.upgrade(config, "head")
        with pytest.raises(DBAPIError, match="pending group requests"):
            command.downgrade(config, revision)
        for intent in legacy:
            asyncio.run(_history(url, intent, write=False))


def test_downgrade_cannot_drop_recorded_group_evidence(database_url: str) -> None:
    """Keep the original deadline even after dispatch."""
    with migrated_database(with_database(database_url, "postgres")) as url:
        request = _request()
        actor = replace(request.actor, authorization_mode="oidc_groups", group_deadline=START)
        intent = replace(request, actor=actor, state="dispatched")
        asyncio.run(_history(url, intent, write=True))
        with pytest.raises(DBAPIError, match="cannot downgrade provision group evidence"):
            command.downgrade(alembic_config(url), "0012_asset_search")
        asyncio.run(_history(url, intent, write=False))


async def _legacy_requests(url: str) -> list[Intent]:
    db = await asyncpg.connect(url)
    try:
        rows = await db.fetch(
            """insert into huron.provision_requests
               select gen_random_uuid(),gen_random_uuid(),gen_random_uuid(),7,4,
                      'lab','HURON','ice',array['parent'],'1234',
                      'carol','Carol',array['admins'],null,'oidc_groups','groups',
                      'namespace',state,'receipt-'||state,state,'unknown'
               from unnest(array['pending','dispatched','blocked','cancelled']) as state
               returning id, catalog_id, namespace_id, state"""
        )
    finally:
        await db.close()
    target = NativeTarget("lab", "HURON", "ice", ("parent",), "1234")
    actor = Actor("carol", "Carol", frozenset({"admins"}), None, "oidc_groups", "groups")
    return [
        Intent(
            row["id"],
            Binding(row["catalog_id"], row["namespace_id"], 7, target, 4),
            actor,
            "namespace",
            row["state"],
            "receipt-" + row["state"],
            row["state"],
        )
        for row in rows
    ]


async def _history(url: str, intent: Intent, *, write: bool) -> None:
    store = PostgresStore(url, pool_size=1)
    await store.connect()
    try:
        async with store.transaction() as tx:
            if write:
                assert await tx.provision.get(intent.id) is None
                await tx.provision.insert(intent)
            assert await tx.provision.get(intent.id) == intent
    finally:
        await store.close()


def _request() -> Intent:
    target = NativeTarget("pilot", "HURON", "catalog", ("a.b", "c + 1"), "9007199254740995")
    binding = Binding(new_id(), new_id(), 7, target, 4)
    actor = Actor("operator", "Á Name", frozenset({"group", "a,b"}), new_id(), "internal", "v1")
    return Intent(new_id(), binding, actor, "icechunk", "c + 1", "private-receipt")
