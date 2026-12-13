"""The service's log output: structlog events and stdlib records on stdout, at one level."""

import json
import logging
import re
from datetime import UTC, datetime

import httpx
import pytest
import structlog
from opentelemetry import trace

from huron.applications.api.app import create_app
from huron.applications.api.logs import (
    HANDLER_NAME,
    LOGGER_NAME,
    configure_logging,
    safe_log_record,
)
from tests.support.api import settings

DECLARED = [{"name": "helio", "groups": {"org_admin": ["helio-org-admins"]}}]

#: A rendered line: an ISO UTC timestamp, the padded level, the event, the logger name, the fields.
LINE = re.compile(
    r"^\d{4}-\d\d-\d\dT[\d:.]+Z \[(?P<level>\w+)\s*\] (?P<event>.+?)\s+\[(?P<logger>[\w.]+)\]"
    r"(?: (?P<fields>.*))?$",
    re.MULTILINE,
)


@pytest.fixture(autouse=True)
def isolate_access_filters(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep changes to the Uvicorn logger local to the test."""
    access = logging.getLogger("uvicorn.access")
    monkeypatch.setattr(access, "filters", access.filters.copy())


def lines(out: str) -> list[re.Match[str]]:
    """The rendered lines of ``out``; every line must have the shared format."""
    matches = [LINE.match(line) for line in out.splitlines()]
    assert all(matches), out
    return [match for match in matches if match]


def our_handlers() -> list[logging.Handler]:
    """The handlers ``configure_logging`` installed on the ``huron`` logger."""
    return [h for h in logging.getLogger(LOGGER_NAME).handlers if h.get_name() == HANDLER_NAME]


async def startup(level: str) -> None:
    """Start and stop a service that declares ``helio``, logging at ``level``."""
    app = create_app(settings(organizations=DECLARED, log_level=level))
    async with app.router.lifespan_context(app):
        pass


async def test_startup_report_reaches_stdout_at_info(capsys: pytest.CaptureFixture[str]) -> None:
    await startup("info")
    found = lines(capsys.readouterr().out)
    assert [(m["level"], m["event"], m["logger"], m["fields"]) for m in found] == [
        ("info", "bootstrap.organization_created", "huron.api.bootstrap", "name=helio"),
        ("info", "bootstrap.organization_regranted", "huron.api.bootstrap", "name=helio"),
    ]


async def test_a_warning_level_suppresses_the_info_report(
    capsys: pytest.CaptureFixture[str],
) -> None:
    await startup("WARNING")
    assert capsys.readouterr().out == ""


def test_stdlib_and_structlog_lines_share_one_format(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("INFO")
    logging.getLogger("huron.api").info("a plain %s", "record")
    structlog.get_logger("huron.core.security.broker.exchange").info(
        "broker.exchange", subject="alice", group_count=2
    )
    found = lines(capsys.readouterr().out)
    assert [(m["level"], m["event"], m["logger"], m["fields"]) for m in found] == [
        ("info", "a plain record", "huron.api", None),
        (
            "info",
            "broker.exchange",
            "huron.core.security.broker.exchange",
            "group_count=2 subject=alice",
        ),
    ]


@pytest.mark.parametrize(
    ("level", "shown"),
    [
        ("DEBUG", ["debug", "info", "warning", "error"]),
        ("info", ["info", "warning", "error"]),
        ("WARNING", ["warning", "error"]),
        ("critical", []),
    ],
)
def test_both_front_ends_honour_the_level(
    capsys: pytest.CaptureFixture[str], level: str, shown: list[str]
) -> None:
    configure_logging(level)
    stdlib = logging.getLogger("huron.api")
    bound = structlog.get_logger("huron.applications.api.problems")
    for name in ("debug", "info", "warning", "error"):
        getattr(stdlib, name)("stdlib %s", name)
        getattr(bound, name)(f"structlog {name}")
    found = [(m["level"], m["event"]) for m in lines(capsys.readouterr().out)]
    expected = [(name, f"{side} {name}") for name in shown for side in ("stdlib", "structlog")]
    assert found == expected


def test_configuring_twice_keeps_one_handler_at_the_last_level(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging("INFO")
    configure_logging("WARNING")
    assert len(our_handlers()) == 1
    assert logging.getLogger(LOGGER_NAME).level == logging.WARNING
    logging.getLogger("huron.api").warning("once")
    assert [m["event"] for m in lines(capsys.readouterr().out)] == ["once"]


def test_other_libraries_loggers_are_left_alone(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("DEBUG")
    logging.getLogger("httpx").info("a request")
    assert capsys.readouterr().out == ""


def test_exceptions_render_their_traceback(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("INFO")
    try:
        raise ValueError("bad")
    except ValueError:
        logging.getLogger("huron.api").exception("failed")
    out = capsys.readouterr().out
    assert LINE.match(out)
    assert "ValueError: bad" in out


def test_records_still_reach_the_root_logger(caplog: pytest.LogCaptureFixture) -> None:
    configure_logging("INFO")
    structlog.get_logger("huron.api.bootstrap").info("bootstrap.organization_created", name="helio")
    found = [(r.name, r.msg["event"], r.msg["name"]) for r in caplog.records]
    assert found == [("huron.api.bootstrap", "bootstrap.organization_created", "helio")]


def test_json_suppresses_uvicorn_access_only_until_console_is_restored(
    caplog: pytest.LogCaptureFixture,
) -> None:
    access = logging.getLogger("uvicorn.access")
    with caplog.at_level(logging.INFO, logger=access.name):
        configure_logging("INFO", "json")
        configure_logging("INFO", "json")
        access.info("GET /secret?token=secret")
        configure_logging("INFO", "console")
        access.info("GET /public")
    assert caplog.messages == ["GET /public"]


def test_json_limits_each_event_to_safe_fields(
    capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    configure_logging("INFO", "json")
    logger = structlog.get_logger("huron.api")
    logger.debug("bootstrap.organization_regranted")
    logger.info("broker.exchange", subject="secret", trace_id="secret", span_id="secret")
    logger.warning("bootstrap.organization_undeclared", name="secret", path="/secret")
    logger.error("api.unexpected_error", request_id="secret", error="SELECT secret")
    logger.info("secret\nevent", headers={"authorization": "Bearer secret"})
    try:
        raise RuntimeError("secret")
    except RuntimeError:
        logging.getLogger("huron.api").exception("a %s", "secret")
    records = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [(record["level"], record["event"]) for record in records] == [
        ("info", "broker.exchange"),
        ("warning", "bootstrap.organization_undeclared"),
        ("error", "api.unexpected_error"),
        ("info", "api.redacted"),
        ("error", "api.redacted"),
    ]
    for record in records:
        assert record.keys() == {"timestamp", "level", "event"}
        assert datetime.fromisoformat(record["timestamp"]).tzinfo == UTC
    assert "secret" not in caplog.text


def test_safe_record_uses_only_the_active_span_for_correlation() -> None:
    logger = logging.getLogger("huron.api")
    message = {"event": "broker.exchange", "subject": "secret", "trace_id": "fake"}
    record = logger.makeRecord(logger.name, logging.INFO, "", 0, message, (), None)
    assert set(safe_log_record(record)) == {"timestamp", "level", "event"}
    span = trace.NonRecordingSpan(trace.SpanContext(trace_id=10, span_id=11, is_remote=False))
    with trace.use_span(span):
        fields = safe_log_record(record)
    assert fields["trace_id"] == "0000000000000000000000000000000a"
    assert fields["span_id"] == "000000000000000b"
    assert "subject" not in fields


@pytest.mark.parametrize(
    "overrides",
    [
        {"operation": "/secret"},
        {"status_code": 999},
        {"duration_ms": float("inf")},
        {"duration_ms": -1.0},
    ],
)
def test_safe_record_omits_malformed_completion_fields(overrides: dict[str, object]) -> None:
    logger = logging.getLogger("huron.applications.api.observability")
    message = {
        "event": "api.request_completed",
        "operation": "search",
        "status_code": 200,
        "duration_ms": 0.0,
        **overrides,
    }
    record = logger.makeRecord(logger.name, logging.INFO, "", 0, message, (), None)
    assert set(safe_log_record(record)) == {"timestamp", "level", "event"}


async def test_json_reports_requests_without_paths_secrets_or_probe_noise(
    capsys: pytest.CaptureFixture[str],
) -> None:
    app = create_app(settings(organizations=DECLARED, log_format="json"))

    @app.get("/secret-failure")
    async def fail() -> None:
        raise RuntimeError("SELECT secret")

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as client:
            for path in ("/metrics", "/healthz", "/readyz", "/secret-path"):
                await client.get(path)
            await client.get("/api/v1/search?q=secret", headers={"Authorization": "Bearer secret"})
            failure = await client.get("/secret-failure")
    output = capsys.readouterr().out
    assert "secret" not in output and "helio" not in output
    records = [json.loads(line) for line in output.splitlines()]
    assert [r["event"] for r in records] == [
        "bootstrap.organization_created",
        "bootstrap.organization_regranted",
        "api.request_completed",
        "api.request_completed",
        "api.request_completed",
        "api.unexpected_error",
    ]
    assert [(r["operation"], r["status_code"]) for r in records[2:5]] == [
        ("unmatched", 404),
        ("search", 401),
        ("fail", 500),
    ]
    assert all(r["duration_ms"] >= 0 for r in records[2:5])
    assert records[-1]["request_id"] == failure.json()["context"]["request_id"]


async def test_console_does_not_add_request_lines(capsys: pytest.CaptureFixture[str]) -> None:
    app = create_app(settings())
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as client:
            assert (await client.get("/missing")).status_code == 404
    assert capsys.readouterr().out == ""
