"""Check the operator's rebuild command and the worker's startup and shutdown boundaries."""

import asyncio
import os
import runpy
import signal
import sys
from collections.abc import Callable
from unittest.mock import AsyncMock, MagicMock

import asyncpg
import pytest
import uvicorn

from huron.applications import indexer
from tests.support.api import INSTANCE_ID


@pytest.fixture(autouse=True)
def worker_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the worker separate from any real database or embedding provider."""
    for name in tuple(os.environ):
        if name.startswith("HURON_"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("HURON_INSTANCE_ID", str(INSTANCE_ID))
    monkeypatch.setenv("HURON_ISSUER", "https://huron.test")
    monkeypatch.setenv("HURON_COMPANY_ISSUER", "https://company.test")
    monkeypatch.setenv("HURON_COMPANY_AUDIENCE", "huron")
    monkeypatch.setenv("HURON_DATABASE_URL", "postgresql://database.test/huron")
    monkeypatch.setattr(sys, "argv", ["indexer"])


@pytest.fixture
def database(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Simulate a PostgreSQL connection with vector and no outstanding work."""
    connection = MagicMock()
    connection.fetchval = AsyncMock(return_value=True)
    connection.fetch = AsyncMock(return_value=[])
    connection.fetchrow = AsyncMock(return_value=None)
    connection.close = AsyncMock()
    monkeypatch.setattr(asyncpg, "connect", AsyncMock(return_value=connection))
    return connection


@pytest.fixture
async def signals(monkeypatch: pytest.MonkeyPatch) -> dict[signal.Signals, Callable[[], None]]:
    """Deliver a shutdown request without affecting the test process."""
    handlers: dict[signal.Signals, Callable[[], None]] = {}
    monkeypatch.setattr(asyncio.get_running_loop(), "add_signal_handler", handlers.__setitem__)
    return handlers


def test_lexical_configuration_rejects_continuous_inference(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Without an internal provider only the one-shot command is available."""
    with pytest.raises(SystemExit) as error:
        runpy.run_path(indexer.__file__, run_name="__main__")
    assert error.value.code == 2
    assert "enable hybrid search" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("hybrid", "message"), [(False, "Rebuilt 0 search records"), (True, "Queued 0 records")]
)
async def test_explicit_rebuild_works_without_contacting_the_model(
    monkeypatch: pytest.MonkeyPatch,
    database: MagicMock,
    signals: dict[signal.Signals, Callable[[], None]],
    capsys: pytest.CaptureFixture[str],
    hybrid: bool,
    message: str,
) -> None:
    """Only a hybrid rebuild requires the extension and requeues embeddings."""
    monkeypatch.setattr(sys, "argv", ["indexer", "--reindex"])
    if hybrid:
        _hybrid(monkeypatch)
    await indexer.main()
    assert capsys.readouterr().out.strip() == message
    assert database.fetchval.await_count == int(hybrid)
    database.close.assert_awaited_once()


async def test_worker_closes_its_connection_when_vector_is_missing(
    monkeypatch: pytest.MonkeyPatch,
    database: MagicMock,
    signals: dict[signal.Signals, Callable[[], None]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Decline a hybrid deployment that lacks its required extension."""
    _hybrid(monkeypatch)
    database.fetchval.return_value = False
    with pytest.raises(SystemExit) as error:
        await indexer.main()
    assert error.value.code == 2
    assert "vector extension" in capsys.readouterr().err
    database.close.assert_awaited_once()


@pytest.mark.parametrize("metrics", [False, True])
async def test_idle_worker_stops_on_shutdown_or_metrics_exit(
    monkeypatch: pytest.MonkeyPatch,
    database: MagicMock,
    signals: dict[signal.Signals, Callable[[], None]],
    metrics: bool,
) -> None:
    """Stop both tasks together and close the database even with no pending jobs."""
    _hybrid(monkeypatch)
    servers: list[uvicorn.Server] = []

    async def serve(server: uvicorn.Server) -> None:
        servers.append(server)

    monkeypatch.setattr(uvicorn.Server, "serve", serve)
    if metrics:
        monkeypatch.setenv("HURON_METRICS_TOKEN", "test-only")
    else:
        database.fetchrow.side_effect = lambda *_: signals[signal.SIGTERM]()
    async with asyncio.timeout(5):
        await indexer.main()
    assert set(signals) == {signal.SIGINT, signal.SIGTERM}
    assert len(servers) == int(metrics)
    assert all(server.should_exit for server in servers)
    database.close.assert_awaited_once()


def _hybrid(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        "HURON_SEARCH", '{"ranking":"hybrid","endpoint":"https://model.test","model":"local"}'
    )
