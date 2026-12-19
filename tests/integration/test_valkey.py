"""Check that sharing immutable schema bytes never shares permission to read them."""

import os
from uuid import uuid4

import pytest
from pydantic import SecretStr

from huron.applications.api.logs import configure_logging
from huron.core.metastore.postgres import PostgresStore
from tests.support.api import USERS, Service, service
from tests.support.postgres import truncate

pytestmark = pytest.mark.integration

GRANT = "/api/v1/catalogs/heliophysics/grants/reader"
MINIMUM = 2**60 + 1


@pytest.mark.skipif(
    not os.environ.get("HURON_TEST_VALKEY_URL"),
    reason="Set HURON_TEST_VALKEY_URL for disposable Valkey",
)
async def test_schema_hit_on_another_replica_still_checks_current_grants(
    database_url: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Populate the cache on one server, then revoke while its peer has a cache hit."""
    cache_url = SecretStr(os.environ["HURON_TEST_VALKEY_URL"])
    for key in tuple(os.environ):
        if key.startswith("HURON_"):
            monkeypatch.delenv(key)
    configure_logging("INFO", "json")
    await truncate(database_url)
    options = {
        "database_url": database_url,
        "instance_id": uuid4(),
        "cache": {"provider": "valkey", "timeout_seconds": 2},
        "cache_url": cache_url,
    }
    primary = PostgresStore(database_url)
    replica = PostgresStore(database_url)
    await primary.connect()
    await replica.connect()
    async with (
        service(store=primary, **options) as first,
        service(store=replica, **options) as second,
        await first.as_user("alice") as admin,
    ):
        reader = await first.headers("erin")
        (await admin.post("/api/v1/organizations", json={"name": "helio"})).raise_for_status()
        org = "/api/v1/organizations/helio"
        (await admin.post(org + "/catalogs", json={"name": "heliophysics"})).raise_for_status()
        (await admin.put(GRANT, json={"ldap_groups": USERS["erin"]})).raise_for_status()
        created = await admin.post(
            org + "/schemas",
            json={
                "name": "measure",
                "document": {
                    "type": "object",
                    "properties": {"mass": {"type": "integer", "minimum": MINIMUM}},
                },
            },
        )
        assert created.status_code == 201
        url = f"/api/v1/schemas/{created.json()['id']}/resolved"
        assert not _counts(first) and not _counts(second)
        for api in first, second:
            response = await api.client.get(url, headers=reader)
            assert response.status_code == 200
            assert response.json()["properties"]["mass"]["minimum"] == MINIMUM
        assert _counts(first) == {b'huron_cache_requests_total{operation="miss"} 1.0'}
        assert _counts(second) == {b'huron_cache_requests_total{operation="hit"} 1.0'}

        revoke = await admin.put(GRANT, json={"ldap_groups": [], "previous_groups": USERS["erin"]})
        assert revoke.status_code == 200
        for api in first, second:
            before = _counts(api)
            assert (await api.client.get(url, headers=reader)).status_code == 404
            assert _counts(api) == before
        assert (await second.client.get(url, headers=admin.headers)).status_code == 200
        assert _counts(second) == {b'huron_cache_requests_total{operation="hit"} 2.0'}

    logs = capsys.readouterr()
    assert "broker.exchange" in logs.out
    private = (
        cache_url.get_secret_value(),
        reader["Authorization"].split()[-1],
        admin.headers["Authorization"].split()[-1],
    )
    assert not any(value in logs.out + logs.err for value in private)


def _counts(api: Service) -> set[bytes]:
    lines = api.runtime.metrics.render().splitlines()
    return {line for line in lines if line.startswith(b"huron_cache_requests_total{")}
