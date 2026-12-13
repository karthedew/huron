"""Assign and clear exact registry versions through the public collection routes."""

from tests.support.api import Service


async def test_pin_and_override_validate_together_without_relaxing_the_catalog(
    seeded_api: Service,
) -> None:
    c = seeded_api.client
    admin = await seeded_api.headers("alice")
    writer = await seeded_api.headers("dave")
    base = (await c.get("/api/v1/platform/schemas", headers=admin)).json()["items"][0]["id"]
    registry = "/api/v1/organizations/helio/schemas"
    catalog = "/api/v1/catalogs/heliophysics"
    document = {"type": "object", "properties": {"title": {"type": "string", "minLength": 5}}}
    required = (
        await c.post(
            registry,
            headers=admin,
            json={"name": "strict", "extends_id": base, "document": document},
        )
    ).json()
    assert (
        await c.put(f"{catalog}/schema", headers=admin, json={"schema_id": required["id"]})
    ).status_code == 200
    document = {
        "type": "object",
        "properties": {"orbit": {"type": "integer", "minimum": 1}},
        "required": ["orbit"],
    }
    entry = {"name": "orbits", "extends_id": base, "document": document}
    pin = (await c.post(registry, headers=admin, json=entry)).json()["id"]
    listing = f"{catalog}/namespaces/solar-wind/collections"
    draft = (await c.post(listing, headers=writer, json={"name": "run", "schema_id": pin})).json()
    assert draft["schema_id"] == pin and draft["schema"]["version"] == 1
    path = "/api/v1/collections/" + draft["id"]
    published = await c.post(registry, headers=admin, json={**entry, "expected_version": 1})
    assert published.json()["version"] == 2
    override = {"type": "object", "properties": {"orbit": {"type": "integer"}}}
    response = await c.patch(
        path,
        headers={**writer, "If-Match": '"1"'},
        json={
            "schema_override": override,
            "metadata": {"title": "X", "description": "science", "orbit": 0},
        },
    )
    assert {p["rule"] for p in response.json()["problems"]} == {"minLength", "minimum"}
    assert response.json()["schema"]["id"] == pin
    assert (
        await c.patch(
            path,
            headers={**writer, "If-Match": '"2"'},
            json={"metadata": {"title": "Orbit 1", "orbit": 1}},
        )
    ).status_code == 200
    assert (
        await c.post(path + "/activate", headers={**writer, "If-Match": '"3"'})
    ).status_code == 200
    before = (await c.get(path + "/log", headers=writer)).json()
    rejected = await c.patch(
        path,
        headers={**writer, "If-Match": '"4"'},
        json={"schema_id": None, "metadata": {"title": "X"}},
    )
    assert rejected.json()["code"] == "METADATA_INVALID"
    stale = await c.patch(path, headers={**writer, "If-Match": '"3"'}, json={"schema_id": None})
    assert stale.status_code == 412
    assert (await c.get(path + "/log", headers=writer)).json() == before
    assert (await c.get(path, headers=writer)).json()["schema_id"] == pin
    cleared = (
        await c.patch(path, headers={**writer, "If-Match": '"4"'}, json={"schema_id": None})
    ).json()
    assert cleared["schema_id"] is None and cleared["schema"]["id"] == required["id"]
    assert cleared["version"] == 5 and cleared["schema_override"] == override
    event = (await c.get(path + "/log", headers=writer)).json()["items"][0]
    assert event["action"] == "collection.assign_schema" and event["detail"]["schema_id"] is None


async def test_foreign_schema_cannot_be_assigned_even_by_a_platform_admin(
    seeded_api: Service,
) -> None:
    c = seeded_api.client
    admin = await seeded_api.headers("alice")
    assert (
        await c.post("/api/v1/organizations", headers=admin, json={"name": "other"})
    ).status_code == 201
    base = (await c.get("/api/v1/platform/schemas", headers=admin)).json()["items"][0]["id"]
    foreign = (
        await c.post(
            "/api/v1/organizations/other/schemas",
            headers=admin,
            json={"name": "foreign", "extends_id": base, "document": {"type": "object"}},
        )
    ).json()["id"]
    listing = "/api/v1/catalogs/heliophysics/namespaces/solar-wind/collections"
    assert (
        await c.post(listing, headers=admin, json={"name": "run", "schema_id": foreign})
    ).json()["code"] == "SCHEMA_SCOPE"
    created = (await c.post(listing, headers=admin, json={"name": "run"})).json()
    path = "/api/v1/collections/" + created["id"]
    rejected = await c.patch(
        path, headers={**admin, "If-Match": '"1"'}, json={"schema_id": foreign}
    )
    assert rejected.json()["code"] == "SCHEMA_SCOPE"
    assert (await c.get(path, headers=admin)).json()["version"] == 1
