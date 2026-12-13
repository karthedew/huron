"""Send Huron logs to stdout. In JSON mode, replace Uvicorn access logs with safe events."""

from __future__ import annotations

import json
import logging
import math
import re
import sys
from datetime import UTC, datetime
from typing import Literal

import structlog
from opentelemetry import trace
from structlog.typing import Processor

__all__ = ["HANDLER_NAME", "LOGGER_NAME", "configure_logging", "safe_log_record"]

#: The logger every Huron module logs under, stdlib and structlog alike.
LOGGER_NAME = "huron"

#: The name of the handler :func:`configure_logging` installs, so a second call replaces it.
HANDLER_NAME = "huron.stdout"

_EVENTS = frozenset(
    {
        "api.request_completed",
        "api.unexpected_error",
        "bootstrap.organization_created",
        "bootstrap.organization_updated",
        "bootstrap.organization_regranted",
        "bootstrap.organization_undeclared",
        "broker.exchange",
    }
)
type _Fields = dict[str, str | int | float]


def configure_logging(level: str, log_format: Literal["console", "json"] = "console") -> None:
    """Send Huron's log records at ``level`` and above to stdout, in one format.

    ``level`` is a standard level name (``DEBUG``, ``INFO``, ``WARNING``, ``ERROR`` or
    ``CRITICAL``, any case). Calling it again replaces the handler it installed and the level,
    so it never adds a second handler.
    """
    numeric = logging.getLevelNamesMapping()[level.upper()]
    shared = _shared_processors()
    handler = logging.StreamHandler(sys.stdout)
    handler.set_name(HANDLER_NAME)
    access = logging.getLogger("uvicorn.access")
    if log_format == "json":
        access.addFilter(_omit_access)
        handler.setFormatter(_JsonFormatter())
    else:
        access.removeFilter(_omit_access)
        handler.setFormatter(
            structlog.stdlib.ProcessorFormatter(
                foreign_pre_chain=shared,
                processors=[
                    structlog.stdlib.ProcessorFormatter.remove_processors_meta,
                    structlog.dev.ConsoleRenderer(
                        colors=False, exception_formatter=structlog.dev.plain_traceback
                    ),
                ],
            )
        )
    logger = logging.getLogger(LOGGER_NAME)
    for existing in [h for h in logger.handlers if h.get_name() == HANDLER_NAME]:
        logger.removeHandler(existing)
        existing.close()
    logger.addHandler(handler)
    logger.setLevel(numeric)
    # Root handlers would receive the original record, including any exception or identity.
    logger.propagate = log_format == "console"
    structlog.configure(
        processors=[
            structlog.stdlib.filter_by_level,
            *shared,
            structlog.stdlib.PositionalArgumentsFormatter(),
            structlog.processors.StackInfoRenderer(),
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=False,
    )


def safe_log_record(record: logging.LogRecord) -> _Fields:
    """Build the same allowlisted fields for stdout and telemetry in the active span."""
    fields = record.msg if isinstance(record.msg, dict) else {}
    event = fields.get("event")
    if not isinstance(event, str) or event not in _EVENTS:
        event = "api.redacted"
    result: _Fields = {
        "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat().replace("+00:00", "Z"),
        "level": record.levelname.lower(),
        "event": event,
    }
    if event == "api.request_completed" and record.name == "huron.applications.api.observability":
        result.update(_completion_fields(fields))
    if event == "api.unexpected_error":
        request_id = fields.get("request_id")
        if isinstance(request_id, str) and re.fullmatch(
            r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}", request_id
        ):
            result["request_id"] = request_id
    context = trace.get_current_span().get_span_context()
    if context.is_valid:
        result["trace_id"] = trace.format_trace_id(context.trace_id)
        result["span_id"] = trace.format_span_id(context.span_id)
    return result


class _JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        """Never interpolate the original message or render its traceback."""
        return json.dumps(safe_log_record(record), separators=(",", ":"))


def _omit_access(record: logging.LogRecord) -> bool:
    """Uvicorn's request line contains the unfiltered path and query."""
    return False


def _completion_fields(fields: dict[str, object]) -> _Fields:
    operation = fields.get("operation")
    status = fields.get("status_code")
    duration = fields.get("duration_ms")
    if (
        isinstance(operation, str)
        and re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9]{0,99}", operation)
        and isinstance(status, int)
        and 100 <= status <= 599
        and isinstance(duration, float)
        and math.isfinite(duration)
        and duration >= 0
    ):
        return {"operation": operation, "status_code": status, "duration_ms": duration}
    return {}


def _shared_processors() -> list[Processor]:
    """The fields every line carries, whether it began in stdlib logging or in structlog."""
    return [
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
    ]
