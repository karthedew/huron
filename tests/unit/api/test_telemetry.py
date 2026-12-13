"""Opt-in telemetry through a running API and the Collector's HTTP boundary."""

import json

import httpx
import pytest
import respx
from opentelemetry import trace

from huron.applications.api.app import create_app
from huron.applications.api.telemetry import telemetry
from huron.pkg.metrics import Metrics
from tests.support.api import settings

ENDPOINT = "https://collector.test:4318"
PARENT = "00-11223344556677889900aabbccddeeff-1234567890abcdef-01"


@pytest.fixture
def export(monkeypatch: pytest.MonkeyPatch) -> None:
    """Enable both signals for the local test Collector."""
    monkeypatch.setenv("HURON_TELEMETRY_ENABLED", "true")
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", ENDPOINT)
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_HEADERS", "authorization=Bearer%20collector-secret")
    monkeypatch.setenv("OTEL_TRACES_EXPORTER", "otlp")
    monkeypatch.setenv("OTEL_LOGS_EXPORTER", "otlp")
    monkeypatch.setenv("OTEL_TRACES_SAMPLER_ARG", "1")


@pytest.mark.usefixtures("export")
async def test_request_logs_and_spans_share_context_without_user_data() -> None:
    app = create_app(settings(log_format="json", datalake_name="Research Lab"))
    with respx.mock as router:
        traces = router.post(ENDPOINT + "/v1/traces").respond(200, json={})
        logs = router.post(ENDPOINT + "/v1/logs").respond(200, json={})
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://local"
            ) as client,
        ):
            response = await client.get(
                "/restricted/secret-name?q=private",
                headers={"traceparent": PARENT, "Authorization": "Bearer user-token"},
            )
            assert response.status_code == 404
            assert (await client.get("/metrics")).status_code == 404
        for call in router.calls:
            assert call.request.headers["authorization"] == "Bearer collector-secret"
            assert call.request.headers["content-type"] == "application/json"
            for secret in ("Research Lab", "secret-name", "private", "user-token"):
                assert secret not in call.request.content.decode()
        (resource,) = json.loads(traces.calls.last.request.content)["resourceSpans"]
        assert {"key": "service.name", "value": {"stringValue": "huron-api"}} in resource[
            "resource"
        ]["attributes"]
        (span,) = resource["scopeSpans"][0]["spans"]
        assert span["kind"] == 2 and span["name"] == "unmatched"
        assert span["parentSpanId"] == "1234567890abcdef"
        assert span["traceId"] == "11223344556677889900aabbccddeeff"
        assert span["attributes"] == [
            {"key": "http.response.status_code", "value": {"intValue": "404"}}
        ]
        (record,) = json.loads(logs.calls.last.request.content)["resourceLogs"][0]["scopeLogs"][0][
            "logRecords"
        ]
        assert record["body"] == {"stringValue": "api.request_completed"}
        assert record["traceId"] == span["traceId"]
        assert record["spanId"] == span["spanId"] != span["parentSpanId"]


@pytest.mark.usefixtures("export")
async def test_ambient_collector_settings_do_not_enable_export(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("HURON_TELEMETRY_ENABLED")
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "invalid")
    app = create_app(settings(log_format="json"))
    with respx.mock as router:
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://local"
            ) as client,
        ):
            assert (await client.get("/jwks.json")).status_code == 200
        assert not router.calls


@pytest.mark.usefixtures("export")
@pytest.mark.parametrize("ratio", ["0", "1"])
async def test_only_sampled_requests_produce_spans(
    ratio: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OTEL_LOGS_EXPORTER", "none")
    monkeypatch.setenv("OTEL_TRACES_SAMPLER_ARG", ratio)
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_HEADERS")
    app = create_app(settings())
    with respx.mock as router:
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://local"
            ) as client,
        ):
            if ratio == "1":
                router.post(ENDPOINT + "/v1/traces").respond(200, json={})
            await client.get("/healthz")
            await client.get("/healthz", headers={"traceparent": PARENT[:-2] + "00"})
        if ratio == "0":
            assert not router.calls
        else:
            (request,) = router.calls
            (span,) = json.loads(request.request.content)["resourceSpans"][0]["scopeSpans"][0][
                "spans"
            ]
            assert span["name"] == "healthz" and "parentSpanId" not in span


@pytest.mark.usefixtures("export")
@pytest.mark.parametrize(
    ("key", "value", "cause"),
    [
        ("OTEL_EXPORTER_OTLP_ENDPOINT", "https://user:secret@host", "origin"),
        ("OTEL_EXPORTER_OTLP_ENDPOINT", "https://host/path", "origin"),
        ("OTEL_EXPORTER_OTLP_ENDPOINT", "http://host:65536", "origin"),
        ("OTEL_EXPORTER_OTLP_ENDPOINT", "http://host:4318", "HTTPS"),
        ("OTEL_EXPORTER_OTLP_PROTOCOL", "grpc", "http/json"),
        ("OTEL_TRACES_EXPORTER", "another", "OTEL_TRACES_EXPORTER"),
        ("OTEL_TRACES_SAMPLER_ARG", "secret", "OTEL_TRACES_SAMPLER_ARG"),
        ("OTEL_TRACES_SAMPLER_ARG", "nan", "OTEL_TRACES_SAMPLER_ARG"),
        ("OTEL_SERVICE_NAME", "invalid name", "OTEL_SERVICE_NAME"),
        ("OTEL_EXPORTER_OTLP_HEADERS", "authorization=secret%0D%0Ax=1", "HEADERS"),
        ("OTEL_EXPORTER_OTLP_HEADERS", "Host=secret", "reserved"),
        ("OTEL_EXPORTER_OTLP_HEADERS", "key=secret,Key=secret", "Duplicate"),
    ],
)
async def test_invalid_export_settings_fail_without_disclosing_credentials(
    monkeypatch: pytest.MonkeyPatch,
    key: str,
    value: str,
    cause: str,
) -> None:
    monkeypatch.setenv(key, value)
    app = create_app(settings(log_format="json"))
    with pytest.raises(ValueError, match=cause) as raised:
        async with app.router.lifespan_context(app):
            pytest.fail("Invalid telemetry configuration")
    assert "secret" not in str(raised.value)


@pytest.mark.usefixtures("export")
async def test_export_requires_a_signal_and_json_for_logs(monkeypatch: pytest.MonkeyPatch) -> None:
    app = create_app(settings())
    with pytest.raises(ValueError, match="log_format"):
        async with app.router.lifespan_context(app):
            pytest.fail("Console logs must stay local")
    monkeypatch.setenv("OTEL_LOGS_EXPORTER", "none")
    monkeypatch.setenv("OTEL_TRACES_EXPORTER", "none")
    with pytest.raises(ValueError, match="at least one"):
        async with app.router.lifespan_context(app):
            pytest.fail("No signal")


@pytest.mark.usefixtures("export")
async def test_failed_exports_leave_the_service_ready_and_count_losses() -> None:
    app = create_app(settings(log_format="json"))
    with respx.mock as router:
        router.post(ENDPOINT + "/v1/traces").mock(side_effect=httpx.ConnectError("offline"))
        router.post(ENDPOINT + "/v1/logs").respond(503)
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://local"
            ) as client,
        ):
            assert (await client.get("/jwks.json")).status_code == 200
            assert (await client.get("/readyz")).status_code == 200
        report = app.state.runtime.metrics.render()
        assert b'huron_telemetry_dropped_total{operation="traces"} 2.0' in report
        assert b'huron_telemetry_dropped_total{operation="logs"} 1.0' in report


@pytest.mark.usefixtures("export")
async def test_log_only_partial_success_counts_rejections_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OTEL_TRACES_EXPORTER", "none")
    app = create_app(settings(log_format="json", organizations=[{"name": "one"}, {"name": "two"}]))
    with respx.mock as router:
        logs = router.post(ENDPOINT + "/v1/logs").respond(
            200, json={"partialSuccess": {"rejectedLogRecords": "1", "errorMessage": "sensitive"}}
        )
        async with app.router.lifespan_context(app):
            pass
        assert logs.call_count == 1
        report = app.state.runtime.metrics.render()
        assert b'huron_telemetry_dropped_total{operation="logs"} 1.0' in report


@pytest.mark.usefixtures("export")
async def test_unexpected_error_carries_the_request_trace_and_no_exception_text() -> None:
    app = create_app(settings(log_format="json"))

    @app.get("/test-error")
    async def fail() -> None:
        """Raise a private error."""
        raise ValueError("secret exception")

    with respx.mock as router:
        traces = router.post(ENDPOINT + "/v1/traces").respond(200, json={})
        logs = router.post(ENDPOINT + "/v1/logs").respond(200, json={})
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
                base_url="http://local",
            ) as client,
        ):
            response = await client.get("/test-error")
            assert response.status_code == 500
        assert all(b"secret exception" not in call.request.content for call in router.calls)
        (span,) = json.loads(traces.calls.last.request.content)["resourceSpans"][0]["scopeSpans"][
            0
        ]["spans"]
        assert span["status"] == {"code": 2}
        records = json.loads(logs.calls.last.request.content)["resourceLogs"][0]["scopeLogs"][0][
            "logRecords"
        ]
        assert len(records) == 2
        assert all(
            r["spanId"] == span["spanId"] and r["traceId"] == span["traceId"] for r in records
        )
        error = next(r for r in records if r["body"]["stringValue"] == "api.unexpected_error")
        assert error["severityNumber"] == 17
        assert error["attributes"] == [
            {
                "key": "request_id",
                "value": {"stringValue": response.json()["context"]["request_id"]},
            }
        ]


@pytest.mark.usefixtures("export")
async def test_exporter_caps_backlog_and_drains_in_batches(monkeypatch: pytest.MonkeyPatch) -> None:
    """A blocked event loop cannot grow the trace buffer without limit."""
    monkeypatch.setenv("OTEL_LOGS_EXPORTER", "none")
    metrics = Metrics()
    with respx.mock as router:
        traces = router.post(ENDPOINT + "/v1/traces").respond(200, json={})
        async with telemetry(settings(), metrics) as tracer:
            assert tracer is not None
            for _ in range(2049):
                tracer.start_span("http.request", kind=trace.SpanKind.SERVER).end()
            # Neither an arbitrary span nor unapproved fields can enter this exporter.
            tracer.start_span("private").end()
            assert not traces.called
        assert traces.call_count == 8
        for call in traces.calls:
            records = json.loads(call.request.content)["resourceSpans"][0]["scopeSpans"][0]["spans"]
            assert len(records) == 256
            assert all(span["name"] == "http.request" for span in records)
        assert b'huron_telemetry_dropped_total{operation="traces"} 1.0' in metrics.render()


@pytest.mark.usefixtures("export")
@pytest.mark.parametrize(
    "body",
    [
        b"not-json",
        b"[]",
        b'{"partialSuccess":null}',
        b'{"partialSuccess":{"rejectedSpans":[]}}',
        b'{"partialSuccess":{"rejectedSpans":"200"}}',
        b"x" * 65537,
    ],
    ids=["malformed", "array", "null", "count-type", "out-of-range", "oversized"],
)
async def test_invalid_acknowledgements_are_counted_as_losses(
    body: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OTEL_LOGS_EXPORTER", "none")
    metrics = Metrics()
    with respx.mock as router:
        router.post(ENDPOINT + "/v1/traces").respond(200, content=body)
        async with telemetry(settings(), metrics) as tracer:
            assert tracer is not None
            tracer.start_span("http.request", kind=trace.SpanKind.SERVER).end()
        assert b'huron_telemetry_dropped_total{operation="traces"} 1.0' in metrics.render()
