"""Management changes preserve other editors' work and respect the identity source."""

import uuid

import pytest
from pydantic import ValidationError

from huron.core.security.broker.company import CompanyIdentity
from tests.fakes.issuer import ISSUER
from tests.support.api import PLATFORM_GROUP, Service, service, settings

GROUP_MODE = {
    "authorization_mode": "oidc_groups",
    "groups_pointer": "/company/teams~1lake",
    "group_directory_url": "",
}


async def test_group_mode_reads_a_verified_nested_claim_and_ignores_user_roles() -> None:
    async with service(**GROUP_MODE) as api:
        token = api.issuer.sign(
            "erin",
            now=api.clock.now().timestamp(),
            company={"teams/lake": [PLATFORM_GROUP, PLATFORM_GROUP]},
        )
        response = await api.client.post("/api/v1/auth/exchange", json={"company_token": token})
        assert response.json()["groups"] == [PLATFORM_GROUP]
        auth = {"Authorization": "Bearer " + response.json()["huron_token"]}
        identity = await api.client.get("/api/v1/auth/whoami", headers=auth)
        assert identity.json()["roles"][0]["role"] == "platform_admin"
        assert identity.json()["authorization_mode"] == "oidc_groups"
        enabled = (await api.client.get("/api/v1/capabilities", headers=auth)).json()
        assert enabled["group_assignments"] and not enabled["user_assignments"]
        user = identity.json()["user_id"]
        refused = await api.client.put(
            f"/api/v1/platform/user-grants/platform_admin/{user}", headers=auth
        )
        assert refused.status_code == 422
        token = api.issuer.sign(
            "alice", now=api.clock.now().timestamp(), company={"teams/lake": []}
        )
        empty = await api.client.post("/api/v1/auth/exchange", json={"company_token": token})
        assert empty.json()["groups"] == []


@pytest.mark.parametrize("claim", [None, "admins", [1], [""], ["x"] * 513])
async def test_bad_claim_refuses_exchange_instead_of_directory_fallback(claim: object) -> None:
    async with service(**GROUP_MODE) as api:
        token = api.issuer.sign(
            "alice", now=api.clock.now().timestamp(), company={"teams/lake": claim}
        )
        response = await api.client.post("/api/v1/auth/exchange", json={"company_token": token})
        assert response.status_code == 401


async def test_internal_mode_ignores_groups_and_uses_direct_assignments() -> None:
    admin = CompanyIdentity("sub-alice", "alice", "Alice", ISSUER).user_id
    async with service(
        authorization_mode="internal",
        platform_admin_group="",
        platform_admin_user_id=admin,
        group_directory_url="",
    ) as api:
        actual = await api.headers("alice")
        viewer = await api.headers("erin")
        enabled = (await api.client.get("/api/v1/capabilities", headers=viewer)).json()
        assert enabled["user_assignments"] and not enabled["group_assignments"]
        url = "/api/v1/auth/whoami"
        profile = (await api.client.get(url, headers=viewer)).json()
        assert profile["groups"] == profile["roles"] == []
        user = profile["user_id"]
        path = f"/api/v1/platform/user-grants/platform_admin/{user}"
        assert (await api.client.put(path, headers=actual)).status_code == 204
        assert (await api.client.get(url, headers=viewer)).json()["roles"][0][
            "role"
        ] == "platform_admin"
        assert (await api.client.delete(path, headers=actual)).status_code == 204
        assert (await api.client.get(url, headers=viewer)).json()["roles"] == []


def test_ambiguous_or_incomplete_identity_settings_fail_startup() -> None:
    with pytest.raises(ValidationError):
        settings(authorization_mode="oidc_groups", groups_pointer="/groups")
    with pytest.raises(ValidationError):
        settings(authorization_mode="internal", platform_admin_user_id=uuid.uuid4())
    with pytest.raises(ValidationError):
        settings(**{**GROUP_MODE, "groups_pointer": "/bad~token"})


async def test_organization_and_namespace_updates_use_original_tag(seeded_api: Service) -> None:
    client = seeded_api.client
    headers = await seeded_api.headers("bob")
    for path, body in [
        ("organizations/helio", {"description": "Solar research"}),
        ("catalogs/heliophysics/namespaces/solar-wind", {"collections_allowed": False}),
    ]:
        url = "/api/v1/" + path
        initial = await client.get(url, headers=headers)
        tagged = {**headers, "If-Match": initial.headers["etag"]}
        response = await client.patch(url, headers=tagged, json=body)
        assert response.status_code == 200
        assert response.json()["version"] == initial.json()["version"] + 1
        assert (await client.patch(url, headers=tagged, json=body)).status_code == 412


async def test_concurrent_group_replacement_keeps_the_first_change(seeded_api: Service) -> None:
    c = seeded_api.client
    headers = await seeded_api.headers("bob")
    path = "/api/v1/organizations/helio/grants"
    groups = (await c.get(path, headers=headers)).json()["reader"]
    body = {"ldap_groups": ["new"], "previous_groups": groups}
    assert (await c.put(path + "/reader", headers=headers, json=body)).status_code == 200
    assert (await c.put(path + "/reader", headers=headers, json=body)).status_code == 409
    assert (await c.get(path, headers=headers)).json()["reader"] == ["new"]


async def test_assignment_preview_leaves_the_catalog_revision_unchanged(
    seeded_api: Service,
) -> None:
    c = seeded_api.client
    headers = await seeded_api.headers("carol")
    url = "/api/v1/catalogs/heliophysics"
    before = await c.get(url, headers=headers)
    body = {"schema_id": before.json()["schema"]["id"]}
    response = await c.put(url + "/schema?preview=true", headers=headers, json=body)
    assert response.status_code == 200
    assert (await c.get(url, headers=headers)).headers["etag"] == before.headers["etag"]
    response = await c.put(url + "/schema", headers={**headers, "If-Match": '"stale"'}, json=body)
    assert response.status_code == 412


async def test_ranked_discovery_has_no_per_catalog_cutoff(seeded_api: Service) -> None:
    api = seeded_api.client
    admin = await seeded_api.headers("alice")
    reader = await seeded_api.headers("erin")
    for index in range(52):
        name = f"project-{index:02}"
        made = await api.post(
            "/api/v1/organizations/helio/catalogs", headers=admin, json={"name": name}
        )
        assert made.status_code == 201
    path = "/api/v1/search?org=helio"
    first = (await api.get(path + "&type=catalog&limit=1", headers=admin)).json()
    assert len(first["items"]) == 1 and first["next_cursor"]
    last = (await api.get(path + "&q=project-51", headers=admin)).json()
    assert last["items"][0]["path"] == "project-51"
    assert last["items"][0]["reason"] == "Exact path"
    hidden = await api.get(path + "&q=project-51", headers=reader)
    assert hidden.status_code == 200 and hidden.json()["items"] == []
    for query in [
        "&type=secret",
        "&label=bad",
        "&label=a=b&label=a=c",
        "&limit=26",
        "&q=" + "z" * 201,
        "&label=key=" + "a" * 101,
        "&cursor=oops",
    ]:
        assert (await api.get(path + query, headers=admin)).status_code in (400, 422)


async def test_validate_publish_and_compare_versions_by_scope(seeded_api: Service) -> None:
    api = seeded_api.client
    headers = await seeded_api.headers("bob")
    reader = await seeded_api.headers("erin")
    root = "/api/v1/organizations/helio/schemas"
    base = (await api.get("/api/v1/platform/schemas", headers=headers)).json()["items"][0]["id"]
    body = {"name": "run", "extends_id": base, "document": {"type": "object"}}
    assert (await api.post(root + "/validate", headers=reader, json=body)).status_code == 403
    assert (
        await api.post("/api/v1/platform/schemas/validate", headers=headers, json=body)
    ).status_code == 403
    assert (await api.post(root + "/validate", headers=headers, json=body)).status_code == 200
    assert (await api.get(root + "?name=run", headers=headers)).json()["items"] == []
    first = (await api.post(root, headers=headers, json=body)).json()
    body["document"] = {
        "type": "object",
        "properties": {"sensor": {"type": "string"}},
        "required": ["sensor"],
    }
    second = (await api.post(root, headers=headers, json=body)).json()
    change_url = "/api/v1/schemas/" + second["id"] + "/changes"
    changes = (await api.get(change_url, headers=reader)).json()
    assert (changes["previous"], changes["current"]) == (1, 2)
    assert {row["path"] for row in changes["items"]} == {"/properties/sensor", "/required/sensor"}
    assert (
        await api.get(change_url + "?previous=" + first["id"], headers=reader)
    ).json() == changes
    assert (await api.get(change_url + "?previous=" + base, headers=reader)).status_code == 422
    assert (await api.get(root + "?name=run&latest=true", headers=reader)).json()["items"] == [
        second
    ]
