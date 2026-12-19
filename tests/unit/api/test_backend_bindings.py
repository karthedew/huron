"""Manage local Polaris links through strong entity tags."""

import pytest

from tests.support.api import Service, service

CATALOG = "/api/v1/catalogs/heliophysics"
LINK = CATALOG + "/binding"
NAMESPACE = CATALOG + "/namespaces/solar-wind"
CHILD = NAMESPACE + "/binding"
TARGET = {
    "deployment": "production",
    "realm": "research",
    "catalog": "solar-data",
    "namespace": [],
    "identity": "9007199254740993",
}
WIND = {**TARGET, "namespace": ["wind.10s"], "identity": "9007199254740995"}


async def test_existing_catalog_starts_unlinked_even_without_polaris(seeded_api: Service) -> None:
    client = seeded_api.client
    admin = await seeded_api.headers("carol")
    catalog = await client.get(CATALOG, headers=admin)
    before = await client.get(LINK, headers=admin)
    assert before.status_code == 200
    assert before.json() == {
        "catalog_id": catalog.json()["id"],
        "namespace_id": None,
        "revision": 0,
        "parent_revision": None,
        "target": None,
        "state": "unlinked",
    }
    assert before.headers["etag"].startswith('"')
    assert before.headers["etag"] != catalog.headers["etag"]
    assert "no-store" in before.headers["cache-control"]


@pytest.mark.parametrize("url,target", [(LINK, TARGET), (CHILD, WIND)])
async def test_binding_writes_need_one_strong_tag(
    seeded_api: Service, url: str, target: dict[str, object]
) -> None:
    client = seeded_api.client
    admin = await seeded_api.headers("carol")
    for values in ([], ["*"], ['W/"a"'], ['"a", "b"'], ['"a"', '"b"']):
        headers = [*admin.items(), *(("If-Match", value) for value in values)]
        for response in (
            await client.put(url, headers=headers, json=target),
            await client.delete(url, headers=headers),
        ):
            assert response.status_code == 428
            assert response.headers["content-type"] == "application/problem+json"
            assert response.json()["code"] == "PRECONDITION_REQUIRED"


@pytest.mark.parametrize("url,target", [(LINK, TARGET), (CHILD, WIND)])
async def test_inspection_and_changes_require_catalog_update_access(
    seeded_api: Service, url: str, target: dict[str, object]
) -> None:
    client = seeded_api.client
    for user, status in [(None, 401), ("mallory", 404), ("erin", 403), ("dave", 403)]:
        auth = await seeded_api.headers(user) if user else {}
        tagged = {**auth, "If-Match": '"old"'}
        for response in (
            await client.get(url, headers=auth),
            await client.put(url, headers=tagged, json=target),
            await client.delete(url, headers=tagged),
        ):
            assert response.status_code == status
            assert "solar-data" not in response.text


async def test_catalog_link_preserves_identity_and_unlink_invalidates_old_tags(
    seeded_api: Service,
) -> None:
    async with service(store=seeded_api.runtime.store, polaris_enabled=True) as api:
        client = api.client
        admin = await api.headers("carol")
        before = await client.get(LINK, headers=admin)
        first = {**admin, "If-Match": before.headers["etag"]}
        linked = await client.put(LINK, headers=first, json=TARGET)
        assert linked.status_code == 200
        assert linked.json() == {
            **before.json(),
            "target": TARGET,
            "state": "unverified",
            "revision": 1,
        }
        assert "no-store" in linked.headers["cache-control"]
        assert (await client.delete(LINK, headers=first)).status_code == 412
        current = {**admin, "If-Match": linked.headers["etag"]}
        revised = {**TARGET, "catalog": "another"}
        assert (await client.put(LINK, headers=current, json=revised)).status_code == 409
        disabled = seeded_api.client
        assert (await disabled.get(LINK, headers=admin)).json() == linked.json()
        assert (await disabled.delete(LINK, headers=current)).status_code == 409
        unlinked = await client.delete(LINK, headers=current)
        assert unlinked.status_code == 200
        assert unlinked.json() == {**before.json(), "revision": 2}
        assert (await client.put(LINK, headers=first, json=TARGET)).status_code == 412
        assert (await client.get(LINK, headers=admin)).headers["etag"] == unlinked.headers["etag"]


async def test_namespace_link_checks_the_parent_and_preserves_a_dotted_native_name(
    seeded_api: Service,
) -> None:
    async with service(store=seeded_api.runtime.store, polaris_enabled=True) as api:
        client = api.client
        admin = await api.headers("bob")
        namespace = await client.get(NAMESPACE, headers=admin)
        prior = await client.get(CHILD, headers=admin)
        stale = {**admin, "If-Match": prior.headers["etag"]}
        catalog = await client.get(LINK, headers=admin)
        parent = {**admin, "If-Match": catalog.headers["etag"]}
        linked = await client.put(LINK, headers=parent, json=TARGET)
        assert linked.status_code == 200
        assert (await client.put(CHILD, headers=stale, json=WIND)).status_code == 412
        before = await client.get(CHILD, headers=admin)
        assert before.json()["namespace_id"] == namespace.json()["id"]
        assert before.json()["parent_revision"] == 1
        tagged = {**admin, "If-Match": before.headers["etag"]}
        foreign = {**WIND, "realm": "elsewhere"}
        assert (await client.put(CHILD, headers=tagged, json=foreign)).status_code == 409
        child = await client.put(CHILD, headers=tagged, json=WIND)
        assert child.status_code == 200
        assert child.json()["target"] == WIND
        assert (await client.get(CHILD, headers=admin)).json() == child.json()
        parent = {**admin, "If-Match": linked.headers["etag"]}
        assert (await client.delete(LINK, headers=parent)).status_code == 409
        removed = await client.delete(CHILD, headers={**admin, "If-Match": child.headers["etag"]})
        assert removed.status_code == 200
        assert removed.json() == {**before.json(), "revision": 2}
        assert "no-store" in removed.headers["cache-control"]
        assert (await client.get(LINK, headers=admin)).json() == linked.json()


async def test_malformed_targets_cannot_create_a_claim_or_supply_credentials(
    seeded_api: Service,
) -> None:
    async with service(store=seeded_api.runtime.store, polaris_enabled=True) as api:
        client = api.client
        admin = await api.headers("carol")
        before = await client.get(LINK, headers=admin)
        tagged = {**admin, "If-Match": before.headers["etag"]}
        for body in (
            {},
            {**TARGET, "credential": "never-return"},
            {**TARGET, "identity": 9007199254740993},
            {**TARGET, "namespace": "a.b"},
            {**TARGET, "realm": ""},
            {**TARGET, "catalog": " "},
            {**TARGET, "namespace": ["a"] * 17},
            WIND,
        ):
            response = await client.put(LINK, headers=tagged, json=body)
            assert response.status_code == 422
            assert "never-return" not in response.text
        assert (await client.get(LINK, headers=admin)).headers["etag"] == before.headers["etag"]


async def test_competing_catalog_gets_a_conflict_without_the_owner_name(
    seeded_api: Service,
) -> None:
    async with service(store=seeded_api.runtime.store, polaris_enabled=True) as api:
        client = api.client
        admin = await api.headers("alice")
        created = await client.post(
            "/api/v1/organizations/helio/catalogs", headers=admin, json={"name": "private-data"}
        )
        assert created.status_code == 201
        other = "/api/v1/catalogs/private-data/binding"
        before = await client.get(other, headers=admin)
        tagged = {**admin, "If-Match": before.headers["etag"]}
        assert (await client.put(other, headers=tagged, json=TARGET)).status_code == 200
        local = await api.headers("carol")
        available = await client.get(LINK, headers=local)
        current = {**local, "If-Match": available.headers["etag"]}
        conflict = await client.put(LINK, headers=current, json=TARGET)
        assert conflict.status_code == 409
        assert created.json()["id"] not in conflict.text
        assert "private-data" not in conflict.text
        assert (await client.get(LINK, headers=local)).json() == available.json()
