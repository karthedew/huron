"""The same dispatch, replay and authorization behavior on memory and PostgreSQL."""

import asyncio
from dataclasses import replace
from datetime import timedelta
from typing import Literal
from uuid import uuid4

import pytest

from huron.core.lake.bindings.models import NativeTarget
from huron.core.lake.bootstrap import Lake, bootstrap, build_lake
from huron.core.lake.provision import Intent, ProvisionWorker
from huron.core.lake.transaction import UnitOfWork
from huron.core.metastore.postgres import PostgresStore, PostgresTransaction
from huron.core.security.rbac import Role, Scope
from huron.pkg.errors import Conflict, Forbidden, Invalid, NotFound, Unavailable
from tests.support.clock import START, frozen
from tests.support.lake import CATALOG_ADMIN, PLATFORM_ADMIN, SETTINGS, seed_catalog

pytestmark = pytest.mark.contract
CAT = "heliophysics"
PATH = "solar-wind"
ROOT = NativeTarget("test", "HURON", "wind", (), "catalog1")
CHILD = replace(ROOT, namespace=("space.10s",), identity="space1")
PROVISION = replace(SETTINGS, polaris_enabled=True, polaris_provisioning_enabled=True)
GROUPS = replace(
    PROVISION, authorization_revision=2, authorization_mode="oidc_groups", policy="groups"
)
GROUP_ADMIN = replace(
    CATALOG_ADMIN,
    authorization_mode="oidc_groups",
    policy="groups",
    group_deadline=START + timedelta(minutes=1),
)
GROUP_OWNER = replace(
    PLATFORM_ADMIN,
    authorization_mode="oidc_groups",
    policy="groups",
    group_deadline=START + timedelta(minutes=15),
)


class Remote:
    """A restricted service with deterministic interruptions and independent state."""

    def __init__(self) -> None:
        self.allowed = True
        self.calls = []
        self.available = True
        self.record: str | None = None
        self.interrupt = ""
        self.entered = asyncio.Event()
        self.resume = asyncio.Event()
        self.resume.set()

    def approves(self, request: Intent) -> bool:
        return self.allowed

    async def create(self, request: Intent) -> None:
        self.calls.append("create")
        if self.interrupt == "before":
            raise asyncio.CancelledError
        assert self.record is None
        self.record = request.receipt
        if self.interrupt == "outage":
            self.available = False
        if self.interrupt == "after":
            raise asyncio.CancelledError
        if self.interrupt == "timeout":
            raise Unavailable("reply lost")

    async def inspect(self, request: Intent) -> Literal["missing", "conflict", "matched"]:
        self.calls.append("inspect")
        if not self.available:
            raise Unavailable("offline")
        if self.record is None:
            if self.interrupt == "preflight":
                self.entered.set()
                await self.resume.wait()
            return "missing"
        self.entered.set()
        await self.resume.wait()
        if self.interrupt == "recording":
            raise asyncio.CancelledError
        return "matched" if self.record == request.receipt else "conflict"


@pytest.fixture
async def lake(binding_store: UnitOfWork) -> Lake:
    return await _linked_lake(binding_store)


@pytest.fixture
async def request_row(lake: Lake) -> Intent:
    binding = await lake.bindings.get(CATALOG_ADMIN, CAT, PATH)
    return await lake.provision.request(
        CATALOG_ADMIN, CAT, PATH, binding.fingerprint(), "icechunk", "data"
    )


async def test_a_request_dispatches_only_once_and_never_removes_data(
    lake: Lake, binding_store: UnitOfWork, request_row: Intent
) -> None:
    remote = Remote()
    worker = ProvisionWorker(binding_store, frozen(), True, remote)
    request_id = request_row.id
    tag = request_row.binding.fingerprint()
    with pytest.raises(Conflict):
        await lake.bindings.unlink(CATALOG_ADMIN, CAT, tag, PATH)
    with pytest.raises(Conflict):
        await lake.provision.request(CATALOG_ADMIN, CAT, PATH, tag, "icechunk", "data")
    await ProvisionWorker(binding_store, frozen(), False, remote).run(request_id)
    assert not remote.calls
    remote.allowed = False
    await worker.run(request_id)
    assert not remote.calls
    remote.allowed = True
    await asyncio.gather(worker.run(request_id), worker.run(request_id))
    await worker.run(request_id)
    status = await lake.provision.status(CATALOG_ADMIN, CAT, PATH, request_id)
    assert (status.state, status.observed) == ("applied", "matched")
    assert remote.calls.count("create") == 1
    await lake.bindings.unlink(CATALOG_ADMIN, CAT, tag, PATH)
    assert remote.record == request_row.receipt
    with pytest.raises(NotFound):
        await lake.provision.status(CATALOG_ADMIN, CAT, PATH, request_id)
    await worker.run(request_id)
    assert remote.calls.count("create") == 1


@pytest.mark.parametrize("interrupt", ["before", "after", "timeout", "recording"])
async def test_restart_can_only_inspect_an_uncertain_dispatch(
    lake: Lake, binding_store: UnitOfWork, request_row: Intent, interrupt: str
) -> None:
    remote = Remote()
    worker = ProvisionWorker(binding_store, frozen(), True, remote)
    request_id = request_row.id
    remote.interrupt = interrupt
    if interrupt == "timeout":
        await worker.run(request_id)
    else:
        with pytest.raises(asyncio.CancelledError):
            await worker.run(request_id)
    remote.interrupt = ""
    await ProvisionWorker(binding_store, frozen(), True, remote).run(request_id)
    status = await lake.provision.status(CATALOG_ADMIN, CAT, PATH, request_id)
    if interrupt == "before":
        assert (status.state, status.observed) == ("blocked", "missing")
    else:
        assert (status.state, status.observed) == ("applied", "matched")
    assert remote.calls.count("create") == 1


async def test_revoke_before_dispatch_cancels_without_a_call(
    lake: Lake, binding_store: UnitOfWork, request_row: Intent
) -> None:
    remote = Remote()
    await lake.grants.set_catalog_role(PLATFORM_ADMIN, CAT, Role.CATALOG_ADMIN, [])
    await ProvisionWorker(binding_store, frozen(), True, remote).run(request_row.id)
    assert not remote.calls
    status = await lake.provision.status(PLATFORM_ADMIN, CAT, PATH, request_row.id)
    assert status.state == "cancelled"


async def test_revoke_after_success_does_not_disclose_or_repeat_the_result(
    lake: Lake, binding_store: UnitOfWork, request_row: Intent
) -> None:
    remote = Remote()
    remote.resume.clear()
    worker = ProvisionWorker(binding_store, frozen(), True, remote)
    running = asyncio.create_task(worker.run(request_row.id))
    await asyncio.wait_for(remote.entered.wait(), 5)
    try:
        await lake.grants.set_catalog_role(PLATFORM_ADMIN, CAT, Role.CATALOG_ADMIN, [])
    finally:
        remote.resume.set()
    await running
    await worker.run(request_row.id)
    assert remote.calls.count("create") == 1
    with pytest.raises((Forbidden, NotFound)):
        await lake.provision.status(CATALOG_ADMIN, CAT, PATH, request_row.id)
    assert (
        await lake.provision.status(PLATFORM_ADMIN, CAT, PATH, request_row.id)
    ).state == "applied"
    entries = await lake.audit.for_catalog(PLATFORM_ADMIN, CAT)
    events = [e for e in entries.items if e.detail.get("request_id") == str(request_row.id)]
    assert [str(e.action) for e in events] == [
        "provision.applied",
        "provision.dispatch",
        "provision.request",
    ]
    assert request_row.receipt not in str(events)


async def test_retry_after_outage_only_inspects_and_never_adopts_an_existing_child(
    lake: Lake, binding_store: UnitOfWork, request_row: Intent
) -> None:
    remote = Remote()
    remote.interrupt = "outage"
    worker = ProvisionWorker(binding_store, frozen(), True, remote)
    request_id = request_row.id
    tag = request_row.binding.fingerprint()
    await worker.run(request_id)
    blocked = await lake.provision.status(CATALOG_ADMIN, CAT, PATH, request_id)
    assert (blocked.state, blocked.observed) == ("blocked", "unknown")
    discovery = build_lake(binding_store, frozen(), replace(SETTINGS, polaris_enabled=True))
    with pytest.raises(Conflict, match="provisioning is disabled"):
        await discovery.provision.retry(CATALOG_ADMIN, CAT, PATH, tag, request_id)
    assert await discovery.provision.status(CATALOG_ADMIN, CAT, PATH, request_id) == blocked
    with pytest.raises(Conflict):
        await lake.provision.cancel(CATALOG_ADMIN, CAT, PATH, tag, request_id)
    with pytest.raises(Conflict):
        await lake.bindings.unlink(CATALOG_ADMIN, CAT, tag, PATH)
    remote.available = True
    remote.record = "someone else's marker"
    await lake.provision.retry(CATALOG_ADMIN, CAT, PATH, tag, request_id)
    await worker.run(request_id)
    blocked = await lake.provision.status(CATALOG_ADMIN, CAT, PATH, request_id)
    assert (blocked.state, blocked.observed) == ("blocked", "conflict")
    assert remote.calls == ["inspect", "create", "inspect", "inspect"]


async def test_two_workers_observing_one_registration_record_one_completion(
    lake: Lake, binding_store: UnitOfWork, request_row: Intent
) -> None:
    remote = Remote()
    remote.resume.clear()
    worker = ProvisionWorker(binding_store, frozen(), True, remote)
    original = asyncio.create_task(worker.run(request_row.id))
    await asyncio.wait_for(remote.entered.wait(), 5)
    remote.entered.clear()
    recovery = asyncio.create_task(worker.run(request_row.id))
    try:
        await asyncio.wait_for(remote.entered.wait(), 5)
    finally:
        remote.resume.set()
    await asyncio.gather(original, recovery)
    page = await lake.audit.for_catalog(PLATFORM_ADMIN, CAT)
    completed = [e for e in page.items if e.action in {"provision.applied", "provision.reconcile"}]
    assert len(completed) == 1
    assert remote.calls.count("create") == 1


async def test_worker_refuses_a_missing_original_catalog(
    lake: Lake, binding_store: UnitOfWork, request_row: Intent
) -> None:
    remote = Remote()
    absent = replace(request_row.binding, catalog_id=uuid4(), namespace_id=uuid4())
    orphan = replace(request_row, id=uuid4(), binding=absent)
    async with binding_store.transaction() as tx:
        await tx.provision.insert(orphan)
    await ProvisionWorker(binding_store, frozen(), True, remote).run(orphan.id)
    assert remote.calls == []


async def test_recovery_does_not_confirm_a_result_against_a_newer_binding(
    lake: Lake, binding_store: UnitOfWork, request_row: Intent
) -> None:
    remote = Remote()
    remote.resume.clear()
    worker = ProvisionWorker(binding_store, frozen(), True, remote)
    task = asyncio.create_task(worker.run(request_row.id))
    await asyncio.wait_for(remote.entered.wait(), 5)
    try:
        # Simulate an administrative repair outside the API during the remote call.
        old = request_row.binding
        async with binding_store.transaction() as tx:
            await tx.lock_catalog(old.catalog_id)
            await tx.bindings.save(
                replace(old, revision=old.revision + 1, target=None), old.revision
            )
    finally:
        remote.resume.set()
    await task
    async with binding_store.transaction() as tx:
        row = await tx.provision.get(request_row.id)
        assert row and row.state == "blocked" and row.observed == "conflict"
    with pytest.raises(NotFound):
        await lake.provision.status(CATALOG_ADMIN, CAT, PATH, request_row.id)


async def test_a_failure_before_dispatch_keeps_the_request_pending(
    lake: Lake, binding_store: UnitOfWork, request_row: Intent
) -> None:
    remote = Remote()
    remote.available = False
    worker = ProvisionWorker(binding_store, frozen(), True, remote)
    await worker.run(request_row.id)
    assert await lake.provision.status(CATALOG_ADMIN, CAT, PATH, request_row.id) == request_row
    remote.available = True
    await worker.run(request_row.id)
    assert remote.calls == ["inspect", "inspect", "create", "inspect"]
    assert (
        await lake.provision.status(CATALOG_ADMIN, CAT, PATH, request_row.id)
    ).state == "applied"


async def test_revoke_during_the_preliminary_inspection_prevents_creation(
    lake: Lake, binding_store: UnitOfWork, request_row: Intent
) -> None:
    remote = Remote()
    remote.interrupt = "preflight"
    remote.resume.clear()
    worker = ProvisionWorker(binding_store, frozen(), True, remote)
    task = asyncio.create_task(worker.run(request_row.id))
    await asyncio.wait_for(remote.entered.wait(), 5)
    try:
        await lake.grants.set_catalog_role(PLATFORM_ADMIN, CAT, Role.CATALOG_ADMIN, [])
    finally:
        remote.resume.set()
    await task
    assert remote.calls == ["inspect"]
    assert (
        await lake.provision.status(PLATFORM_ADMIN, CAT, PATH, request_row.id)
    ).state == "cancelled"


async def test_a_first_inspection_cannot_adopt_existing_data(
    lake: Lake, binding_store: UnitOfWork, request_row: Intent
) -> None:
    remote = Remote()
    remote.record = request_row.receipt
    worker = ProvisionWorker(binding_store, frozen(), True, remote)
    await worker.run(request_row.id)
    assert remote.calls == ["inspect"]
    assert (
        await lake.provision.status(CATALOG_ADMIN, CAT, PATH, request_row.id)
    ).observed == "conflict"

    with pytest.raises(Conflict):
        await lake.provision.retry(
            CATALOG_ADMIN, CAT, PATH, request_row.binding.fingerprint(), request_row.id
        )
    await worker.run(request_row.id)
    assert remote.calls == ["inspect"]


async def test_changed_binding_prevents_recovery_from_contacting_the_old_service(
    lake: Lake, binding_store: UnitOfWork, request_row: Intent
) -> None:
    remote = Remote()
    remote.interrupt = "after"
    worker = ProvisionWorker(binding_store, frozen(), True, remote)
    with pytest.raises(asyncio.CancelledError):
        await worker.run(request_row.id)
    original = request_row.binding
    async with binding_store.transaction() as tx:
        await tx.lock_catalog(original.catalog_id)
        await tx.bindings.save(
            replace(original, revision=original.revision + 1, target=None), original.revision
        )
    await worker.run(request_row.id)
    assert remote.calls == ["inspect", "create"]
    async with binding_store.transaction() as tx:
        row = await tx.provision.get(request_row.id)
        assert row and (row.state, row.observed) == ("blocked", "conflict")


async def test_request_rejects_a_parent_that_cannot_be_addressed_safely(
    lake: Lake,
) -> None:
    binding = await lake.bindings.get(CATALOG_ADMIN, CAT, PATH)
    removed = await lake.bindings.unlink(CATALOG_ADMIN, CAT, binding.fingerprint(), PATH)
    unsafe = await lake.bindings.link(
        CATALOG_ADMIN, CAT, removed.fingerprint(), replace(CHILD, namespace=("..",)), PATH
    )
    with pytest.raises(Invalid):
        await lake.provision.request(
            CATALOG_ADMIN, CAT, PATH, unsafe.fingerprint(), "namespace", "safe"
        )


async def test_preliminary_read_cannot_authorize_replay_after_another_dispatch(
    lake: Lake, binding_store: UnitOfWork, request_row: Intent
) -> None:
    delayed = Remote()
    delayed.interrupt = "preflight"
    delayed.resume.clear()
    task = asyncio.create_task(
        ProvisionWorker(binding_store, frozen(), True, delayed).run(request_row.id)
    )
    await asyncio.wait_for(delayed.entered.wait(), 5)
    other = Remote()
    other.interrupt = "after"
    try:
        with pytest.raises(asyncio.CancelledError):
            await ProvisionWorker(binding_store, frozen(), True, other).run(request_row.id)
    finally:
        delayed.resume.set()
    await task
    assert delayed.calls == ["inspect"]
    assert other.calls == ["inspect", "create"]


async def test_a_waiting_worker_cannot_block_revocation_by_the_catalog_owner(
    uow: PostgresStore,
) -> None:
    """An owner who holds the catalog lock can withdraw access before dispatch."""
    clock = frozen()
    app = await _linked_lake(uow)
    binding = await app.bindings.get(CATALOG_ADMIN, CAT, PATH)
    request = await app.provision.request(
        CATALOG_ADMIN, CAT, PATH, binding.fingerprint(), "icechunk", "cube"
    )
    remote = Remote()
    worker = ProvisionWorker(uow, clock, True, remote)
    scope = Scope.catalog(binding.catalog_id)
    async with asyncio.timeout(10), asyncio.TaskGroup() as tasks, uow.transaction() as tx:
        await tx.lock_catalog(binding.catalog_id)
        tasks.create_task(worker.run(request.id))
        await _wait_for_lock(tx)
        await tx.lock_authority(scope, exclusive=True)
        await tx.grants.delete_scope(scope)
    assert not remote.calls
    assert (await app.provision.status(PLATFORM_ADMIN, CAT, PATH, request.id)).state == "cancelled"


async def test_request_history_is_specific_to_the_original_link(
    lake: Lake, request_row: Intent
) -> None:
    tag = request_row.binding.fingerprint()
    await lake.provision.cancel(CATALOG_ADMIN, CAT, PATH, tag, request_row.id)
    first = await lake.provision.listing(CATALOG_ADMIN, CAT, PATH, 1, None)
    assert list(first.items) == [replace(request_row, state="cancelled")]
    removed = await lake.bindings.unlink(CATALOG_ADMIN, CAT, tag, PATH)
    await lake.bindings.link(CATALOG_ADMIN, CAT, removed.fingerprint(), CHILD, PATH)
    assert not (await lake.provision.listing(CATALOG_ADMIN, CAT, PATH, 1, None)).items


async def test_group_evidence_can_expire_during_inspection_with_unchanged_grants(
    lake: Lake, binding_store: UnitOfWork
) -> None:
    """At the group deadline, cancel the pending request before committing any dispatch."""
    clock = frozen()
    request = await _group_request(lake, binding_store)
    remote = Remote()
    remote.interrupt = "preflight"
    remote.resume.clear()
    worker = ProvisionWorker(binding_store, clock, True, remote)
    task = asyncio.create_task(worker.run(request.id))
    try:
        await asyncio.wait_for(remote.entered.wait(), 5)
        clock.advance(timedelta(minutes=1))
    finally:
        remote.resume.set()
    await task
    assert remote.calls == ["inspect"]
    status = await lake.provision.status(GROUP_OWNER, CAT, PATH, request.id)
    assert status == replace(request, state="cancelled")
    page = await lake.audit.for_catalog(GROUP_OWNER, CAT)
    events = [e for e in page.items if e.detail.get("request_id") == str(request.id)]
    assert [e.action for e in events] == ["provision.cancel", "provision.request"]


@pytest.mark.parametrize("reason", ["missing", "expired", "policy", "revocation"])
async def test_pending_group_request_requires_current_authority_before_inspection(
    lake: Lake, binding_store: UnitOfWork, reason: str
) -> None:
    """Neither a restart nor a new policy can renew the original evidence."""
    clock = frozen()
    request = await _group_request(lake, binding_store, missing=reason == "missing")
    remote = Remote()
    owner = GROUP_OWNER
    if reason == "expired":
        remote.available = False
        await ProvisionWorker(binding_store, clock, True, remote).run(request.id)
        assert remote.calls == ["inspect"]
        remote = Remote()
        clock.advance(timedelta(minutes=1))
    elif reason == "policy":
        await bootstrap(
            binding_store, clock, replace(GROUPS, authorization_revision=3, policy="revised")
        )
        owner = replace(owner, policy="revised")
    elif reason == "revocation":
        await lake.grants.set_catalog_role(owner, CAT, Role.CATALOG_ADMIN, [])
    await ProvisionWorker(binding_store, clock, True, remote).run(request.id)
    assert remote.calls == []
    status = await lake.provision.status(owner, CAT, PATH, request.id)
    assert status == replace(request, state="cancelled")
    tag = request.binding.fingerprint()
    with pytest.raises(Conflict):
        await lake.provision.retry(owner, CAT, PATH, tag, request.id)
    fresh = await lake.provision.request(owner, CAT, PATH, tag, request.kind, request.name)
    assert fresh.id != request.id and fresh.receipt != request.receipt


@pytest.mark.parametrize("wait", ["catalog", "request", "audit"])
async def test_worker_rechecks_group_expiry_after_the_dispatch_lock_wait(
    uow: PostgresStore,
    wait: str,
) -> None:
    """Hold the worker at each dispatch write until its original evidence expires."""
    lake = await _linked_lake(uow)
    request = await _group_request(lake, uow)
    clock = frozen()
    remote = Remote()
    remote.interrupt = "preflight"
    remote.resume.clear()
    worker = ProvisionWorker(uow, clock, True, remote)
    async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
        tasks.create_task(worker.run(request.id))
        await remote.entered.wait()
        async with uow.transaction() as tx:
            if wait == "catalog":
                await tx.lock_catalog(request.binding.catalog_id)
            elif wait == "request":
                await tx.connection.execute(
                    "select id from huron.provision_requests where id = $1 for update", request.id
                )
            else:
                await tx.connection.execute("lock table huron.audit in share mode")
            remote.resume.set()
            await _wait_for_lock(tx)
            clock.advance(timedelta(minutes=1))
    assert remote.calls == ["inspect"]
    status = await lake.provision.status(GROUP_OWNER, CAT, PATH, request.id)
    assert status == replace(request, state="cancelled")
    page = await lake.audit.for_catalog(GROUP_OWNER, CAT)
    events = [e for e in page.items if e.detail.get("request_id") == str(request.id)]
    assert [e.action for e in events] == ["provision.cancel", "provision.request"]


async def test_late_expiry_cannot_cancel_another_workers_committed_dispatch(
    uow: PostgresStore,
) -> None:
    """A worker with a slower clock wins the catalog lock immediately after rollback."""
    lake = await _linked_lake(uow)
    request = await _group_request(lake, uow)
    first, other = Remote(), Remote()
    first_clock, other_clock = frozen(), frozen()
    for remote in (first, other):
        remote.interrupt = "preflight"
        remote.resume.clear()
    async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
        tasks.create_task(ProvisionWorker(uow, first_clock, True, first).run(request.id))
        tasks.create_task(ProvisionWorker(uow, other_clock, True, other).run(request.id))
        await asyncio.gather(first.entered.wait(), other.entered.wait())
        async with uow.transaction() as tx:
            await tx.connection.execute("lock table huron.audit in share mode")
            first.resume.set()
            first_pid = await _wait_for_lock(tx)
            other.interrupt = "outage"
            other.resume.set()
            await _wait_for_lock(tx, first_pid)
            first_clock.advance(timedelta(seconds=60))
            other_clock.advance(timedelta(seconds=59))
    assert first.calls == ["inspect"]
    assert other.record == request.receipt
    status = await lake.provision.status(GROUP_OWNER, CAT, PATH, request.id)
    assert status == replace(request, state="blocked")
    page = await lake.audit.for_catalog(GROUP_OWNER, CAT)
    events = [e for e in page.items if e.detail.get("request_id") == str(request.id)]
    assert [e.action for e in events] == [
        "provision.blocked",
        "provision.dispatch",
        "provision.request",
    ]


@pytest.mark.parametrize("interrupt", ["after", "outage"])
async def test_only_receipt_inspection_survives_group_expiry_and_revocation_after_dispatch(
    lake: Lake, binding_store: UnitOfWork, interrupt: str
) -> None:
    """Recover a dispatched or blocked registration without a second create or a new deadline."""
    request = await _group_request(lake, binding_store)
    clock = frozen()
    clock.advance(timedelta(seconds=59))
    remote = Remote()
    remote.interrupt = interrupt
    worker = ProvisionWorker(binding_store, clock, True, remote)
    if interrupt == "after":
        with pytest.raises(asyncio.CancelledError):
            await worker.run(request.id)
    else:
        await worker.run(request.id)
        assert (await lake.provision.status(GROUP_OWNER, CAT, PATH, request.id)).state == "blocked"
    assert remote.record == request.receipt
    clock.advance(timedelta(seconds=2))
    await lake.grants.set_catalog_role(GROUP_OWNER, CAT, Role.CATALOG_ADMIN, [])
    if interrupt == "outage":
        await lake.provision.retry(
            GROUP_OWNER, CAT, PATH, request.binding.fingerprint(), request.id
        )
    remote.available = True
    await ProvisionWorker(binding_store, clock, True, remote).run(request.id)
    assert remote.calls.count("create") == 1
    status = await lake.provision.status(GROUP_OWNER, CAT, PATH, request.id)
    assert status == replace(request, state="applied", observed="matched")
    with pytest.raises((Forbidden, NotFound)):
        await lake.provision.status(GROUP_ADMIN, CAT, PATH, request.id)


async def test_internal_account_grants_do_not_require_group_evidence(
    lake: Lake, binding_store: UnitOfWork
) -> None:
    """Keep direct account authorization independent of group expiry."""
    settings = replace(
        PROVISION,
        authorization_revision=2,
        authorization_mode="internal",
        platform_admin_group="",
        platform_admin_user_id=PLATFORM_ADMIN.user_id,
        policy="accounts",
    )
    clock = frozen()
    await bootstrap(binding_store, clock, settings)
    admin = replace(PLATFORM_ADMIN, authorization_mode="internal", policy="accounts")
    tag = (await lake.bindings.get(admin, CAT, PATH)).fingerprint()
    request = await lake.provision.request(admin, CAT, PATH, tag, "icechunk", "data")
    clock.advance(timedelta(days=1))
    remote = Remote()
    await ProvisionWorker(binding_store, clock, True, remote).run(request.id)
    assert remote.record == request.receipt
    assert (await lake.provision.status(admin, CAT, PATH, request.id)).state == "applied"


async def _wait_for_lock(tx: PostgresTransaction, blocker: int | None = None) -> int:
    while True:
        pid = await tx.connection.fetchval(
            "select pid from pg_locks where not granted"
            " and coalesce($1::integer, pg_backend_pid())=any(pg_blocking_pids(pid)) limit 1",
            blocker,
        )
        if pid:
            return int(pid)


async def _linked_lake(store: UnitOfWork) -> Lake:
    clock = frozen()
    await bootstrap(store, clock, PROVISION)
    lake = build_lake(store, clock, PROVISION)
    await seed_catalog(lake, store)
    for path, target in ((None, ROOT), (PATH, CHILD)):
        before = await lake.bindings.get(CATALOG_ADMIN, CAT, path)
        await lake.bindings.link(CATALOG_ADMIN, CAT, before.fingerprint(), target, path)
    return lake


async def _group_request(lake: Lake, store: UnitOfWork, *, missing: bool = False) -> Intent:
    await bootstrap(store, frozen(), GROUPS)
    actor = replace(GROUP_ADMIN, group_deadline=None) if missing else GROUP_ADMIN
    tag = (await lake.bindings.get(actor, CAT, PATH)).fingerprint()
    return await lake.provision.request(actor, CAT, PATH, tag, "namespace", "trial")
