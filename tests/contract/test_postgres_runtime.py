"""The service runtime over PostgreSQL."""

import json

import httpx
import pytest
import respx

from huron.applications.api.app import create_app
from huron.applications.api.runtime import build_runtime
from tests.support.api import settings

pytestmark = pytest.mark.contract


async def test_runtime_connects_bootstraps_and_reports_ready(database_url: str) -> None:
    runtime = await build_runtime(settings(store="postgres", database_url=database_url))
    try:
        assert await runtime.ready() == {"database": True, "signing_keys": True}
    finally:
        await runtime.close()


async def test_jwks_request_and_database_transaction_share_one_trace(
    database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The database span links to the request without exposing keys or SQL."""
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://collector.test:4318")
    monkeypatch.setenv("OTEL_TRACES_EXPORTER", "otlp")
    monkeypatch.setenv("OTEL_LOGS_EXPORTER", "none")
    config = settings(
        store="postgres", database_url=database_url, key_cache_seconds=0, telemetry_enabled=True
    )
    app = create_app(config)
    with respx.mock as router:
        batches = router.post("http://collector.test:4318/v1/traces").respond(200, json={})
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://local"
            ) as client,
        ):
            assert (await client.get("/jwks.json")).status_code == 200
        spans = [
            span
            for call in batches.calls
            for span in json.loads(call.request.content)["resourceSpans"][0]["scopeSpans"][0][
                "spans"
            ]
        ]
        (request,) = [s for s in spans if s["name"] == "jwks"]
        (transaction,) = [s for s in spans if s.get("parentSpanId") == request["spanId"]]
        assert transaction["traceId"] == request["traceId"]
        assert transaction["name"] == "postgresql.transaction"
        assert transaction["kind"] == 3
        assert "attributes" not in transaction and "events" not in transaction
