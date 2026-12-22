"""Management changes preserve other editors' work and respect the identity source."""

import uuid
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError

from huron.core.lake.discovery import Query
from huron.core.security.broker.company import CompanyIdentity
from huron.pkg.errors import Invalid
from huron.pkg.paging import encode_cursor
from tests.fakes.issuer import ISSUER
from tests.support.api import PLATFORM_GROUP, Service, service, settings
from tests.support.discovery import survey, withdraw
from tests.support.lake import PLATFORM_ADMIN
from tests.support.volume import profile

GROUP_MODE = {
    "authorization_mode": "oidc_groups",
    "groups_pointer": "/company/teams~1lake",
    "group_directory_url": "",
}


@pytest.mark.parametrize(
    ("filesystem", "polaris"),
    [(True, False), (False, True), (True, True), (False, False)],
)
async def test_deployment_capabilities_are_independent_of_grants_and_bindings(
    tmp_path: Path, filesystem: bool, polaris: bool
) -> None:
    raw = profile(tmp_path)
    async with service(
        raw_profiles={"private": raw}, filesystem_enabled=filesystem, polaris_enabled=polaris
    ) as api:
        admin = await api.headers("alice")
        visitor = await api.headers("mallory")
        path = "/api/v1/capabilities"
        features = await api.client.get(path, headers=visitor)
        assert features.json() == (await api.client.get(path, headers=admin)).json()
        assert features.json()["modules"] == (["raw", "polaris"] if polaris else ["raw"])
        assert features.json()["collection_files"] is filesystem
        for value in ("private", raw.reader_url, raw.reader_secret_env, raw.mount, raw.source):
            assert value not in features.text
        me = (await api.client.get("/api/v1/auth/whoami", headers=admin)).json()
        assert me["raw_profiles"] == (["private"] if filesystem else [])
        created = await api.client.post(
            "/api/v1/organizations", headers=admin, json={"name": "solar"}
        )
        target = {"organization_id": created.json()["id"], "profile": "private"}
        bind = "/api/v1/organizations/solar/bindings"
        assert (await api.client.put(bind, headers=visitor, json=target)).status_code == 404
        response = await api.client.put(bind, headers=admin, json=target)
        if filesystem:
            assert response.json()["state"] == "pending"
        else:
            assert response.status_code == 409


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
        assert (await api.client.get("/api/v1/platform/user-grants", headers=auth)).json() == []
        refused = await api.client.put(
            f"/api/v1/platform/user-grants/platform_admin/{user}", headers=auth
        )
        assert refused.status_code == 422
        token = api.issuer.sign(
            "alice", now=api.clock.now().timestamp(), company={"teams/lake": []}
        )
        empty = await api.client.post("/api/v1/auth/exchange", json={"company_token": token})
        assert empty.json()["groups"] == []


async def test_a_second_exchange_cannot_extend_a_short_group_lifetime() -> None:
    async with service(**GROUP_MODE, token_ttl_seconds=40) as api:
        start = api.clock.now()
        token = api.issuer.sign(
            "erin", now=start.timestamp(), expires_in=1800, company={"teams/lake": [PLATFORM_GROUP]}
        )
        for elapsed in (0, 30, 40):
            api.clock.advance(start + timedelta(seconds=elapsed) - api.clock.now())
            response = await api.client.post("/api/v1/auth/exchange", json={"company_token": token})
            if elapsed == 40:
                assert response.status_code == 401
            else:
                expiry = datetime.fromisoformat(response.raise_for_status().json()["expires_at"])
                assert expiry == start + timedelta(seconds=40)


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
        assert (await api.client.get("/api/v1/platform/grants", headers=actual)).json()[
            "ldap_groups"
        ] == []
        platform = "/api/v1/platform/user-grants"
        assert (await api.client.get(platform, headers=actual)).json() == [
            {"scope": "platform", "role": "platform_admin", "user_id": str(admin)}
        ]
        protected = await api.client.delete(f"{platform}/platform_admin/{admin}", headers=actual)
        assert protected.status_code == 422
        wrong_scope = await api.client.put(
            f"/api/v1/catalogs/solar/user-grants/reader/{admin}", headers=actual
        )
        assert wrong_scope.status_code == 422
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
    body["expected_version"] = first["version"]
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


async def test_preview_and_publish_guard_the_exact_reviewed_version(seeded_api: Service) -> None:
    api = seeded_api.client
    writer = await seeded_api.headers("bob")
    reader = await seeded_api.headers("erin")
    path = "/api/v1/organizations/helio/schemas"
    document = {"type": "object", "properties": {"epoch": {"type": "integer", "const": 2**64 + 1}}}
    body = {"name": "events", "document": document}
    assert (await api.post(path + "/preview", headers=reader, json=body)).status_code == 403
    preview = (await api.post(path + "/preview", headers=writer, json=body)).json()
    assert preview["latest_id"] is None
    assert preview["comparison"] == {
        "previous": None,
        "current": 1,
        "items": [],
        "truncated": False,
    }
    assert preview["resolved"] == {**document, "required": []}
    assert (await api.get(path, headers=reader)).json()["items"] == []
    first = (await api.post(path, headers=writer, json=body)).json()
    assert first["document"] == document and first["extends_id"] is None
    revision = {**body, "expected_version": 1, "document": {"type": "object"}}
    review = (await api.post(path + "/preview", headers=writer, json=revision)).json()
    assert review["latest_id"] == first["id"]
    assert str(2**64 + 1) in review["comparison"]["items"][0]["before"]
    second = (await api.post(path, headers=writer, json=revision)).json()
    assert second["id"] != first["id"] and second["version"] == 2
    for url in [path, path + "/preview"]:
        stale = await api.post(url, headers=writer, json=revision)
        assert stale.status_code == 412 and stale.json()["context"]["current_version"] == 2
        assert (await api.post(url, headers=writer, json=body)).status_code == 412
        for invalid in [-1, True, "2", None]:
            bad = await api.post(url, headers=writer, json={**body, "expected_version": invalid})
            assert bad.status_code == 422
    assert (await api.get(path, headers=reader)).json()["items"] == [second, first]


async def test_only_platform_publishers_can_preview_platform_versions(seeded_api: Service) -> None:
    api = seeded_api.client
    admin = await seeded_api.headers("alice")
    org = await seeded_api.headers("bob")
    path = "/api/v1/platform/schemas"
    proposal = {"name": "huron-base", "expected_version": 1, "document": {"type": "object"}}
    assert (await api.post(path + "/preview", headers=org, json=proposal)).status_code == 403
    preview = (await api.post(path + "/preview", headers=admin, json=proposal)).json()
    assert preview["comparison"]["current"] == 2
    assert preview["catalogs"] == 1
    assert (await api.post(path, headers=admin, json=proposal)).status_code == 201
    assert (await api.post(path, headers=admin, json=proposal)).status_code == 412


async def test_discovery_rechecks_both_catalogs_drafts_facets_and_suggestions() -> None:
    async with service(polaris_enabled=True) as api:
        await api.headers("alice")
        reader = await api.headers("erin")
        lake = api.runtime.lake
        data = await survey(lake)
        url = "/api/v1/search?org=earth&facets=true&drafts=true&q=flight&limit=2"
        first = (await api.client.get(url, headers=reader)).json()
        assert first["facets"] == {"asset": 4, "collection": 2}
        token = first["next_cursor"]
        edge = f"/api/v1/relationships/{data.edge}"
        assert (await api.client.get(edge, headers=reader)).status_code == 200
        suggest = "/api/v1/search/suggestions?org=earth&q=aard"
        assert (await api.client.get(suggest, headers=reader)).json()["items"][0]["id"] == str(
            data.summary.id
        )
        await withdraw(lake)
        assert (await api.client.get(edge, headers=reader)).status_code == 404
        assert (await api.client.get(url + "&cursor=" + token, headers=reader)).status_code == 400
        assert not (await api.client.get(suggest, headers=reader)).json()["items"]
        fresh = (await api.client.get(url, headers=reader)).json()
        assert len(fresh["items"]) == 2 and fresh["facets"] == {"asset": 3, "collection": 1}
        assert (
            await api.client.get(url + "&type=asset&label=site=missing", headers=reader)
        ).json()["items"] == []
        assets = (await api.client.get(url + "&type=asset&label=site=loft", headers=reader)).json()
        assert assets["facets"] == {"asset": 2}
        assert {(row["asset_kind"], row["level"]) for row in assets["items"]} == {
            ("icechunk", "original"),
            ("icechunk", "calibrated"),
        }
        fields = "/api/v1/search?org=earth&type=asset&q=infrared"
        assert len((await api.client.get(fields, headers=reader)).json()["items"]) == 3
        unrelated = await api.client.get(f"{fields}&schema_id={uuid.uuid4()}", headers=reader)
        assert unrelated.status_code == 200 and not unrelated.json()["items"]
        link = await lake.bindings.get(PLATFORM_ADMIN, "north", "lab")
        await lake.bindings.unlink(PLATFORM_ADMIN, "north", link.fingerprint(), "lab")
        only = (await api.client.get(fields, headers=reader)).json()
        assert [row["id"] for row in only["items"]] == [str(data.original.id)]
        await lake.collections.delete(
            PLATFORM_ADMIN, uuid.UUID(data.original.reference), data.original.revision
        )
        assert not (await api.client.get(fields, headers=reader)).json()["items"]


async def test_discovery_rejects_malformed_and_cross_organization_filters(
    seeded_api: Service,
) -> None:
    lake = seeded_api.runtime.lake
    for query in [Query("helio", "invalid\0value"), Query("helio", "w" * 201)]:
        with pytest.raises(Invalid):
            await lake.discovery.search(PLATFORM_ADMIN, query)
    await lake.organizations.create(PLATFORM_ADMIN, "elsewhere")
    with pytest.raises(Invalid):
        await lake.discovery.search(PLATFORM_ADMIN, Query("elsewhere", catalog="heliophysics"))
    admin = await seeded_api.headers("alice")
    path = "/api/v1/search?org=helio"
    broken = encode_cursor(["wrong", False, "x", "collection", "id"])
    assert (
        await seeded_api.client.get(path + "&cursor=" + broken, headers=admin)
    ).status_code == 400
    for param in ("q=!!!", "schema_id=" + str(uuid.uuid4())):
        assert (await seeded_api.client.get(path + "&" + param, headers=admin)).json()[
            "items"
        ] == []
