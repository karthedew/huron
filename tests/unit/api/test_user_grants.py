"""Direct assignments use the verified company identity and the current scope grants."""

import uuid

import httpx

from huron.core.metastore.store import MemoryStore
from huron.core.security.broker import HttpGroupDirectory
from tests.fakes.groups import groups_transport
from tests.support.api import Service, service

WHOAMI = "/api/v1/auth/whoami"
ORGS = "/api/v1/organizations"
HELIO = f"{ORGS}/helio"
CAT = "/api/v1/catalogs/heliophysics"


async def test_renaming_an_account_preserves_grants_but_reusing_its_name_does_not(
    seeded_api: Service,
) -> None:
    c = seeded_api.client
    user = await seeded_api.headers("mallory")
    profile = (await c.get(WHOAMI, headers=user)).json()
    assert profile["roles"] == [] and profile["groups"] == []
    user_id = profile["user_id"]
    grant = f"{HELIO}/user-grants/contributor/{user_id}"
    bob = await seeded_api.headers("bob")
    assert (await c.put(grant, headers=bob)).status_code == 204
    assert (await c.put(grant, headers=bob)).status_code == 204
    assert (await c.get(CAT, headers=user)).status_code == 200
    created = await c.post(
        f"{CAT}/namespaces/solar-wind/collections", headers=user, json={"name": "mine"}
    )
    assert created.status_code == 201
    path = "/api/v1/collections/" + created.json()["id"]
    renamed = {"Authorization": "Bearer " + await seeded_api.token("new-name", sub="sub-mallory")}
    reused = {"Authorization": "Bearer " + await seeded_api.token("mallory", sub="new-subject")}
    assert (await c.get(WHOAMI, headers=renamed)).json()["user_id"] == user_id
    replacement = (await c.get(WHOAMI, headers=reused)).json()
    assert replacement["user_id"] != user_id and replacement["roles"] == []
    assert (await c.get(CAT, headers=reused)).status_code == 404
    # Even with Contributor, the replacement does not own the original account's collection.
    assert (
        await c.put(f"{CAT}/user-grants/contributor/{replacement['user_id']}", headers=bob)
    ).status_code == 204
    assert (await c.delete(path, headers={**reused, "If-Match": '"1"'})).status_code == 403
    assert (await c.delete(path, headers={**renamed, "If-Match": '"1"'})).status_code == 204
    assert (await c.delete(grant, headers=bob)).status_code == 204
    assert (await c.get(CAT, headers=user)).status_code == 404
    assert (await c.get(CAT, headers=renamed)).status_code == 404


async def test_scopes_delegation_and_group_grants_remain_independent(seeded_api: Service) -> None:
    c = seeded_api.client
    alice = await seeded_api.headers("alice")
    bob = await seeded_api.headers("bob")
    carol = await seeded_api.headers("carol")
    erin = await seeded_api.headers("erin")
    account = (await c.get(WHOAMI, headers=erin)).json()["user_id"]
    assert (await c.put(f"{CAT}/user-grants/org_admin/{account}", headers=alice)).status_code == 422
    assert (await c.put(f"{HELIO}/user-grants/org_admin/{account}", headers=bob)).status_code == 403
    assert (await c.put(f"{HELIO}/user-grants/reader/{account}", headers=carol)).status_code == 403
    assert (
        await c.put(f"{CAT}/user-grants/catalog_admin/{account}", headers=carol)
    ).status_code == 403
    assert (
        await c.put(f"{CAT}/user-grants/reader/{uuid.uuid4()}", headers=carol)
    ).status_code == 404
    assert (
        await c.put(f"{HELIO}/user-grants/contributor/{account}", headers=bob)
    ).status_code == 204
    assert (
        await c.post(f"{HELIO}/catalogs", headers=bob, json={"name": "future"})
    ).status_code == 201
    assert (await c.get("/api/v1/catalogs/future", headers=erin)).status_code == 200
    assert (await c.post(ORGS, headers=alice, json={"name": "other"})).status_code == 201
    assert (
        await c.post(f"{ORGS}/other/catalogs", headers=alice, json={"name": "foreign"})
    ).status_code == 201
    assert (await c.get("/api/v1/catalogs/foreign", headers=erin)).status_code == 404
    roles = (await c.get(WHOAMI, headers=erin)).json()["roles"]
    assert {(r["scope"], r["role"]) for r in roles} == {
        ("organization", "contributor"),
        ("catalog", "reader"),
    }
    assert (await c.get(f"{CAT}/user-grants", headers=erin)).json() == [
        {"scope": "organization", "role": "contributor", "user_id": account}
    ]
    assert (
        await c.delete(f"{HELIO}/user-grants/contributor/{account}", headers=bob)
    ).status_code == 204
    assert (await c.get("/api/v1/catalogs/future", headers=erin)).status_code == 404
    assert (await c.get(CAT, headers=erin)).status_code == 200


async def test_platform_bootstrap_without_ldap_and_declared_group_reconciliation() -> None:
    config: dict[str, object] = {
        "group_directory_url": "",
        "platform_admin_group": "",
        "organizations": [{"name": "helio"}],
    }
    store = MemoryStore()
    async with service(store=store, **config) as first:
        admin = await first.headers("alice")
        identity = (await first.client.get(WHOAMI, headers=admin)).json()
        assert identity["groups"] == [] and identity["roles"] == []
    config["platform_admin_user_id"] = identity["user_id"]
    async with service(store=store, authorization_revision=2, **config) as second:
        admin = await second.headers("alice")
        user = await second.headers("bob")
        account = (await second.client.get(WHOAMI, headers=user)).json()["user_id"]
        assert (
            await second.client.put(f"{HELIO}/user-grants/reader/{account}", headers=admin)
        ).status_code == 204
        platform = "/api/v1/platform/user-grants"
        assert (
            await second.client.put(f"{platform}/platform_admin/{account}", headers=admin)
        ).status_code == 204
        assert len((await second.client.get(platform, headers=user)).json()) == 2
        assert (
            await second.client.delete(f"{platform}/platform_admin/{account}", headers=admin)
        ).status_code == 204
        assert (await second.client.get(platform, headers=user)).status_code == 403
    config["organizations"] = [{"name": "helio", "groups": {"reader": ["new-group"]}}]
    async with service(store=store, authorization_revision=3, **config) as restarted:
        user = await restarted.headers("bob")
        grants = await restarted.client.get(f"{HELIO}/user-grants", headers=user)
        assert {"scope": "organization", "role": "reader", "user_id": account} in grants.json()


async def test_a_configured_directory_failure_refuses_the_exchange() -> None:
    async with (
        service(group_directory_url="https://unavailable.test") as api,
        httpx.AsyncClient(transport=groups_transport({}, 503)) as directory,
    ):
        api.runtime.groups = HttpGroupDirectory(directory, "https://unavailable.test")
        response = await api.client.post(
            "/api/v1/auth/exchange",
            json={"company_token": api.issuer.sign("alice", now=api.clock.now().timestamp())},
        )
        assert response.status_code == 503
        assert response.json()["code"] == "GROUP_DIRECTORY_UNAVAILABLE"
