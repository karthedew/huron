"""Bootstrap over PostgreSQL: reconciling declared organizations, and replicas starting together."""

import asyncio
import uuid
from dataclasses import replace

import asyncpg
import pytest

from huron.applications.api.runtime import build_runtime
from huron.core.lake.audit import Action
from huron.core.lake.bootstrap import BOOTSTRAP_ACTOR, LakeSettings, bootstrap, build_lake
from huron.core.lake.organizations.declarations import Declarations, DeclaredOrganization
from huron.core.lake.organizations.models import OrganizationGroups
from huron.core.lake.organizations.reconcile import Reconciliation, UndeclaredOrganization
from huron.core.metastore.postgres import PostgresStore
from huron.core.security.rbac import PLATFORM, Role, Scope
from huron.pkg.errors import Conflict
from tests.support.api import service, settings
from tests.support.clock import frozen
from tests.support.lake import PLATFORM_ADMIN, SETTINGS
from tests.support.queries import RecordedStore

pytestmark = pytest.mark.contract

HELIO = DeclaredOrganization(
    "helio",
    "Heliophysics",
    "Sun",
    OrganizationGroups(org_admin=("helio-org-admins",)),
)
GEO = DeclaredOrganization(
    "geo", "Geoscience", "", OrganizationGroups(org_admin=("geo-org-admins",))
)


def managed(*entries: DeclaredOrganization, revision: int = 1) -> LakeSettings:
    return replace(
        SETTINGS, organizations=Declarations.of(entries), authorization_revision=revision
    )


async def audit_actions(uow: PostgresStore) -> list[str]:
    async with uow.transaction() as tx:
        rows = await tx.connection.fetch("select action from huron.audit order by id")
        return [row["action"] for row in rows]


async def org_admins(uow: PostgresStore, name: str, role: Role = Role.ORG_ADMIN) -> list[str]:
    async with uow.transaction() as tx:
        found = await tx.organizations.get_by_name(name)
        assert found is not None
        granted = await tx.grants.groups_for_scope(Scope.organization(found.id))
        return sorted(granted.get(role, []))


async def audit_count(uow: PostgresStore) -> int:
    async with uow.transaction() as tx:
        count: int = await tx.connection.fetchval("select count(*) from huron.audit")
        return count


async def test_bootstrap_reconciles_declared_organizations(uow: PostgresStore) -> None:
    clock = frozen()
    first = await bootstrap(uow, clock, managed(HELIO, GEO))
    assert first.organizations.created == ("helio", "geo")
    assert first.organizations.regranted == ("helio", "geo")
    assert await org_admins(uow, "helio") == ["helio-org-admins"]
    entries = await audit_count(uow)
    assert entries == 4

    again = await bootstrap(uow, clock, managed(HELIO, GEO))
    assert again.organizations == Reconciliation()
    assert (again.base_schema, again.platform_grant, again.signing_key) == (False, False, False)
    assert await audit_count(uow) == entries

    changed = replace(
        HELIO, display_name="Helio", groups=OrganizationGroups(org_admin=("a-admins", "b-admins"))
    )
    third = await bootstrap(uow, clock, managed(changed, revision=2))
    assert third.organizations.updated == ("helio",)
    assert third.organizations.regranted == ("helio",)
    assert third.organizations.undeclared == (UndeclaredOrganization("geo", 0),)
    assert await org_admins(uow, "helio") == ["a-admins", "b-admins"]
    lake = build_lake(uow, clock, managed(changed, revision=2))
    view = await lake.organizations.get(PLATFORM_ADMIN, "helio")
    assert (view.organization.display_name, view.organization.version) == ("Helio", 2)
    assert view.organization.created_by == BOOTSTRAP_ACTOR
    assert (await audit_actions(uow))[entries:] == [
        Action.AUTHORIZATION_CHANGE,
        Action.ORGANIZATION_UPDATE,
        Action.ORGANIZATION_GRANT,
        Action.ORGANIZATION_GRANT,
        Action.ORGANIZATION_REVOKE,
    ]
    assert (await lake.organizations.get(PLATFORM_ADMIN, "geo")).as_dict()["declared"] is False


async def test_bootstrap_sets_the_organization_wide_catalog_roles(uow: PostgresStore) -> None:
    clock = frozen()
    groups = OrganizationGroups(
        org_admin=("helio-org-admins",),
        catalog_admin=("helio-catalog-admins",),
        contributor=("helio-contributors",),
        reader=("helio-readers",),
    )
    declared = replace(HELIO, groups=groups)
    await bootstrap(uow, clock, managed(declared))
    for role, wanted in groups.items():
        assert await org_admins(uow, "helio", role) == list(wanted)
    entries = await audit_count(uow)
    again = await bootstrap(uow, clock, managed(declared))
    assert not again.organizations.changed and await audit_count(uow) == entries
    narrowed = replace(HELIO, groups=replace(groups, contributor=(), reader=("everyone",)))
    result = await bootstrap(uow, clock, managed(narrowed, revision=2))
    assert result.organizations.regranted == ("helio",)
    assert await org_admins(uow, "helio", Role.CONTRIBUTOR) == []
    assert await org_admins(uow, "helio", Role.READER) == ["everyone"]
    assert (await audit_actions(uow))[entries:] == [
        Action.AUTHORIZATION_CHANGE,
        Action.ORGANIZATION_REVOKE,
        Action.ORGANIZATION_GRANT,
        Action.ORGANIZATION_REVOKE,
    ]


async def test_replicas_bootstrapping_together_do_not_race(
    uow: PostgresStore, database_url: str
) -> None:
    stores = [PostgresStore(database_url, pool_size=2) for _ in range(4)]
    for store in stores:
        await store.connect()
    try:
        clock = frozen()
        results = await asyncio.gather(
            *(bootstrap(store, clock, managed(HELIO, GEO)) for store in stores)
        )
    finally:
        for store in stores:
            await store.close()
    assert sum(r.base_schema for r in results) == 1
    assert sum(r.signing_key for r in results) == 1
    assert sum(len(r.organizations.created) for r in results) == 2
    async with uow.transaction() as tx:
        names = [o.name for o in await tx.organizations.list(None, None, 10)]
        keys = await tx.connection.fetchval("select count(*) from huron.signing_keys")
    assert names == ["geo", "helio"]
    assert keys == 1
    assert await audit_count(uow) == 4


async def test_only_a_later_revision_can_restore_previous_grants(
    uow: PostgresStore, database_url: str
) -> None:
    clock = frozen()
    old = managed(HELIO, GEO)
    updated = replace(HELIO, groups=OrganizationGroups(org_admin=("new-admins",)))
    new = replace(managed(updated, revision=2), platform_admin_group="ops")
    await bootstrap(uow, clock, old)
    lake = build_lake(uow, clock, old)
    await lake.grants.set_platform_admins(PLATFORM_ADMIN, [old.platform_admin_group, "independent"])
    await bootstrap(uow, clock, new)
    recorder = RecordedStore(uow)
    repeat = await bootstrap(recorder, clock, new)
    assert repeat.organizations.undeclared == (UndeclaredOrganization("geo", 0),)
    assert all(s.query.strip().lower().startswith("select") for s in recorder.statements)
    with pytest.raises(Conflict, match="older"):
        await bootstrap(uow, clock, old)
    with pytest.raises(Conflict, match="increase"):
        await bootstrap(uow, clock, replace(old, authorization_revision=2))
    with pytest.raises(Conflict, match="older"):
        await build_runtime(settings(store="postgres", database_url=database_url))
    assert await org_admins(uow, "helio") == ["new-admins"]
    assert await org_admins(uow, "geo") == ["geo-org-admins"]
    async with uow.transaction() as tx:
        groups = await tx.grants.groups_for_scope(PLATFORM)
        assert set(groups[Role.PLATFORM_ADMIN]) == {"ops", "independent"}
    await bootstrap(uow, clock, replace(old, authorization_revision=3))
    assert await org_admins(uow, "helio") == ["helio-org-admins"]
    assert await lake.grants.platform_admins(PLATFORM_ADMIN) == [
        old.platform_admin_group,
        "independent",
    ]
    async with uow.transaction() as tx:
        changes = await tx.connection.fetch(
            "select detail from huron.audit where action='authorization.change' order by id"
        )
    assert [(e["detail"]["previous_revision"], e["detail"]["revision"]) for e in changes] == [
        (1, 2),
        (2, 3),
    ]


async def test_simultaneous_revisions_always_leave_the_latest_active(uow: PostgresStore) -> None:
    clock = frozen()
    old = managed(HELIO)
    new = managed(replace(HELIO, groups=OrganizationGroups()), revision=2)
    async with asyncio.timeout(10):
        older, newer = await asyncio.gather(
            bootstrap(uow, clock, old), bootstrap(uow, clock, new), return_exceptions=True
        )
    assert not isinstance(newer, BaseException)
    assert not isinstance(older, BaseException) or isinstance(older, Conflict)
    assert not await org_admins(uow, "helio")
    async with uow.transaction() as tx:
        active = await tx.grants.configuration()
        assert active and active.revision == 2


async def test_a_running_replica_loses_authority_after_a_policy_change(uow: PostgresStore) -> None:
    store = RecordedStore(uow)
    async with service(store=store) as old:
        alice = await old.headers("alice")
        user_id = (await old.client.get("/api/v1/auth/whoami", headers=alice)).json()["user_id"]
        path = "/api/v1/platform/grants"
        assert (await old.client.get(path, headers=alice)).status_code == 200
        async with service(
            store=store,
            authorization_revision=2,
            authorization_mode="internal",
            platform_admin_user_id=user_id,
            platform_admin_group="",
            group_directory_url="",
        ) as new:
            fresh = await new.headers("alice")
            assert (await new.client.get(path, headers=fresh)).status_code == 200
            assert (await old.client.get(path, headers=alice)).status_code == 403
            denied = await old.client.post(
                "/api/v1/organizations", json={"name": "late"}, headers=alice
            )
            assert denied.status_code == 403
            async with uow.transaction() as tx:
                assert await tx.organizations.get_by_name("late") is None
            assert await audit_actions(uow) == [Action.AUTHORIZATION_CHANGE]


async def test_reconciliation_failure_rolls_back_the_revision_and_administrator(
    uow: PostgresStore,
) -> None:
    clock = frozen()
    await bootstrap(uow, clock, managed(HELIO))
    count = await audit_count(uow)
    async with uow.transaction() as tx:
        await tx.connection.execute(
            "alter table huron.organizations add constraint refuse_geo check (name <> 'geo')"
        )
    new = replace(managed(GEO, revision=2), platform_admin_group="new-admins")
    try:
        with pytest.raises(asyncpg.CheckViolationError):
            await bootstrap(uow, clock, new)
        assert await audit_count(uow) == count
        async with uow.transaction() as tx:
            active = await tx.grants.configuration()
            assert active and active.revision == 1
            groups = await tx.grants.groups_for_scope(PLATFORM)
            assert list(groups[Role.PLATFORM_ADMIN]) == [SETTINGS.platform_admin_group]
    finally:
        async with uow.transaction() as tx:
            await tx.connection.execute(
                "alter table huron.organizations drop constraint refuse_geo"
            )
    assert (await bootstrap(uow, clock, new)).organizations.created == ("geo",)


async def test_reconciliation_leaves_inactive_assignments_in_storage(uow: PostgresStore) -> None:
    clock = frozen()
    original = replace(
        HELIO, groups=OrganizationGroups(org_admin=("old",), catalog_admin=("inactive",))
    )
    await bootstrap(uow, clock, managed(original))
    account = uuid.uuid4()
    new = replace(
        managed(HELIO, revision=2),
        authorization_mode="internal",
        platform_admin_group="",
        platform_admin_user_id=account,
        policy="account",
    )
    await bootstrap(uow, clock, new)
    assert await org_admins(uow, "helio") == ["old"]
    await bootstrap(
        uow,
        clock,
        replace(managed(HELIO, revision=3), authorization_mode="oidc_groups", policy="groups"),
    )
    assert await org_admins(uow, "helio") == ["helio-org-admins"]
    assert await org_admins(uow, "helio", Role.CATALOG_ADMIN) == ["inactive"]
