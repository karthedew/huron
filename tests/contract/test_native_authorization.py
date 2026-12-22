"""The private Polaris service and metadata operations share the current Huron grants."""

from dataclasses import replace
from datetime import timedelta

import pytest

from huron.core.lake.bindings.models import NativeTarget
from huron.core.lake.bootstrap import Lake, bootstrap, build_lake
from huron.core.lake.native.authorization import ApprovedNamespace, NativeAuthorization
from huron.core.lake.transaction import UnitOfWork
from huron.core.security.rbac import PLATFORM, Actor, Role, Scope
from tests.support.clock import frozen
from tests.support.lake import PLATFORM_ADMIN, READER, SETTINGS

pytestmark = pytest.mark.contract
CONFIG = replace(SETTINGS, polaris_enabled=True, authorization_mode="oidc_groups", policy="oidc")
ADMIN = replace(PLATFORM_ADMIN, authorization_mode="oidc_groups", policy="oidc")
ROOT = NativeTarget("local", "sky", "north", (), "root")
CHILD = replace(ROOT, namespace=("ob.servations",), identity="child")


def member(*groups: str) -> Actor:
    """An account from the current verified issuer within its group deadline."""
    return replace(
        READER,
        groups=frozenset(groups),
        authorization_mode="oidc_groups",
        policy="oidc",
        group_deadline=frozen().now() + timedelta(seconds=10),
    )


@pytest.fixture
async def lake(binding_store: UnitOfWork) -> Lake:
    clock = frozen()
    await bootstrap(binding_store, clock, CONFIG)
    result = build_lake(binding_store, clock, CONFIG)
    await result.organizations.create(ADMIN, "earth")
    await result.grants.set_organization_role(ADMIN, "earth", Role.READER, ["readers"])
    return result


async def approve(lake: Lake, org: str, catalog: str) -> ApprovedNamespace:
    """Enroll a catalog and a namespace by the reviewed binding tag."""
    await lake.catalogs.create(ADMIN, org, catalog)
    await lake.namespaces.create(ADMIN, catalog, "", "observations", True)
    tag = await lake.bindings.get(ADMIN, catalog)
    root = replace(ROOT, catalog=catalog, identity=f"{catalog}-root")
    await lake.bindings.link(ADMIN, catalog, tag.fingerprint(), root)
    tag = await lake.bindings.get(ADMIN, catalog, "observations")
    child = replace(CHILD, catalog=catalog, identity=f"{catalog}-child")
    link = await lake.bindings.link(ADMIN, catalog, tag.fingerprint(), child, "observations")
    return ApprovedNamespace("local", "sky", catalog, CHILD.namespace, link.fingerprint())


async def test_one_role_covers_discovery_and_reads_until_revoked(
    lake: Lake, binding_store: UnitOfWork
) -> None:
    approved = await approve(lake, "earth", "north")
    auth = NativeAuthorization(binding_store, frozen(), CONFIG)
    actor = member("readers")
    assert await lake.bindings.hierarchy(actor, "north", "observations") == (True, False)
    assert await auth.allows(actor, approved, "read")
    assert not await auth.allows(actor, approved, "write")
    await lake.grants.set_organization_role(ADMIN, "earth", Role.READER, [])
    assert not await auth.allows(actor, approved, "read")


async def test_only_unexpired_group_evidence_under_the_current_policy_can_grant_access(
    lake: Lake, binding_store: UnitOfWork
) -> None:
    clock = frozen()
    approved = await approve(lake, "earth", "north")
    auth = NativeAuthorization(binding_store, clock, CONFIG)
    actor = member("readers")
    for changed in (
        replace(actor, authorization_mode="directory"),
        replace(actor, policy="other"),
        replace(actor, group_deadline=None),
        replace(actor, user_id=None),
    ):
        assert not await auth.allows(changed, approved, "read")
    assert not await NativeAuthorization(
        binding_store, clock, replace(CONFIG, authorization_revision=2)
    ).allows(actor, approved, "read")
    clock.advance(timedelta(seconds=10))
    assert not await auth.allows(actor, approved, "read")


async def test_current_effective_roles_apply_to_each_enabled_scope_only(
    lake: Lake, binding_store: UnitOfWork
) -> None:
    await lake.grants.set_organization_role(ADMIN, "earth", Role.CONTRIBUTOR, ["writers"])
    await lake.grants.set_organization_role(ADMIN, "earth", Role.ORG_ADMIN, ["owners"])
    await lake.organizations.create(ADMIN, "sea")
    first = await approve(lake, "earth", "north")
    await lake.grants.set_catalog_role(ADMIN, "north", Role.CATALOG_ADMIN, ["admins"])
    second = await approve(lake, "earth", "south")
    hidden = await approve(lake, "sea", "ocean")
    auth = NativeAuthorization(binding_store, frozen(), CONFIG)
    for actor, reads, writes in [
        (member(), (), ()),
        (member("readers"), (first, second), ()),
        (member("writers"), (first, second), (first, second)),
        (member("admins"), (first,), (first,)),
        (member("owners"), (first, second), (first, second)),
        (member(*ADMIN.groups), (first, second, hidden), (first, second, hidden)),
    ]:
        for approved in (first, second, hidden):
            assert await auth.allows(actor, approved, "read") == (approved in reads)
            assert await auth.allows(actor, approved, "write") == (approved in writes)


async def test_direct_and_inactive_grants_do_not_preserve_access_after_revocation(
    lake: Lake, binding_store: UnitOfWork
) -> None:
    approved = await approve(lake, "earth", "north")
    actor = member("readers", "writers", "legacy")
    assert actor.user_id
    async with binding_store.transaction() as tx:
        await tx.grants.remember_user(actor.user_id, "https://company", "erin")
        await tx.grants.change_user_role(PLATFORM, Role.PLATFORM_ADMIN, actor.user_id, True)
        earth = await tx.organizations.get_by_name("earth")
        assert earth
        await tx.grants.replace(
            Scope.organization(earth.id), Role.CATALOG_ADMIN, ["legacy"], "test"
        )
    auth = NativeAuthorization(binding_store, frozen(), CONFIG)
    await lake.grants.set_organization_role(ADMIN, "earth", Role.CONTRIBUTOR, ["writers"])
    assert await auth.allows(actor, approved, "write")
    await lake.grants.set_organization_role(ADMIN, "earth", Role.CONTRIBUTOR, [])
    assert await auth.allows(actor, approved, "read")
    assert not await auth.allows(actor, approved, "write")
    await lake.grants.set_organization_role(ADMIN, "earth", Role.READER, [])
    assert not await auth.allows(actor, approved, "read")


async def test_relinking_requires_new_approval_even_with_the_original_target(
    lake: Lake, binding_store: UnitOfWork
) -> None:
    approved = await approve(lake, "earth", "north")
    auth = NativeAuthorization(binding_store, frozen(), CONFIG)
    actor = member("readers")
    for changed in (replace(approved, realm="other"), replace(approved, fingerprint="0" * 64)):
        assert not await auth.allows(actor, changed, "read")
    link = await lake.bindings.get(ADMIN, "north", "observations")
    assert link.target
    after = await lake.bindings.unlink(ADMIN, "north", link.fingerprint(), "observations")
    assert not await auth.allows(actor, approved, "read")
    new = await lake.bindings.link(ADMIN, "north", after.fingerprint(), link.target, "observations")
    assert not await auth.allows(actor, approved, "read")
    assert await auth.allows(actor, replace(approved, fingerprint=new.fingerprint()), "read")


async def test_changed_settings_do_not_grant_access_at_the_old_revision(
    lake: Lake, binding_store: UnitOfWork
) -> None:
    approved = await approve(lake, "earth", "north")
    for settings in (
        replace(CONFIG, platform_admin_group="other"),
        replace(CONFIG, polaris_enabled=False),
    ):
        auth = NativeAuthorization(binding_store, frozen(), settings)
        assert not await auth.allows(member("readers"), approved, "read")


async def test_even_a_current_fingerprint_cannot_approve_an_orphaned_namespace(
    lake: Lake, binding_store: UnitOfWork
) -> None:
    approved = await approve(lake, "earth", "north")
    child = await lake.bindings.get(ADMIN, "north", "observations")
    parent = await lake.bindings.get(ADMIN, "north")
    async with binding_store.transaction() as tx:
        # Simulate an inconsistent imported hierarchy without bypassing the store contract.
        await tx.bindings.save(replace(parent, revision=2, target=None), parent.revision)
    orphan = replace(child, parent_revision=2)
    auth = NativeAuthorization(binding_store, frozen(), CONFIG)
    stale = replace(approved, fingerprint=orphan.fingerprint())
    assert not await auth.allows(member("readers"), stale, "read")
