"""The whole service over PostgreSQL, walked through HTTP as every role."""

import asyncio
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

import httpx
import pytest

from huron.applications.api.app import create_app
from huron.applications.api.runtime import build_runtime
from huron.core.metastore.postgres import PostgresStore, PostgresTransaction
from huron.core.security.broker import TokenIssuer
from tests.fakes.groups import FakeGroups
from tests.fakes.issuer import FakeIssuer
from tests.support.api import USERS, service, settings
from tests.support.clock import START, frozen
from tests.support.postgres import truncate

pytestmark = pytest.mark.integration
SHA = "d" * 64
ORG = "/api/v1/organizations/helio"
CATALOG = "/api/v1/catalogs/heliophysics"
GRANTS = CATALOG + "/grants"


async def test_section_one_end_to_end(database_url: str) -> None:
    await truncate(database_url)
    store = PostgresStore(database_url)
    await store.connect()
    issuer = FakeIssuer()
    clock = frozen()
    runtime = await build_runtime(
        settings(store="postgres", database_url=database_url),
        store=store,
        http=httpx.AsyncClient(transport=issuer.transport()),
        groups=FakeGroups(USERS),
        clock=clock,
    )
    app = create_app(runtime=runtime)
    ring = await runtime.ring()
    tokens = TokenIssuer(ring, clock, "https://huron.test", "huron", runtime.settings.token_ttl)

    def as_(user: str, **extra: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {tokens.issue(user, user, USERS[user])[0]}", **extra}

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://t/api/v1") as c:
        exchanged = await c.post(
            "/auth/exchange", json={"company_token": issuer.sign("dave", now=START.timestamp())}
        )
        assert exchanged.json()["groups"] == ["helio-contributors"]
        assert (
            await c.post("/organizations", json={"name": "helio"}, headers=as_("alice"))
        ).status_code == 201
        await c.put(
            "/organizations/helio/grants/org_admin",
            json={"ldap_groups": ["helio-org-admins"]},
            headers=as_("alice"),
        )
        assert (
            await c.post(
                "/organizations/helio/catalogs", json={"name": "heliophysics"}, headers=as_("bob")
            )
        ).status_code == 201
        await c.put(
            "/catalogs/heliophysics/grants/catalog_admin",
            json={"ldap_groups": ["helio-catalog-admins"]},
            headers=as_("bob"),
        )
        for role, group in (("contributor", "helio-contributors"), ("reader", "helio-readers")):
            await c.put(
                f"/catalogs/heliophysics/grants/{role}",
                json={"ldap_groups": [group]},
                headers=as_("carol"),
            )
        await c.post(
            "/catalogs/heliophysics/namespaces",
            json={"name": "solar-wind", "collections_allowed": True},
            headers=as_("carol"),
        )
        meta = {"title": "Run 7", "description": "Solar wind", "labels": {"site": "a"}}
        draft = (
            await c.post(
                "/catalogs/heliophysics/namespaces/solar-wind/collections",
                json={"name": "run7", "metadata": meta},
                headers=as_("dave"),
            )
        ).json()
        cid = draft["id"]
        activated = await c.post(
            f"/collections/{cid}/activate", headers=as_("dave", **{"If-Match": '"1"'})
        )
        assert activated.json()["state"] == "active"
        assert (
            await c.post(f"/collections/{cid}/commits", json={}, headers=as_("dave"))
        ).status_code == 404
        found = await c.get(
            "/catalogs/heliophysics/search?q=wind&label=site=a", headers=as_("erin")
        )
        assert [x["name"] for x in found.json()["items"]] == ["run7"]
        log = await c.get(f"/collections/{cid}/log", headers=as_("erin"))
        assert [e["action"] for e in log.json()["items"]][:2] == [
            "collection.activate",
            "collection.create",
        ]
        assert (
            await c.delete(f"/collections/{cid}", headers=as_("erin", **{"If-Match": '"2"'}))
        ).status_code == 403
    await runtime.close()


@pytest.fixture
async def catalog_api(
    database_url: str,
) -> AsyncIterator[tuple[httpx.AsyncClient, httpx.AsyncClient, "_PausingStore"]]:
    """Give platform and catalog administrators an empty catalog on PostgreSQL."""
    await truncate(database_url)
    store = _PausingStore(database_url)
    await store.connect()
    async with (
        service(store=store) as api,
        await api.as_user("alice") as admin,
        await api.as_user("carol") as caller,
    ):
        (await admin.post("/api/v1/organizations", json={"name": "helio"})).raise_for_status()
        (await admin.post(ORG + "/catalogs", json={"name": "heliophysics"})).raise_for_status()
        grant = await admin.put(GRANTS + "/catalog_admin", json={"ldap_groups": USERS["carol"]})
        grant.raise_for_status()
        yield admin, caller, store


@pytest.mark.parametrize("preview", [False, True], ids=["assign", "preview"])
@pytest.mark.parametrize("tagged", [True, False], ids=["tag", "no-tag"])
@pytest.mark.parametrize(
    ("grantee", "role", "tagged_status"),
    [("carol", "catalog_admin", 412), ("carol", "reader", 412), ("erin", "reader", 404)],
    ids=["admin", "reader", "hidden"],
)
async def test_schema_request_cannot_follow_a_reused_catalog_name(
    catalog_api: tuple[httpx.AsyncClient, httpx.AsyncClient, "_PausingStore"],
    preview: bool,
    tagged: bool,
    grantee: str,
    role: str,
    tagged_status: int,
) -> None:
    admin, caller, store = catalog_api
    original = await caller.get(CATALOG)
    schema = await _publish(admin, "wind")
    headers = {"If-Match": original.headers["etag"]} if tagged else {}
    store.target = UUID(original.json()["id"])
    async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
        request = tasks.create_task(
            caller.put(
                CATALOG + "/schema",
                params={"preview": preview},
                headers=headers,
                json={"schema_id": schema},
            )
        )
        await store.paused.wait()
        assert (await admin.delete(CATALOG)).status_code == 204
        replacement = await admin.post(ORG + "/catalogs", json={"name": "heliophysics"})
        assert replacement.status_code == 201
        assert replacement.json()["id"] != original.json()["id"]
        grant = await admin.put(GRANTS + "/" + role, json={"ldap_groups": USERS[grantee]})
        grant.raise_for_status()
        assert (await caller.get(CATALOG)).status_code == (200 if grantee == "carol" else 404)
        before = await admin.get(CATALOG)
        roles = (await admin.get(GRANTS)).raise_for_status().json()
        assert roles[role] == USERS[grantee]
        log = (await admin.get(CATALOG + "/log")).raise_for_status().json()
        store.resume.set()

    assert request.result().status_code == (tagged_status if tagged else 404)
    after = await admin.get(CATALOG)
    assert after.json() == before.json() == replacement.json()
    assert after.json()["version"] == 1
    assert after.headers["etag"] == before.headers["etag"]
    assert (await admin.get(GRANTS)).json() == roles
    assert (await admin.get(CATALOG + "/log")).json() == log


async def test_overlapping_assignments_advance_versions_and_record_each_prior_schema(
    catalog_api: tuple[httpx.AsyncClient, httpx.AsyncClient, "_PausingStore"],
) -> None:
    admin, client, store = catalog_api
    original = await client.get(CATALOG)
    assert original.json()["version"] == 1
    base = original.json()["schema"]["id"]
    first = await _publish(admin, "wind")
    second = await _publish(admin, "solar")
    url = CATALOG + "/schema"
    tagged = {"If-Match": original.headers["etag"]}
    preview = await client.put(url + "?preview=true", headers=tagged, json={"schema_id": first})
    assert preview.status_code == 200
    assert preview.json()["assigned"]["schema"]["id"] == first
    assert (await client.get(CATALOG)).json() == original.json()

    store.target = UUID(original.json()["id"])
    async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
        waiting = tasks.create_task(client.put(url, json={"schema_id": second}))
        await store.paused.wait()
        assigned = await admin.put(url, headers=tagged, json={"schema_id": first})
        assert assigned.status_code == 200
        assert assigned.json()["assigned"]["version"] == 2
        store.resume.set()

    final = (await client.get(CATALOG)).json()
    assert waiting.result().status_code == 200
    assert final == waiting.result().json()["assigned"]
    assert final["version"] == 3
    assert final["schema"]["id"] == second
    events = (await client.get(CATALOG + "/log")).json()["items"]
    changes = [e["detail"] for e in events if e["action"] == "catalog.assign_schema"]
    assert [(c["previous"], c["schema_id"]) for c in changes] == [(first, second), (base, first)]


async def _publish(client: httpx.AsyncClient, name: str) -> str:
    body = {"name": name, "document": {"type": "object"}}
    response = await client.post(ORG + "/schemas", json=body)
    return str(response.raise_for_status().json()["id"])


class _PausingStore(PostgresStore):
    """Pause one request after name resolution and before the catalog lock."""

    def __init__(self, database_url: str) -> None:
        super().__init__(database_url)
        self.target: UUID | None = None
        self.paused = asyncio.Event()
        self.resume = asyncio.Event()

    @asynccontextmanager
    async def transaction(self, *, snapshot: bool = False) -> AsyncGenerator[PostgresTransaction]:
        """Use the same PostgreSQL transaction for each lock and its writes."""
        async with super().transaction(snapshot=snapshot) as tx:
            yield _PausingTransaction(tx, self) if self.target is not None else tx


class _PausingTransaction(PostgresTransaction):
    def __init__(self, tx: PostgresTransaction, store: _PausingStore) -> None:
        super().__init__(tx.connection)
        self._store = store

    async def lock_catalog(self, catalog_id: UUID) -> None:
        """Let other requests finish before this one acquires its real lock."""
        if self._store.target == catalog_id:
            self._store.target = None
            self._store.paused.set()
            await self._store.resume.wait()
        await super().lock_catalog(catalog_id)
