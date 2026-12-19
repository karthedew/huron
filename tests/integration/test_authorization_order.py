"""Observe both commit orders for protected API requests on independent connections."""

import asyncio
from collections.abc import Coroutine
from typing import Any

import httpx
import pytest

from huron.core.metastore.postgres import PostgresStore, PostgresTransaction
from huron.core.security.broker import CompanyIdentity
from tests.fakes.issuer import ISSUER
from tests.support.api import USERS, Service, service
from tests.support.lake import PLATFORM_GROUP
from tests.support.postgres import truncate

pytestmark = pytest.mark.integration

ORG = "/api/v1/organizations/helio"
CATALOG = "/api/v1/catalogs/heliophysics"
PLATFORM = "/api/v1/platform"
type Request = Coroutine[Any, Any, httpx.Response]


@pytest.mark.parametrize(
    ("mode", "direct"),
    [("directory", False), ("directory", True), ("internal", True), ("oidc_groups", False)],
)
@pytest.mark.parametrize("delete", [True, False], ids=["delete", "delegate"])
@pytest.mark.parametrize("writer_first", [True, False], ids=["write-first", "revoke-first"])
async def test_inherited_authority_is_ordered_through_commit(
    database_url: str, mode: str, direct: bool, delete: bool, writer_first: bool
) -> None:
    """An organization administrator can act only while the grant remains in force."""
    await _exercise(database_url, mode, direct, delete, writer_first)


@pytest.mark.parametrize("delete", [True, False], ids=["delete", "delegate"])
@pytest.mark.parametrize(("remaining", "status"), [("none", 404), ("reader", 403), ("admin", 200)])
async def test_platform_revocation_respects_remaining_grants(
    database_url: str, delete: bool, remaining: str, status: int
) -> None:
    """Losing platform authority may hide a catalog, reduce access or leave authority intact."""
    await _exercise(
        database_url,
        "directory",
        False,
        delete,
        False,
        platform=True,
        remaining=remaining,
        expected=status,
    )


async def _exercise(
    database_url: str,
    mode: str,
    direct: bool,
    delete: bool,
    writer_first: bool,
    *,
    platform: bool = False,
    remaining: str = "none",
    expected: int = 404,
) -> None:
    await truncate(database_url)
    store = PostgresStore(database_url)
    await store.connect()
    async with service(store=store, **_settings(mode)) as api:
        admin = await _headers(api, mode, "alice")
        actor = await _headers(api, mode, "bob")
        await _headers(api, mode, "carol")
        client = api.client
        (
            await client.post("/api/v1/organizations", headers=admin, json={"name": "helio"})
        ).raise_for_status()
        initial = await client.post(ORG + "/catalogs", headers=admin, json={"name": "heliophysics"})
        initial.raise_for_status()
        target, role = (PLATFORM, "platform_admin") if platform else (ORG, "org_admin")
        (await _grant(client, admin, target, role, "bob", direct, True)).raise_for_status()
        if remaining == "reader":
            (await _grant(client, admin, CATALOG, "reader", "bob", True, True)).raise_for_status()
        elif remaining == "admin":
            (await _grant(client, admin, ORG, "org_admin", "bob", True, True)).raise_for_status()
        async with store.transaction() as tx:
            start = await tx.connection.fetchval("select max(id) from huron.audit")
        revoke = _grant(client, admin, target, role, "bob", direct, False)
        write = (
            client.delete(CATALOG, headers=actor)
            if delete
            else _grant(client, actor, CATALOG, "catalog_admin", "carol", direct, True)
        )
        if writer_first:
            written, revoked = await _ordered(store, write, revoke)
        else:
            revoked, written = await _ordered(store, revoke, write)
        revoked.raise_for_status()
        success = writer_first or expected == 200
        assert written.status_code == ((204 if delete or direct else 200) if success else expected)
        async with store.transaction() as tx:
            rows = await tx.connection.fetch(
                "select action from huron.audit where id > $1 order by id", start
            )
        change = "catalog.delete" if delete else "catalog.grant"
        removed = "platform.revoke" if platform else "organization.revoke"
        actions = [removed]
        if success:
            actions.insert(0 if writer_first else 1, change)
        assert [row["action"] for row in rows] == actions
        after = await client.get(CATALOG, headers=admin)
        if delete and success:
            assert after.status_code == 404
        else:
            assert after.json() == initial.json()
            grants = (
                (
                    await client.get(
                        CATALOG + ("/user-grants" if direct else "/grants"), headers=admin
                    )
                )
                .raise_for_status()
                .json()
            )
            if direct:
                assert any(g["user_id"] == _user("carol") for g in grants) == success
            else:
                assert grants["catalog_admin"] == (USERS["carol"] if success else [])


async def _ordered(
    store: PostgresStore, first: Request, second: Request
) -> tuple[httpx.Response, httpx.Response]:
    """Pause the first request at its audit insert until the second waits on its authority."""
    async with asyncio.timeout(10), asyncio.TaskGroup() as tasks, store.transaction() as observer:
        await observer.connection.execute("lock table huron.audit in share mode")
        leader = tasks.create_task(first)
        pid = await _waiter(observer, observer.connection.get_server_pid(), "relation")
        follower = tasks.create_task(second)
        await _waiter(observer, pid, "advisory")
    return leader.result(), follower.result()


async def _waiter(tx: PostgresTransaction, blocker: int, kind: str) -> int:
    while True:
        pid = await tx.connection.fetchval(
            "select pid from pg_locks where not granted and locktype=$2 "
            "and $1=any(pg_blocking_pids(pid))",
            blocker,
            kind,
        )
        if pid is not None:
            return int(pid)


async def _grant(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    target: str,
    role: str,
    user: str,
    direct: bool,
    add: bool,
) -> httpx.Response:
    if direct:
        method = client.put if add else client.delete
        return await method(f"{target}/user-grants/{role}/{_user(user)}", headers=headers)
    groups = [PLATFORM_GROUP] if target == PLATFORM else []
    if add:
        groups.extend(USERS[user])
    return await client.put(
        f"{target}/grants/{role}", headers=headers, json={"ldap_groups": groups}
    )


def _user(login: str) -> str:
    return str(CompanyIdentity(f"sub-{login}", login, login.title(), ISSUER).user_id)


def _settings(mode: str) -> dict[str, object]:
    if mode == "directory":
        return {}
    options: dict[str, object] = {"authorization_mode": mode, "group_directory_url": ""}
    if mode == "internal":
        options.update(platform_admin_user_id=_user("alice"), platform_admin_group="")
    else:
        options.update(groups_pointer="/groups")
    return options


async def _headers(api: Service, mode: str, user: str) -> dict[str, str]:
    if mode == "oidc_groups":
        return {"Authorization": "Bearer " + await api.token(user, groups=USERS[user])}
    return await api.headers(user)
