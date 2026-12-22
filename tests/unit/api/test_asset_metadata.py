"""Immutable asset descriptions and relationship assertions over HTTP."""

import pytest

from tests.support.api import Service, service

CATALOG = "/api/v1/catalogs/heliophysics"
NAMESPACE = CATALOG + "/namespaces/solar-wind"
FIELDS = {"title": "urn:science:title"}
RECORD_ID = "0192b6a0-0000-7000-8000-000000000001"
RELATIONSHIPS = "/api/v1/relationships"
META = {"title": "Flight 1", "description": "Magnetic field observations"}


async def test_hierarchy_reports_features_without_exposing_a_native_target(
    seeded_api: Service,
) -> None:
    client = seeded_api.client
    url = CATALOG + "/hierarchy"
    for bad in (
        url + "?path=%00",
        CATALOG + "/namespaces/x..y/assets",
        "/api/v1/catalogs/a.b/hierarchy",
    ):
        assert (await client.get(bad, headers=await seeded_api.headers("carol"))).status_code == 422
    path = "?path=solar-wind"
    admin = await seeded_api.headers("carol")
    response = await client.get(url, headers=admin)
    assert response.status_code == 200
    assert response.json() == dict(
        linked=False,
        native_enabled=False,
        provision_enabled=False,
        can_manage=True,
        can_link=True,
        can_provision=False,
    )
    assert "no-store" in response.headers["cache-control"]
    assert (await client.get(url + "?path=missing", headers=admin)).status_code == 404
    assert (
        await client.get(url + path, headers=await seeded_api.headers("mallory"))
    ).status_code == 404
    async with service(store=seeded_api.runtime.store, polaris_enabled=True) as api:
        await _link_namespace(api)
        for role, manage in [("carol", True), ("erin", False)]:
            response = await api.client.get(url + path, headers=await api.headers(role))
            assert response.json() == dict(
                linked=True,
                native_enabled=False,
                provision_enabled=False,
                can_manage=manage,
                can_link=manage,
                can_provision=manage,
            )
        assert (
            await api.client.get(NAMESPACE + "/provision", headers=await api.headers("erin"))
        ).status_code == 403


async def test_mapping_versions_stay_bound_to_the_reviewed_schema(seeded_api: Service) -> None:
    client = seeded_api.client
    admin = await seeded_api.headers("alice")
    schema = (await client.get(CATALOG, headers=admin)).json()["schema"]["id"]
    url = f"/api/v1/schemas/{schema}/mappings"
    reader = await seeded_api.headers("erin")
    denied = await client.post(url, headers=reader, json={"fields": FIELDS})
    assert denied.status_code == 403
    for bad in ({"created_by": "me"}, {"expected_version": False}):
        invalid = await client.post(url, headers=admin, json={"fields": FIELDS, **bad})
        assert invalid.status_code == 422
    first = await client.post(url, headers=admin, json={"fields": FIELDS})
    assert first.status_code == 201
    original = first.json()
    assert original["created_by"] == "alice"
    assert original["schema_id"] == schema
    assert original["fields"] == FIELDS
    assert original["version"] == 1
    revised = {"fields": {"description": "urn:science:abstract"}}
    assert (await client.post(url, headers=admin, json=revised)).status_code == 412
    second = await client.post(url, headers=admin, json={**revised, "expected_version": 1})
    assert second.status_code == 201
    assert second.json()["version"] == 2
    assert second.json()["id"] != original["id"]
    page = (await client.get(url + "?limit=1", headers=reader)).json()
    assert page["items"] == [second.json()]
    more = await client.get(url, params={"cursor": page["next_cursor"]}, headers=reader)
    assert more.json() == dict(items=[original], next_cursor=None)
    for token in ("broken", "WzEsMSwyXQ"):
        assert (await client.get(url, params={"cursor": token}, headers=reader)).status_code == 400
    previous = await client.get(f"/api/v1/mappings/{original['id']}", headers=admin)
    assert previous.json() == original
    assert "no-store" in previous.headers["cache-control"]


async def test_collection_and_native_asset_inputs_are_separate(seeded_api: Service) -> None:
    client = seeded_api.client
    admin = await seeded_api.headers("carol")
    file_url = f"/api/v1/collections/{RECORD_ID}/assets"
    native_url = NAMESPACE + "/assets"
    common = {"mapping_id": RECORD_ID, "level": "original"}
    native = {
        **common,
        "kind": "icechunk",
        "namespace_id": RECORD_ID,
        "revision": 1,
        "reference": "observations",
        "metadata": {},
    }
    for url, body in (
        (file_url, {**common, "expected_version": 1, "metadata": {}}),
        (file_url, {**common, "expected_version": True}),
        (native_url, {**native, "kind": "collection"}),
        (native_url, {**native, "revision": 0}),
        (native_url, {**native, "credential": "not-accepted"}),
        (native_url, {**native, "native_schema": {}}),
    ):
        rejected = await client.post(url, headers=admin, json=body)
        assert rejected.status_code == 422
        assert "not-accepted" not in rejected.text
    assert (await client.get(f"/api/v1/assets/{RECORD_ID}")).status_code == 401


async def test_callers_cannot_choose_an_author_or_omit_evidence(seeded_api: Service) -> None:
    client = seeded_api.client
    admin = await seeded_api.headers("carol")
    assertion = {
        "source_id": RECORD_ID,
        "target_id": "0192b6a0-0000-7000-8000-000000000002",
        "relation": "equivalent",
    }
    for values in (
        {},
        {"evidence": ""},
        {"evidence": "reviewed", "created_by": "alice"},
        {"evidence": "reviewed", "relation": "alias"},
    ):
        response = await client.post(RELATIONSHIPS, json={**assertion, **values}, headers=admin)
        assert response.status_code == 422
    assert (await client.get(f"{RELATIONSHIPS}/{RECORD_ID}")).status_code == 401


@pytest.mark.parametrize(
    "kind,level,relation",
    [("icechunk", "original", "equivalent"), ("iceberg", "summary", "related")],
)
async def test_unlinking_hides_the_assertion_but_keeps_the_collection_visible(
    seeded_api: Service, kind: str, level: str, relation: str
) -> None:
    async with service(store=seeded_api.runtime.store, polaris_enabled=True) as api:
        client = api.client
        owner = await api.headers("alice")
        admin = await api.headers("carol")
        reader = await api.headers("erin")
        schema = (await client.get(CATALOG, headers=owner)).json()["schema"]["id"]
        mappings = f"/api/v1/schemas/{schema}/mappings"
        first = await client.post(mappings, headers=owner, json={"fields": FIELDS})
        second = await client.post(
            mappings, headers=owner, json={"fields": FIELDS, "expected_version": 1}
        )
        original = await _capture_file(api, first.json()["id"])
        namespace, tag = await _link_namespace(api)
        body = {
            "namespace_id": namespace,
            "revision": 1,
            "reference": "9007199254740995",
            "kind": kind,
            "level": level,
            "mapping_id": second.json()["id"],
            "metadata": META,
        }
        url = NAMESPACE + "/assets"
        stale = await client.post(url, headers=admin, json={**body, "revision": 2})
        assert stale.status_code == 412
        created = await client.post(url, headers=admin, json=body)
        assert created.status_code == 201
        analytical = created.json()
        assert all(analytical[key] == value for key, value in body.items())
        assertion = {
            "source_id": analytical["id"],
            "target_id": original,
            "relation": relation,
            "evidence": "Conversion manifest 12",
        }
        denied = await client.post(RELATIONSHIPS, headers=reader, json=assertion)
        assert denied.status_code == 403
        accepted = await client.post(RELATIONSHIPS, headers=admin, json=assertion)
        assert accepted.status_code == 201
        claim = accepted.json()
        assert claim["created_by"] == "carol"
        assert all(claim[key] == value for key, value in assertion.items())
        for key, mapping in (("source_mapping", second.json()), ("target_mapping", first.json())):
            assert claim[key] == {k: mapping[k] for k in ("id", "schema_id", "version")}
        edge = f"{RELATIONSHIPS}/{claim['id']}"
        asset = f"/api/v1/assets/{analytical['id']}"
        for path, expected in ((edge, claim), (asset, analytical)):
            visible = await client.get(path, headers=reader)
            assert visible.json() == expected
            assert "no-store" in visible.headers["cache-control"]
        edges = f"/api/v1/assets/{original}/relationships"
        assert (await client.get(edges, headers=reader)).json()["items"] == [claim]
        assert (await client.get(asset + "/location", headers=reader)).json() == dict(
            catalog="heliophysics", path="solar-wind"
        )
        page = (await client.get(url + "?limit=1", headers=reader)).json()
        assert page["items"] == [analytical]
        params = {"cursor": page["next_cursor"]}
        more = (await client.get(url, params=params, headers=reader)).json()
        assert more["items"][0]["id"] == original and more["next_cursor"] is None
        assert (await client.get(edges, params=params, headers=reader)).status_code == 400
        for hidden_path in (edges, url, asset + "/location"):
            assert (
                await client.get(hidden_path, headers=await api.headers("mallory"))
            ).status_code == 404
        removed = await client.delete(NAMESPACE + "/binding", headers={**admin, "If-Match": tag})
        assert removed.status_code == 200
        assert (await client.get(edges, headers=reader)).json() == dict(items=[], next_cursor=None)
        assert (await client.get(url, headers=reader)).json() == more
        assert (await client.get(url, headers=reader, params=params)).status_code == 400
        for path in (edge, asset):
            hidden = await client.get(path, headers=reader)
            assert hidden.status_code == 404
            assert "carol" not in hidden.text and "manifest" not in hidden.text
        assert (await client.get(f"/api/v1/assets/{original}", headers=reader)).status_code == 200


async def _capture_file(api: Service, mapping_id: str) -> str:
    client = api.client
    admin = await api.headers("carol")
    draft = await client.post(
        NAMESPACE + "/collections", headers=admin, json={"name": "flight", "metadata": META}
    )
    path = f"/api/v1/collections/{draft.json()['id']}"
    tagged = {**admin, "If-Match": draft.headers["etag"]}
    settled = await client.post(path + "/activate", headers=tagged)
    body = {"level": "original", "mapping_id": mapping_id}
    url = path + "/assets"
    stale = await client.post(url, headers=admin, json={**body, "expected_version": 1})
    assert stale.status_code == 412
    version = settled.json()["version"]
    created = await client.post(url, headers=admin, json={**body, "expected_version": version})
    assert created.status_code == 201
    record = created.json()
    assert record["kind"] == "collection" and record["revision"] == version
    assert record["metadata"] == META and record["reference"] == draft.json()["id"]
    return str(record["id"])


async def _link_namespace(api: Service) -> tuple[str, str]:
    admin = await api.headers("carol")
    target = {"deployment": "local", "realm": "research", "catalog": "meteorology"}
    for path, parts, identity in ((CATALOG, [], "catalog"), (NAMESPACE, ["lab"], "namespace")):
        url = path + "/binding"
        before = await api.client.get(url, headers=admin)
        linked = await api.client.put(
            url,
            headers={**admin, "If-Match": before.headers["etag"]},
            json={**target, "namespace": parts, "identity": identity},
        )
        assert linked.status_code == 200
    return linked.json()["namespace_id"], linked.headers["etag"]
