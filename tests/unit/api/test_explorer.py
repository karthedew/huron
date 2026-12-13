"""The explorer exposes the same visible resources as the browse pages."""

import pytest

from tests.support.api import Service
from tests.support.catalog import catalog, namespace

BASE = "/api/v1/catalogs/heliophysics"
TREE = BASE + "/explorer"
LIST = BASE + "/namespaces/solar-wind/collections"


async def test_explorer_omits_metadata_and_preserves_draft_visibility(seeded_api: Service) -> None:
    c = seeded_api.client
    writer = await seeded_api.headers("dave")
    reader = await seeded_api.headers("erin")
    for name in ("run2", "run1"):
        body = {"name": name, "metadata": {"title": "not in a tree"}}
        assert (await c.post(LIST, headers=writer, json=body)).status_code == 201
    for headers, empty in ((writer, False), (reader, True)):
        tree = (await c.get(TREE, headers=headers)).json()
        assert tree["catalog"] == (await c.get(BASE, headers=headers)).json()
        assert tree["choices"] == [{"name": "heliophysics", "display_name": "heliophysics"}]
        assert tree["more_catalogs"] is False
        assert tree["root"]["namespaces"] == [
            {"path": "solar-wind", "name": "solar-wind", "empty": empty}
        ]
        assert tree["root"]["collections"] == []
    folder = TREE + "/solar-wind"
    expected = {
        "namespaces": [],
        "namespaces_next": None,
        "collections": [],
        "collections_next": None,
    }
    assert (await c.get(folder, headers=reader)).json() == expected
    page = (await c.get(folder + "?limit=1", headers=writer)).json()
    assert page == {
        **expected,
        "collections": ["run1"],
        "collections_next": page["collections_next"],
    }
    assert page["collections_next"]
    after = await c.get(LIST, params={"cursor": page["collections_next"]}, headers=writer)
    assert [item["name"] for item in after.json()["items"]] == ["run2"]
    assert (await c.get(folder, headers=writer)).json()["collections"] == ["run1", "run2"]
    admin = await seeded_api.headers("bob")
    revoked = await c.put(BASE + "/grants/contributor", json={"ldap_groups": []}, headers=admin)
    assert revoked.is_success
    assert (await c.get(folder, headers=writer)).status_code == 404


@pytest.mark.parametrize("path", [TREE, TREE + "/solar-wind"])
async def test_explorer_requires_a_visible_catalog(seeded_api: Service, path: str) -> None:
    c = seeded_api.client
    assert (await c.get(path)).status_code == 401
    assert (await c.get(path, headers=await seeded_api.headers("mallory"))).status_code == 404


async def test_explorer_rejects_invalid_limits_and_missing_parents(seeded_api: Service) -> None:
    c = seeded_api.client
    headers = await seeded_api.headers("erin")
    for limit in (0, 51):
        assert (await c.get(f"{TREE}/solar-wind?limit={limit}", headers=headers)).status_code == 422
    assert (await c.get(TREE + "/hidden", headers=headers)).status_code == 404


async def test_explorer_limits_choices_and_continues_in_namespace_browse(
    seeded_api: Service,
) -> None:
    """A selected catalog may fall beyond the first hundred choices."""
    async with seeded_api.runtime.store.transaction() as tx:
        org = await tx.organizations.get_by_name("helio")
        cat = await tx.catalogs.get_by_name("heliophysics")
        assert org and cat
        for i in range(100):
            await tx.catalogs.insert(catalog(org, cat.schema_id, f"aaa{i:02}"))
        for i in range(50):
            await tx.namespaces.insert(namespace(cat, f"child{i:02}"))
    client = seeded_api.client
    headers = await seeded_api.headers("bob")
    tree = (await client.get(TREE, headers=headers)).json()
    assert tree["catalog"]["name"] == "heliophysics"
    assert tree["more_catalogs"] is True
    assert [c["name"] for c in tree["choices"]] == [f"aaa{i:02}" for i in range(100)]
    root = tree["root"]
    assert len(root["namespaces"]) == 50
    assert root["namespaces_next"]
    after = await client.get(
        BASE + "/namespaces", params={"cursor": root["namespaces_next"]}, headers=headers
    )
    assert [item["name"] for item in after.json()["items"]] == ["solar-wind"]
    reader = await seeded_api.headers("erin")
    restricted = (await client.get(TREE, headers=reader)).json()
    assert restricted["more_catalogs"] is False
    assert [c["name"] for c in restricted["choices"]] == ["heliophysics"]
