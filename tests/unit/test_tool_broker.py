"""Only a direct account grant and the original namespace link can release a lease."""

from dataclasses import replace
from uuid import uuid4

import httpx
import pytest

from huron.applications.polaris.broker import ToolBroker
from huron.core.lake.access import GrantGuard, ToolGrant
from huron.core.lake.bindings.models import NativeTarget
from huron.core.security.rbac import Role, Scope
from huron.pkg.errors import Forbidden
from tests.support.lake import CATALOG_ADMIN, CONTRIBUTOR, SETTINGS, World, make_world, seed

CAT = "heliophysics"
PATH = "solar-wind"
TARGET = NativeTarget("test", "HURON", "data", (), "root")
CHILD = replace(TARGET, namespace=("observations",), identity="ns1")


@pytest.fixture
async def approved() -> tuple[World, ToolGrant]:
    world = await make_world(replace(SETTINGS, polaris_enabled=True))
    await seed(world)
    links = world.lake.bindings
    for path, target in [(None, TARGET), (PATH, CHILD)]:
        before = await links.get(CATALOG_ADMIN, CAT, path)
        binding = await links.link(CATALOG_ADMIN, CAT, before.fingerprint(), target, path)
    assert CONTRIBUTOR.user_id
    grant = ToolGrant(
        CONTRIBUTOR.user_id, binding, "icechunk", "wind", "read", "wind-reader", "s3://lake/obs/"
    )
    return world, grant


async def test_the_tool_needs_a_direct_current_account_grant(
    approved: tuple[World, ToolGrant],
) -> None:
    world, grant = approved
    scope = Scope.catalog(grant.binding.catalog_id)
    check = GrantGuard(world.store, CONTRIBUTOR, grant)
    with pytest.raises(Forbidden):
        await check()
    async with world.store.transaction() as tx:
        await tx.grants.change_user_role(scope, Role.READER, grant.user_id, True)
    await check()
    for user in [
        CATALOG_ADMIN,
        replace(CONTRIBUTOR, user_id=None),
        replace(CONTRIBUTOR, authorization_mode="oidc_groups"),
        replace(CONTRIBUTOR, policy="stale"),
    ]:
        with pytest.raises(Forbidden):
            await GrantGuard(world.store, user, grant)()
    write = GrantGuard(world.store, CONTRIBUTOR, replace(grant, mode="read-write"))
    with pytest.raises(Forbidden):
        await write()
    async with world.store.transaction() as tx:
        await tx.grants.change_user_role(scope, Role.CONTRIBUTOR, grant.user_id, True)
    await write()
    async with world.store.transaction() as tx:
        await tx.grants.change_user_role(scope, Role.CONTRIBUTOR, grant.user_id, False)
    with pytest.raises(Forbidden):
        await write()


async def test_reauthorizing_does_not_follow_a_replacement_link(
    approved: tuple[World, ToolGrant],
) -> None:
    world, grant = approved
    scope = Scope.catalog(grant.binding.catalog_id)
    async with world.store.transaction() as tx:
        await tx.grants.change_user_role(scope, Role.READER, grant.user_id, True)
    await GrantGuard(world.store, CONTRIBUTOR, grant)()
    links = world.lake.bindings
    removed = await links.unlink(CATALOG_ADMIN, CAT, grant.binding.fingerprint(), PATH)
    await links.link(CATALOG_ADMIN, CAT, removed.fingerprint(), CHILD, PATH)
    for ns in [grant.binding.namespace_id, uuid4()]:
        with pytest.raises(Forbidden):
            await GrantGuard(
                world.store,
                CONTRIBUTOR,
                replace(grant, binding=replace(grant.binding, namespace_id=ns)),
            )()


async def test_private_broker_refuses_an_unbound_or_revoked_request_before_network_io(
    approved: tuple[World, ToolGrant],
) -> None:
    world, grant = approved
    for change in [dict(namespace_id=None), dict(target=None), dict(parent_revision=None)]:
        with pytest.raises(ValueError):
            replace(grant, binding=replace(grant.binding, **change))
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: pytest.fail("unexpected network request"))
    ) as client:
        broker = ToolBroker(
            world.store,
            grant,
            client,
            "https://polaris.example",
            "test",
            "secret",
            exclusive_registration=True,
        )
        with pytest.raises(Forbidden):
            await broker.session(CONTRIBUTOR).issue()


async def test_an_absent_catalog_cannot_supply_direct_access(
    approved: tuple[World, ToolGrant],
) -> None:
    world, grant = approved
    missing = replace(grant, binding=replace(grant.binding, catalog_id=uuid4()))
    with pytest.raises(Forbidden):
        await GrantGuard(world.store, CONTRIBUTOR, missing)()
