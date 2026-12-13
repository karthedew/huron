"""Request timing and sanitized OpenTelemetry server spans."""

from __future__ import annotations

import asyncio
import hmac
from time import monotonic

import asyncpg
import structlog
from fastapi import APIRouter, Request, Response
from opentelemetry import trace
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
from starlette.datastructures import Headers
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from huron.applications.api.dependencies import RuntimeDep
from huron.pkg.errors import Unavailable

router = APIRouter()


@router.get("/metrics", include_in_schema=False)
async def metrics(request: Request, runtime: RuntimeDep) -> Response:
    """Expose process metrics only to the configured scraper."""
    secret = runtime.settings.metrics_token.get_secret_value()
    if not secret or not hmac.compare_digest(
        request.headers.get("authorization", "").encode(), f"Bearer {secret}".encode()
    ):
        return Response(status_code=404)
    collect = getattr(runtime.store, "collect_metrics", None)
    if collect:
        try:
            async with asyncio.timeout(2):
                await collect(runtime.settings.search.ranking == "hybrid")
        except (Unavailable, OSError, asyncpg.PostgresError, asyncpg.InterfaceError):
            runtime.metrics.count("scrape_errors")
    return Response(
        runtime.metrics.render(),
        media_type="text/plain; version=0.0.4",
        headers={"Cache-Control": "no-store"},
    )


class Instrumentation:
    """Measure through the last response byte. Record route names and status classes only."""

    def __init__(self, app: ASGIApp) -> None:
        self._app = app
        self._inflight = 0
        self._propagation = TraceContextTextMapPropagator()
        self._log = structlog.get_logger(__name__)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("path") == "/metrics":
            await self._app(scope, receive, send)
            return
        runtime = scope["app"].state.runtime
        registry = runtime.metrics
        self._inflight += 1
        registry.gauge("requests_in_flight", self._inflight)
        code = 500
        started = monotonic()

        async def respond(message: Message) -> None:
            nonlocal code
            if message["type"] == "http.response.start":
                code = message["status"]
            await send(message)

        parent = self._propagation.extract(
            {"traceparent": Headers(scope=scope).get("traceparent", "")}
        )
        with trace.use_span(
            runtime.tracer.start_span("http.request", context=parent, kind=trace.SpanKind.SERVER),
            end_on_exit=True,
            record_exception=False,
            set_status_on_exception=False,
        ) as span:
            try:
                await self._app(scope, receive, respond)
            except Exception:
                # Starlette handles unexpected errors outside this middleware.
                scope["huron.error_span"] = trace.NonRecordingSpan(span.get_span_context())
                raise
            finally:
                self._inflight -= 1
                operation = getattr(scope.get("route"), "name", "unmatched")
                duration = monotonic() - started
                registry.gauge("requests_in_flight", self._inflight)
                registry.observe("request_duration_seconds", duration, operation)
                registry.response(operation, code)
                span.update_name(operation)
                span.set_attribute("http.response.status_code", code)
                if code >= 500:
                    span.set_status(trace.StatusCode.ERROR)
                if runtime.settings.log_format == "json" and operation not in {"healthz", "readyz"}:
                    self._log.info(
                        "api.request_completed",
                        operation=operation,
                        status_code=code,
                        duration_ms=round(duration * 1000, 3),
                    )
