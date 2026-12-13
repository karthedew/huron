"""Validate the shell, revocation during cache hits and the protected metrics surface."""

import pytest
from pydantic import ValidationError

from huron.core.metastore.postgres import PostgresStore
from huron.pkg.cache import Cache, LocalCache
from tests.support.api import Service, service, settings


async def test_context_matches_fresh_roles_and_organizations(seeded_api: Service) -> None:
    client = seeded_api.client
    assert (await client.get("/api/v1/context")).status_code == 401
    for name in ("erin", "mallory", "alice"):
        auth = await seeded_api.headers(name)
        context = (await client.get("/api/v1/context", headers=auth)).json()
        assert context["whoami"] == (await client.get("/api/v1/auth/whoami", headers=auth)).json()
        assert (
            context["organizations"]
            == (await client.get("/api/v1/organizations?limit=500", headers=auth)).json()
        )


async def test_cached_schema_is_hidden_after_revocation(seeded_api: Service) -> None:
    api = seeded_api
    api.runtime.cache = Cache(LocalCache(4), metrics=api.runtime.metrics)
    reader = await api.headers("erin")
    admin = await api.headers("bob")
    created = await api.client.post(
        "/api/v1/organizations/helio/schemas",
        headers=admin,
        json={
            "name": "measure",
            "document": {
                "type": "object",
                "properties": {"mass": {"type": "integer", "minimum": 2**60 + 1}},
            },
        },
    )
    assert created.status_code == 201
    url = f"/api/v1/schemas/{created.json()['id']}/resolved"
    for _ in range(2):
        document = (await api.client.get(url, headers=reader)).json()
        assert document["properties"]["mass"]["minimum"] == 2**60 + 1
    assert b'operation="hit"' in api.runtime.metrics.render()
    revoked = await api.client.put(
        "/api/v1/catalogs/heliophysics/grants/reader",
        headers=admin,
        json={"ldap_groups": [], "previous_groups": ["helio-readers"]},
    )
    assert revoked.status_code == 200
    assert (await api.client.get(url, headers=reader)).status_code == 404
    assert (await api.client.get(url, headers=admin)).status_code == 200


@pytest.mark.parametrize("invalid", [b"not-json", b"[]", b"[" * 20_000])
async def test_resolved_schema_discards_an_unreadable_cache_entry(
    seeded_api: Service, invalid: bytes
) -> None:
    api = seeded_api
    admin = await api.headers("bob")
    created = await api.client.post(
        "/api/v1/organizations/helio/schemas",
        headers=admin,
        json={"name": "temperature", "document": {"type": "object"}},
    )
    assert created.status_code == 201
    url = f"/api/v1/schemas/{created.json()['id']}/resolved"
    original = await api.client.get(url, headers=admin)
    assert original.status_code == 200

    class CorruptCache(LocalCache):
        async def read(self, key: bytes) -> bytes | None:
            return invalid

    api.runtime.cache = Cache(CorruptCache(1), metrics=api.runtime.metrics)
    resolved = await api.client.get(url, headers=admin)
    assert resolved.status_code == 200
    assert resolved.json() == original.json()
    assert b'huron_cache_seconds_count{operation="delete"} 1.0' in api.runtime.metrics.render()


async def test_metrics_are_restricted_and_never_contain_request_data(api: Service) -> None:
    assert (await api.client.get("/metrics")).status_code == 404
    async with service(metrics_token="scrape-only", cache={"provider": "local"}) as running:
        client = running.client
        assert running.runtime.cache.enabled
        assert (await client.get("/metrics")).status_code == 404
        auth = await running.headers("mallory")
        await client.get("/api/v1/search?org=secretorg&q=secretquery", headers=auth)
        await client.get("/unmatched-private-name")
        response = await client.get("/metrics", headers={"authorization": "Bearer scrape-only"})
        assert response.status_code == 200
        assert "huron_request_duration_seconds_bucket" in response.text
        assert 'operation="search"' in response.text
        assert "huron_requests_in_flight 0.0" in response.text
        for value in ("mallory", "scrape-only", "secret", "private-name", auth["Authorization"]):
            assert value not in response.text


def test_runtime_settings_reject_unsafe_bounds_and_missing_cache_urls() -> None:
    for options in (
        {"pool_size": 0},
        {"pool_min_size": 0},
        {"pool_min_size": 3, "pool_size": 2},
        {"pool_acquire_timeout_seconds": 0},
        {"pool_acquire_timeout_seconds": float("inf")},
        {"pool_acquire_timeout_seconds": float("nan")},
        {"statement_cache_size": -1},
        {"cache": {"provider": "none"}},
        {"cache": {"ttl_seconds": 0}},
    ):
        with pytest.raises(ValidationError):
            settings(**options)
    config = settings(cache={"provider": "valkey"})
    from huron.pkg.metrics import Metrics

    with pytest.raises(ValueError):
        config.cache.build("instance", config.cache_url, Metrics())


def test_pool_settings_accept_a_warm_pool_and_a_fractional_deadline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = settings()
    assert (config.pool_min_size, config.pool_size, config.pool_acquire_timeout_seconds) == (
        1,
        10,
        8,
    )
    monkeypatch.setenv("HURON_POOL_SIZE", "4")
    monkeypatch.setenv("HURON_POOL_MIN_SIZE", "4")
    monkeypatch.setenv("HURON_POOL_ACQUIRE_TIMEOUT_SECONDS", "0.25")
    config = settings()
    assert (config.pool_min_size, config.pool_size, config.pool_acquire_timeout_seconds) == (
        4,
        4,
        0.25,
    )


def test_store_rejects_an_invalid_pool_before_connecting() -> None:
    for minimum in (0, 3):
        with pytest.raises(ValueError):
            PostgresStore("", 2, pool_min_size=minimum)
    for seconds in (-0.01, 0, float("inf"), float("nan")):
        with pytest.raises(ValueError):
            PostgresStore("", pool_acquire_timeout_seconds=seconds)
