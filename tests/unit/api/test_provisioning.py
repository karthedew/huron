"""Conditional provisioning requests at the management boundary."""

from dataclasses import asdict
from datetime import timedelta
from uuid import UUID, uuid4

import pytest

from tests.support.api import Service, service

CAT = "/api/v1/catalogs/heliophysics"
PARENT = CAT + "/namespaces/solar-wind"
URL = PARENT + "/provision"
TARGET = {
    "deployment": "lab",
    "realm": "HURON",
    "catalog": "wind",
    "identity": "catalog1",
    "namespace": [],
}
CREATE = {"kind": "namespace", "name": "new.1"}


async def test_discovery_alone_cannot_reserve_a_child(seeded_api: Service) -> None:
    async with service(store=seeded_api.runtime.store, polaris_enabled=True) as api:
        admin = await api.headers("carol")
        headers = await _link(api, admin)
        c = api.client
        log = await c.get(CAT + "/log", headers=admin)
        assert log.status_code == 200
        assert (await c.post(URL, headers=headers, json=CREATE)).status_code == 409
        assert (await c.get(URL, headers=admin)).json()["items"] == []
        assert (await c.get(CAT + "/log", headers=admin)).json() == log.json()
        status = (await c.get(CAT + "/hierarchy?path=solar-wind", headers=admin)).json()
        assert status["linked"] and status["can_provision"] and not status["provision_enabled"]


async def test_only_an_authorized_conditional_request_can_reserve_a_child(
    seeded_api: Service,
) -> None:
    async with service(
        store=seeded_api.runtime.store, polaris_enabled=True, polaris_provisioning_enabled=True
    ) as api:
        c = api.client
        admin = await api.headers("carol")
        for role, code in [("mallory", 404), ("erin", 403)]:
            headers = await api.headers(role, **{"If-Match": '"old"'})
            assert (await c.post(URL, headers=headers, json=CREATE)).status_code == code
            assert (await c.get(URL + "/" + str(uuid4()), headers=headers)).status_code == code
        assert (await c.post(URL, headers=admin, json=CREATE)).status_code == 428
        stale = {**admin, "If-Match": '"old"'}
        assert (await c.post(URL, headers=stale, json=CREATE)).status_code == 412
        assert (await seeded_api.client.post(URL, headers=stale, json=CREATE)).status_code == 409
        current = await c.get(PARENT + "/binding", headers=admin)
        unlinked = {**admin, "If-Match": current.headers["etag"]}
        assert (await c.post(URL, headers=unlinked, json=CREATE)).status_code == 409
        for bad in ("", "..", "..\\temp", "bad/name", "α" * 513, "\u0000", "bad?name"):
            response = await c.post(URL, headers=admin | stale, json=dict(CREATE, name=bad))
            assert response.status_code == 422
        for change in (
            {"location": "file:///tmp/path"},
            {"kind": "iceberg"},
            {"receipt": "anything"},
        ):
            assert (await c.post(URL, headers=stale, json=CREATE | change)).status_code == 422


async def test_pending_requests_survive_disablement_and_cancel_without_a_remote_call(
    seeded_api: Service,
) -> None:
    store = seeded_api.runtime.store
    async with service(store=store, polaris_enabled=True, polaris_provisioning_enabled=True) as api:
        c = api.client
        admin = await api.headers("carol")
        headers = await _link(api, admin)
        created = await c.post(URL, headers=headers, json=CREATE)
        assert created.status_code == 202
        value = created.json()
        assert value == dict(
            CREATE, id=value["id"], state="pending", observed="unknown", revision=1
        )
        item = URL + "/" + value["id"]
        status = CAT + "/hierarchy?path=solar-wind"
        assert (await c.get(status, headers=admin)).json()["provision_enabled"]
        for polaris, provision in [(False, False), (False, True), (True, False)]:
            async with service(
                store=store, polaris_enabled=polaris, polaris_provisioning_enabled=provision
            ) as disabled:
                client = disabled.client
                state = (await client.get(status, headers=admin)).json()
                assert state["linked"] and state["can_provision"] and not state["provision_enabled"]
                other = dict(CREATE, name="other")
                assert (await client.post(URL, headers=headers, json=other)).status_code == 409
                assert (await client.delete(item, headers=headers)).status_code == 409
                old = await client.get(item, headers=admin)
                assert old.json() == value and "no-store" in old.headers["cache-control"]
                assert (await client.get(URL, headers=admin)).json()["items"] == [value]
        assert (await c.post(item + "/retry", headers=headers)).status_code == 409
        assert (await c.delete(item, headers=admin)).status_code == 428
        cancelled = await c.delete(item, headers=headers)
        assert cancelled.json() == dict(value, state="cancelled")
        assert (await c.delete(item, headers=headers)).status_code == 409
        assert (await c.get(URL + "/" + str(uuid4()), headers=admin)).status_code == 404
        rows = await seeded_api.client.get(URL, headers=admin)
        assert rows.json()["items"] == [cancelled.json()]
        assert "no-store" in rows.headers["cache-control"]
        again = await c.post(URL, headers=headers, json=CREATE)
        assert again.status_code == 202 and again.json()["id"] != value["id"]


@pytest.mark.parametrize(
    ("company_ttl", "huron_ttl", "seconds"), [(60, 3600, 60), (1800, 3600, 900), (1800, 40, 40)]
)
async def test_only_the_verified_token_expiry_sets_the_group_request_deadline(
    seeded_api: Service,
    company_ttl: int,
    huron_ttl: int,
    seconds: int,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Reject submission of a deadline and persist only the verified expiry and actor."""
    async with service(
        store=seeded_api.runtime.store,
        authorization_revision=2,
        authorization_mode="oidc_groups",
        groups_pointer="/groups",
        group_directory_url="",
        token_ttl_seconds=huron_ttl,
        polaris_enabled=True,
        polaris_provisioning_enabled=True,
    ) as api:
        issued = api.clock.now()
        token = await api.token("carol", groups=["helio-catalog-admins"], expires_in=company_ttl)
        api.clock.advance(timedelta(seconds=5))
        headers = await _link(api, {"Authorization": f"Bearer {token}"})
        forged = dict(CREATE, group_deadline="2099-01-01T00:00:00Z")
        assert (await api.client.post(URL, headers=headers, json=forged)).status_code == 422
        response = await api.client.post(URL, headers=headers, json=CREATE)
        assert response.status_code == 202
        assert "group_deadline" not in response.text and token not in response.text
        events = await api.client.get(CAT + "/log", headers=headers)
        assert events.status_code == 200 and token not in events.text and token not in caplog.text
        async with api.runtime.store.transaction() as tx:
            row = await tx.provision.get(UUID(response.json()["id"]))
            assert row is not None and token not in str(asdict(row))
            assert row.actor.group_deadline == issued + timedelta(seconds=seconds)


async def _link(api: Service, admin: dict[str, str]) -> dict[str, str]:
    for url, body in (
        (CAT, TARGET),
        (PARENT, dict(TARGET, identity="one", namespace=["space"])),
    ):
        current = await api.client.get(url + "/binding", headers=admin)
        tag = {**admin, "If-Match": current.headers["etag"]}
        result = await api.client.put(url + "/binding", headers=tag, json=body)
        assert result.status_code == 200
    return {**admin, "If-Match": result.headers["etag"]}
