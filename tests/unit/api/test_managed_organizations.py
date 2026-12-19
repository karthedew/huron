"""Managed mode through the API: declared organizations, their 409s and the share roots."""

from collections.abc import AsyncIterator

import pytest
import structlog.testing

from huron.core.lake.organizations.declarations import UNMANAGED
from huron.core.metastore.store import MemoryStore
from huron.core.security.broker import CompanyIdentity
from huron.pkg.errors import Conflict
from tests.fakes.issuer import ISSUER
from tests.support.api import USERS, Service, service

DECLARED = [
    {
        "name": "helio",
        "display_name": "Heliophysics",
        "groups": {"org_admin": ["helio-org-admins"], "reader": ["helio-everyone"]},
        "root": "/data1/huron",
        "export": "nfs1:/export/helio",
    },
    {"name": "geo", "display_name": "Geoscience", "groups": {"org_admin": ["geo-org-admins"]}},
]


@pytest.fixture
async def managed() -> AsyncIterator[Service]:
    """A service whose configuration declares helio (rooted) and geo (unrooted)."""
    async with service(organizations=DECLARED) as running:
        yield running


async def test_declared_organizations_exist_with_their_configuration(managed: Service) -> None:
    alice = await managed.headers("alice")
    page = (await managed.client.get("/api/v1/organizations", headers=alice)).json()
    rows = {row["name"]: row for row in page["items"]}
    assert rows["helio"]["display_name"] == "Heliophysics"
    assert rows["helio"]["created_by"] == "huron-bootstrap"
    assert all(row["declared"] for row in rows.values())
    assert not {"path", "root", "export"}.intersection(rows["helio"])
    grants = await managed.client.get("/api/v1/organizations/helio/grants", headers=alice)
    assert grants.json() == {
        "org_admin": ["helio-org-admins"],
        "catalog_admin": [],
        "contributor": [],
        "reader": ["helio-everyone"],
    }
    bob = await managed.headers("bob")
    one = (await managed.client.get("/api/v1/organizations/helio", headers=bob)).json()
    assert one["declared"]


async def test_health_says_the_organizations_are_managed(managed: Service) -> None:
    assert (await managed.client.get("/healthz")).json()["organizations_managed"] is True
    async with service(organizations=[]) as empty:
        assert (await empty.client.get("/healthz")).json()["organizations_managed"] is True


async def test_managed_mode_refuses_to_create_organizations(managed: Service) -> None:
    alice = await managed.headers("alice")
    response = await managed.client.post(
        "/api/v1/organizations", json={"name": "astro"}, headers=alice
    )
    assert response.status_code == 409
    assert response.json()["code"] == "ORGANIZATIONS_MANAGED"
    bob = await managed.headers("bob")
    refused = await managed.client.post(
        "/api/v1/organizations", json={"name": "astro"}, headers=bob
    )
    assert refused.status_code == 403


async def test_declared_organizations_cannot_be_deleted_or_regranted(managed: Service) -> None:
    alice = await managed.headers("alice")
    deleted = await managed.client.delete("/api/v1/organizations/geo", headers=alice)
    assert deleted.status_code == 409
    assert deleted.json()["code"] == "ORGANIZATION_DECLARED"
    assert deleted.json()["context"] == {"organization": "geo"}
    for role in ("org_admin", "catalog_admin", "contributor", "reader"):
        regranted = await managed.client.put(
            f"/api/v1/organizations/helio/grants/{role}",
            json={"ldap_groups": ["someone-else"]},
            headers=alice,
        )
        assert regranted.status_code == 409
        assert regranted.json()["code"] == "ORGANIZATION_DECLARED"
        assert f"groups.{role}" in regranted.json()["detail"]
    bob = await managed.headers("bob")
    by_org_admin = await managed.client.put(
        "/api/v1/organizations/helio/grants/reader", json={"ldap_groups": []}, headers=bob
    )
    assert by_org_admin.status_code == 409


async def test_every_catalog_inherits_the_declared_reader_groups(managed: Service) -> None:
    c = managed.client
    bob = await managed.headers("bob")
    await c.post("/api/v1/organizations/helio/catalogs", json={"name": "sun"}, headers=bob)
    await c.put("/api/v1/catalogs/sun/grants/reader", json={"ldap_groups": ["guests"]}, headers=bob)
    effective = (await c.get("/api/v1/catalogs/sun/grants", headers=bob)).json()
    assert effective["reader"] == ["guests", "helio-everyone"]
    sources = (await c.get("/api/v1/catalogs/sun/grants/sources", headers=bob)).json()
    readers = [row for row in sources["items"] if row["role"] == "reader"]
    assert readers == [
        {"role": "reader", "group": "guests", "scope": "catalog"},
        {"role": "reader", "group": "helio-everyone", "scope": "organization"},
    ]


async def test_unmanaged_services_create_organizations_without_roots(api: Service) -> None:
    alice = await api.headers("alice")
    created = await api.client.post("/api/v1/organizations", json={"name": "astro"}, headers=alice)
    assert created.status_code == 201
    body = created.json()
    assert not body["declared"]
    assert api.runtime.declarations == UNMANAGED


async def test_startup_reports_the_reconcile_as_bootstrap_events() -> None:
    store = MemoryStore()
    async with service(store=store) as first:
        alice = await first.headers("alice")
        await first.client.post("/api/v1/organizations", json={"name": "old"}, headers=alice)
    renamed = [{**DECLARED[0], "display_name": "Helio"}, DECLARED[1]]
    with structlog.testing.capture_logs() as captured:
        async with service(store=store, organizations=DECLARED, authorization_revision=2):
            pass
        async with service(store=store, organizations=renamed, authorization_revision=3):
            pass
    events = [e for e in captured if e["event"].startswith("bootstrap.")]
    undeclared = {
        "event": "bootstrap.organization_undeclared",
        "log_level": "warning",
        "name": "old",
        "catalog_count": 0,
    }
    assert undeclared in events
    for event, name in [
        ("bootstrap.organization_created", "helio"),
        ("bootstrap.organization_regranted", "geo"),
        ("bootstrap.organization_updated", "helio"),
    ]:
        assert {"event": event, "log_level": "info", "name": name} in events
    assert [e for e in events if e["log_level"] == "warning"] == [undeclared, undeclared]


async def test_old_replica_uses_the_current_declarations_for_views_and_edit_tags() -> None:
    store = MemoryStore()
    path = "/api/v1/organizations/helio"
    async with service(store=store, organizations=DECLARED) as replica:
        alice = await replica.headers("alice")
        client = replica.client
        old = await client.get(path, headers=alice)
        async with service(store=store, authorization_revision=2) as active:
            current = await active.client.get(path, headers=alice)
        assert current.headers["etag"] != old.headers["etag"]
        change = {"description": "Solar science"}
        stale = await client.patch(
            path, headers={**alice, "If-Match": old.headers["etag"]}, json=change
        )
        assert stale.status_code == 412
        assert (await client.get(path, headers=alice)).headers["etag"] == current.headers["etag"]
        for endpoint in ("auth/whoami", "capabilities"):
            body = (await client.get(f"/api/v1/{endpoint}", headers=alice)).json()
            assert not body["organizations_managed"]
        context = (await client.get("/api/v1/context", headers=alice)).json()
        assert not context["whoami"]["organizations_managed"]
        assert all(not org["declared"] for org in context["organizations"]["items"])
        changed = await client.patch(
            path, headers={**alice, "If-Match": current.headers["etag"]}, json=change
        )
        assert changed.status_code == 200
        assert not changed.json()["declared"]


@pytest.mark.parametrize("account", [False, True], ids=["group", "user"])
async def test_existing_replica_uses_the_current_administrator(account: bool) -> None:
    store = MemoryStore()
    platform = "/api/v1/platform"
    organizations = "/api/v1/organizations"
    old = _admin("alice", account)
    new = _admin("bob", account)
    async with service(store=store, **old) as replica:
        client = replica.client
        alice = await replica.headers("alice")
        bob = await replica.headers("bob")
        carol = await replica.headers("carol")
        independent = (await client.get("/api/v1/auth/whoami", headers=carol)).json()["user_id"]
        assert (
            await client.put(f"{platform}/user-grants/platform_admin/{independent}", headers=alice)
        ).status_code == 204
        assert (await client.get(platform + "/grants", headers=alice)).status_code == 200
        async with service(store=store, authorization_revision=2, **new):
            pass
        denied = await client.post(organizations, json={"name": "late"}, headers=alice)
        assert denied.status_code == 403
        assert (await client.get("/api/v1/auth/whoami", headers=alice)).json()["roles"] == []
        for headers in (bob, carol):
            assert (await client.get(platform + "/grants", headers=headers)).status_code == 200
        if account:
            user = (await client.get("/api/v1/auth/whoami", headers=bob)).json()["user_id"]
            refused = await client.delete(
                f"{platform}/user-grants/platform_admin/{user}", headers=carol
            )
        else:
            refused = await client.put(
                platform + "/grants/platform_admin",
                json={"ldap_groups": USERS["alice"]},
                headers=carol,
            )
        assert refused.status_code == 422
        before = store.state.copy()
        async with service(store=store, authorization_revision=2, **new):
            pass
        with pytest.raises(Conflict):
            async with service(store=store, **old):
                pytest.fail("An old revision started.")
        assert store.state == before
        async with service(store=store, authorization_revision=3, **old):
            pass
        assert (await client.get(platform + "/grants", headers=alice)).status_code == 200
        assert (await client.get(platform + "/grants", headers=bob)).status_code == 403
        assert (await client.get(platform + "/grants", headers=carol)).status_code == 200


def _admin(name: str, account: bool) -> dict[str, object]:
    if account:
        user = CompanyIdentity(f"sub-{name}", name, name.title(), ISSUER).user_id
        return {
            "platform_admin_group": "",
            "platform_admin_user_id": user,
            "group_directory_url": "",
            "authorization_mode": "internal",
        }
    return {"platform_admin_group": USERS[name][0]}
