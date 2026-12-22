"""Shared pytest configuration: no service configuration from the shell, logging restored after
each test, the test database."""

import logging
from collections.abc import Iterator

import pytest
import structlog

from tests.support.postgres import migrated_database, server_url

#: Variables of the service configuration a developer's shell may export (dev.env sets one); the
#: in-process services of the tests must never pick them up.
SERVICE_CONFIGURATION = (
    "HURON_CONFIG_FILE",
    "HURON_FILESYSTEM_ENABLED",
    "HURON_POLARIS_ENABLED",
    "HURON_POLARIS_PROVISIONING_ENABLED",
    "HURON_POLARIS_READERS",
    "HURON_RAW_PROFILES",
    "HURON_ORGANIZATIONS",
    "HURON_LOG_FORMAT",
    "HURON_TELEMETRY_ENABLED",
    "OTEL_SERVICE_NAME",
    "OTEL_EXPORTER_OTLP_ENDPOINT",
    "OTEL_EXPORTER_OTLP_HEADERS",
    "OTEL_EXPORTER_OTLP_PROTOCOL",
    "OTEL_LOGS_EXPORTER",
    "OTEL_TRACES_EXPORTER",
    "OTEL_TRACES_SAMPLER_ARG",
)


@pytest.fixture(autouse=True)
def isolated_service_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep shell settings and Collector credentials out of in-process services."""
    for name in SERVICE_CONFIGURATION:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def restored_logging() -> Iterator[None]:
    """The ``huron`` logger and structlog's configuration as they were before the test.

    A service's startup configures both (``configure_logging``); no test leaves that behind.
    """
    logger = logging.getLogger("huron")
    access = logging.getLogger("uvicorn.access")
    filters = list(access.filters)
    handlers, level, propagate = list(logger.handlers), logger.level, logger.propagate
    configuration = structlog.get_config()
    yield
    for handler in [h for h in logger.handlers if h not in handlers]:
        logger.removeHandler(handler)
        handler.close()
    logger.handlers[:] = handlers
    logger.setLevel(level)
    logger.propagate = propagate
    access.filters[:] = filters
    structlog.configure(**configuration)


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    """A database migrated to head, created once per session."""
    with server_url() as server, migrated_database(server) as url:
        yield url
