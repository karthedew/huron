"""Conditional catalog updates through the application boundary."""

import pytest

from tests.support.api import Service

URL = "/api/v1/catalogs/heliophysics"


async def test_schema_preview_rejects_a_stale_catalog_tag_without_recording_a_change(
    seeded_api: Service,
) -> None:
    client = seeded_api.client
    admin = await seeded_api.headers("carol")
    before = await client.get(URL, headers=admin)
    stale = {**admin, "If-Match": before.headers["etag"]}
    edited = await client.patch(URL, headers=stale, json={"description": "Reviewed"})
    assert edited.status_code == 200
    log = await client.get(URL + "/log", headers=admin)
    body = {"schema_id": before.json()["schema"]["id"]}
    url = URL + "/schema?preview=true"
    denied = await client.put(url, headers=stale, json=body)
    assert denied.status_code == 412
    current = {**admin, "If-Match": edited.headers["etag"]}
    preview = await client.put(url, headers=current, json=body)
    assert preview.status_code == 200
    assert preview.json()["assigned"]["version"] == edited.json()["version"] + 1
    assert (await client.get(URL, headers=admin)).headers["etag"] == edited.headers["etag"]
    assert (await client.get(URL + "/log", headers=admin)).json() == log.json()


async def test_catalog_edits_preserve_identity_and_reject_an_old_revision(
    seeded_api: Service,
) -> None:
    client = seeded_api.client
    admin = await seeded_api.headers("carol")
    before = await client.get(URL, headers=admin)
    tagged = {**admin, "If-Match": before.headers["etag"]}
    unchanged = await client.patch(
        URL, headers=tagged, json={"display_name": before.json()["display_name"]}
    )
    assert unchanged.status_code == 200
    assert unchanged.json() == before.json()
    assert unchanged.headers["etag"] == before.headers["etag"]
    renamed = await client.patch(URL, headers=tagged, json={"display_name": "Observations"})
    assert renamed.status_code == 200
    assert renamed.json() == {
        **before.json(),
        "display_name": "Observations",
        "version": before.json()["version"] + 1,
    }
    assert renamed.headers["etag"] != before.headers["etag"]
    assert (
        await client.patch(URL, headers=tagged, json={"description": "stale"})
    ).status_code == 412
    for actor, value in [("bob", "Fresh"), ("alice", "")]:
        response = await client.patch(
            URL,
            headers=await seeded_api.headers(actor, **{"If-Match": renamed.headers["etag"]}),
            json={"description": value},
        )
        assert response.status_code == 200
        assert response.json()["description"] == value
        assert response.json()["display_name"] == "Observations"
        renamed = response
    log = await client.get(URL + "/log", headers=admin)
    assert log.json()["items"][0]["action"] == "catalog.update"


async def test_catalog_edit_needs_one_strong_tag_and_administrator(seeded_api: Service) -> None:
    client = seeded_api.client
    admin = await seeded_api.headers("carol")
    tag = (await client.get(URL, headers=admin)).headers["etag"]
    for header in ({}, {"If-Match": "*"}, {"If-Match": "W/" + tag}, {"If-Match": tag + ", " + tag}):
        response = await client.patch(
            URL, headers={**admin, **header}, json={"description": "changed"}
        )
        assert response.status_code == 428
    for actor, status in [("dave", 403), ("erin", 403), ("mallory", 404)]:
        response = await client.patch(
            URL,
            headers=await seeded_api.headers(actor, **{"If-Match": tag}),
            json={"description": "denied"},
        )
        assert response.status_code == status
    assert (await client.get(URL, headers=admin)).headers["etag"] == tag


@pytest.mark.parametrize(
    "data",
    [{}, {"display_name": " "}, {"description": None}, {"name": "moved", "description": "changed"}],
)
async def test_catalog_edits_reject_invalid_changes(
    seeded_api: Service, data: dict[str, object]
) -> None:
    client = seeded_api.client
    admin = await seeded_api.headers("bob")
    before = await client.get(URL, headers=admin)
    response = await client.patch(
        URL, headers={**admin, "If-Match": before.headers["etag"]}, json=data
    )
    assert response.status_code == 422
    assert (await client.get(URL, headers=admin)).json() == before.json()
