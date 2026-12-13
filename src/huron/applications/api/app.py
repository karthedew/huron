"""The FastAPI application."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from huron.applications.api import observability
from huron.applications.api.logs import configure_logging
from huron.applications.api.problems import install_problem_handlers
from huron.applications.api.routes import discovery, health
from huron.applications.api.routes.v1.router import router as v1
from huron.applications.api.runtime import VERSION, Runtime, build_runtime
from huron.applications.api.settings import DEFAULT_DATALAKE_NAME, Settings
from huron.applications.api.telemetry import telemetry
from huron.pkg.metrics import Metrics

__all__ = ["create_app"]


def create_app(settings: Settings | None = None, runtime: Runtime | None = None) -> FastAPI:
    """Build the application.

    With ``runtime`` the caller owns startup and shutdown, logging included; otherwise the
    lifespan configures logging at ``settings.log_level``, builds the runtime from ``settings``
    and closes it on shutdown.
    """

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        if runtime is not None:
            app.state.runtime = runtime
            yield
            return
        if settings is None:
            raise RuntimeError("create_app needs settings or a runtime")
        configure_logging(settings.log_level, settings.log_format)
        metrics = Metrics()
        async with telemetry(settings, metrics) as tracer:
            built = await build_runtime(settings, metrics=metrics, tracer=tracer)
            app.state.runtime = built
            try:
                yield
            finally:
                await built.close()

    configured = runtime.settings if runtime is not None else settings
    app = FastAPI(
        title=configured.datalake_name if configured else DEFAULT_DATALAKE_NAME,
        version=VERSION,
        summary="Metadata catalog for raw scientific collections.",
        lifespan=lifespan,
    )
    if runtime is not None:
        app.state.runtime = runtime
    app.add_middleware(observability.Instrumentation)
    app.include_router(observability.router)
    install_problem_handlers(app)
    app.include_router(health.router)
    app.include_router(discovery.router)
    app.include_router(v1)
    return app
