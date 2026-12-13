"""Send the API's two span types and safe events to an OTLP/HTTP JSON receiver.

The API image contains the OpenTelemetry API, without a process-wide SDK. A private
tracer handles just the explicit server and transaction spans. The Collector owns
retries, persistent queues and conversion to the backend's protocol.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import secrets
import ssl
from collections import deque
from collections.abc import AsyncGenerator, Callable, Mapping
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field
from time import time_ns
from urllib.parse import unquote

import httpx
from opentelemetry import trace
from opentelemetry.context import Context

from huron.applications.api.logs import LOGGER_NAME, safe_log_record
from huron.applications.api.settings import Settings
from huron.pkg.metrics import Metrics

_Record = dict[str, object]
_Emit = Callable[[_Record], None]
_HOST = r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?"
_ORIGIN = re.compile(rf"https?://{_HOST}(?:\.{_HOST})*(?::([1-9][0-9]{{0,4}}))?")


@asynccontextmanager
async def telemetry(settings: Settings, metrics: Metrics) -> AsyncGenerator[trace.Tracer | None]:
    """Run optional exporters for one API lifespan. Leave platform instrumentation alone."""
    if not settings.telemetry_enabled:
        yield None
        return

    options = _Options.read(settings.log_format)
    streams = {signal: _Stream(signal, metrics) for signal in options.signals}
    tracer = _Tracer(streams["traces"].send, options.ratio) if "traces" in streams else None
    handler = _Logs(streams["logs"].send) if "logs" in streams else None
    logger = logging.getLogger(LOGGER_NAME)
    stop = asyncio.Event()
    async with httpx.AsyncClient(
        verify=ssl.create_default_context(), trust_env=False, timeout=2, headers=options.headers
    ) as client:
        tasks = [asyncio.create_task(s.run(stop, client, options)) for s in streams.values()]
        if handler:
            logger.addHandler(handler)
        try:
            yield tracer
        finally:
            if handler:
                logger.removeHandler(handler)
                handler.close()
            stop.set()
            with suppress(TimeoutError):
                async with asyncio.timeout(2):
                    await asyncio.gather(*tasks)


@dataclass(frozen=True)
class _Options:
    endpoint: str
    service: str
    signals: tuple[str, ...]
    ratio: float
    headers: dict[str, str] = field(repr=False)

    @classmethod
    def read(cls, log_format: str) -> _Options:
        endpoint = _endpoint()
        signals = tuple(s for s in ("logs", "traces") if _enabled(s))
        if not signals:
            raise ValueError("Enable at least one OTLP exporter")
        if "logs" in signals and log_format != "json":
            raise ValueError("Set log_format to json before you export logs")
        ratio = _sample_ratio() if "traces" in signals else 0
        service = os.getenv("OTEL_SERVICE_NAME", "huron-api")
        if not re.fullmatch(r"[a-zA-Z0-9_.-]{1,100}", service):
            raise ValueError("Use a short service identifier in OTEL_SERVICE_NAME")
        return cls(endpoint, service, signals, ratio, _headers(endpoint))


class _Stream:
    """A bounded buffer per signal. Producers never wait for the network."""

    def __init__(self, signal: str, metrics: Metrics) -> None:
        self._signal = signal
        self._metrics = metrics
        self._queue: deque[_Record] = deque(maxlen=2048)

    def send(self, record: _Record) -> None:
        if len(self._queue) == self._queue.maxlen:
            self._lost(1)
        self._queue.append(record)

    async def run(self, stop: asyncio.Event, client: httpx.AsyncClient, options: _Options) -> None:
        while self._queue or not stop.is_set():
            with suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=1)
            while self._queue:
                records = [self._queue.popleft() for _ in range(min(256, len(self._queue)))]
                body = _batch(self._signal, options.service, records)
                lost = await self._post(client, options.endpoint, body, len(records))
                if lost:
                    self._lost(lost)

    async def _post(
        self, client: httpx.AsyncClient, endpoint: str, body: _Record, size: int
    ) -> int:
        try:
            async with (
                asyncio.timeout(2),
                client.stream("POST", f"{endpoint}/v1/{self._signal}", json=body) as response,
            ):
                if response.status_code != 200:
                    return size
                answer = bytearray()
                async for chunk in response.aiter_bytes():
                    if len(answer) + len(chunk) > 65536:
                        return size
                    answer.extend(chunk)
                return _rejected(self._signal, answer, size)
        except (httpx.HTTPError, TimeoutError, OSError, ValueError, RecursionError):
            return size

    def _lost(self, count: int) -> None:
        self._metrics.count("telemetry_dropped", count, self._signal)


class _Logs(logging.Handler):
    def __init__(self, send: _Emit) -> None:
        super().__init__()
        self._send = send

    def emit(self, record: logging.LogRecord) -> None:
        fields = safe_log_record(record)
        result: _Record = {
            "timeUnixNano": str(int(record.created * 1e9)),
            "severityText": fields.pop("level"),
            "severityNumber": {10: 5, 20: 9, 30: 13, 40: 17, 50: 21}.get(record.levelno, 0),
            "body": {"stringValue": fields.pop("event")},
        }
        fields.pop("timestamp")
        if "trace_id" in fields:
            result["traceId"] = fields.pop("trace_id")
            result["spanId"] = fields.pop("span_id")
        result["attributes"] = _attributes(fields)
        self._send(result)


class _Tracer(trace.NoOpTracer):
    """Use the API's context manager and create only Huron's explicit spans."""

    def __init__(self, send: _Emit, ratio: float) -> None:
        self._send = send
        self._threshold = int(ratio * 2**64)

    def start_span(
        self,
        name: str,
        context: Context | None = None,
        kind: trace.SpanKind = trace.SpanKind.INTERNAL,
        *args: object,
        **kwargs: object,
    ) -> trace.Span:
        if name not in {"http.request", "postgresql.transaction"}:
            return trace.INVALID_SPAN
        parent = trace.get_current_span(context).get_span_context()
        trace_id = parent.trace_id or secrets.randbits(128) or 1
        sampled = (
            parent.trace_flags.sampled if parent.is_valid else trace_id % 2**64 < self._threshold
        )
        current = trace.SpanContext(
            trace_id, secrets.randbits(64) or 1, False, trace.TraceFlags(int(sampled))
        )
        if not sampled:
            return trace.NonRecordingSpan(current)
        return _Span(current, parent, kind, name, self._send)


class _Span(trace.NonRecordingSpan):
    """Capture only the operation, response code and error flag, even on exceptions."""

    def __init__(
        self,
        current: trace.SpanContext,
        parent: trace.SpanContext,
        kind: trace.SpanKind,
        name: str,
        send: _Emit,
    ) -> None:
        super().__init__(current)
        self._send = send
        self._record: _Record = {
            "traceId": trace.format_trace_id(current.trace_id),
            "spanId": trace.format_span_id(current.span_id),
            "startTimeUnixNano": str(time_ns()),
            "kind": kind.value + 1,
            "flags": int(current.trace_flags),
            "name": name,
        }
        if parent.is_valid:
            self._record["parentSpanId"] = trace.format_span_id(parent.span_id)

    def is_recording(self) -> bool:
        return "endTimeUnixNano" not in self._record

    def update_name(self, name: str) -> None:
        if re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]{0,99}", name):
            self._record["name"] = name

    def set_attribute(self, key: str, value: object) -> None:
        if key == "http.response.status_code" and isinstance(value, int):
            self._record["attributes"] = _attributes({key: value})

    def set_status(
        self, status: trace.Status | trace.StatusCode, description: str | None = None
    ) -> None:
        code = status.status_code if isinstance(status, trace.Status) else status
        self._record["status"] = {"code": code.value}

    def end(self, end_time: int | None = None) -> None:
        if self.is_recording():
            self._record["endTimeUnixNano"] = str(end_time or time_ns())
            self._send(self._record.copy())


def _rejected(signal: str, answer: bytearray, size: int) -> int:
    # A 200 response can acknowledge only part of a batch. Never echo diagnostic text.
    result = json.loads(answer or b"{}")
    if not isinstance(result, dict):
        return size
    partial = result.get("partialSuccess", {})
    if not isinstance(partial, dict):
        return size
    key = "rejectedSpans" if signal == "traces" else "rejectedLogRecords"
    count = partial.get(key, 0)
    if not isinstance(count, (str, int)):
        return size
    rejected = int(count)
    return rejected if 0 <= rejected <= size else size


def _endpoint() -> str:
    endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "")
    match = _ORIGIN.fullmatch(endpoint)
    if not match or int(match[1] or 80) > 65535:
        raise ValueError("Set OTEL_EXPORTER_OTLP_ENDPOINT to the Collector HTTP or HTTPS origin")
    if os.getenv("OTEL_EXPORTER_OTLP_PROTOCOL", "http/json") != "http/json":
        raise ValueError("Use http/json for OTEL_EXPORTER_OTLP_PROTOCOL")
    return endpoint


def _sample_ratio() -> float:
    message = "Set OTEL_TRACES_SAMPLER_ARG between 0 and 1"
    try:
        ratio = float(os.getenv("OTEL_TRACES_SAMPLER_ARG", "1"))
    except ValueError:
        raise ValueError(message) from None
    if not 0 <= ratio <= 1:
        raise ValueError(message)
    return ratio


def _enabled(signal: str) -> bool:
    key = f"OTEL_{signal.upper()}_EXPORTER"
    value = os.getenv(key, "none")
    if value not in {"otlp", "none"}:
        raise ValueError(f"Set {key} to otlp or none")
    return value == "otlp"


def _headers(endpoint: str) -> dict[str, str]:
    raw = os.getenv("OTEL_EXPORTER_OTLP_HEADERS")
    if not raw:
        return {}
    if not endpoint.startswith("https://"):
        raise ValueError("Use HTTPS for Collector credentials")
    result: dict[str, str] = {}
    for item in raw.split(","):
        key, _, encoded = item.partition("=")
        key = key.strip().lower()
        value = unquote(encoded.strip())
        if not re.fullmatch(r"[a-z0-9-]+", key) or not re.fullmatch(r"[!-~][ -~]*", value):
            raise ValueError("Invalid OTEL_EXPORTER_OTLP_HEADERS")
        if key in result or key in {"host", "content-length", "content-type", "transfer-encoding"}:
            raise ValueError("Duplicate or reserved OTLP header")
        result[key] = value
    return result


def _attributes(fields: Mapping[str, str | float | int]) -> list[_Record]:
    result: list[_Record] = []
    for key, value in fields.items():
        attribute: _Record
        if isinstance(value, int):
            attribute = {"intValue": str(value)}
        elif isinstance(value, float):
            attribute = {"doubleValue": value}
        else:
            attribute = {"stringValue": value}
        result.append({"key": key, "value": attribute})
    return result


def _batch(signal: str, service: str, records: list[_Record]) -> _Record:
    data, group = ("spans", "Spans") if signal == "traces" else ("logRecords", "Logs")
    scope = {"scope": {"name": "huron"}, data: records}
    resource = {"attributes": _attributes({"service.name": service})}
    return {"resource" + group: [{"resource": resource, "scope" + group: [scope]}]}
