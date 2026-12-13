"""Only generated requests contribute to a private performance report."""

from __future__ import annotations

import asyncio
import json
import sys
from collections import Counter
from contextvars import ContextVar
from pathlib import Path
from typing import Any, cast
from uuid import UUID

import asyncpg
import httpx
import pytest
from fastapi import FastAPI
from scripts.performance import telemetry

from huron.core.lake.discovery import Candidate, Query
from huron.core.lake.discovery.ranking import Ranking


async def test_only_request_totals_and_route_templates_survive_a_trial(tmp_path: Path) -> None:
    app = FastAPI()

    @app.get("/lookup/{secret}")
    async def lookup(secret: str, rows: int) -> dict[str, str]:
        page = Ranking(Query("org", secret), 10, None)
        for i in range(rows):
            await asyncio.sleep(0)
            page.consider(Candidate(UUID(int=i), 1, "collection", "c", str(i), secret))
        page.results("digest", False)
        return {"answer": secret}

    trace = tmp_path / "requests.jsonl"
    sampler = telemetry.Telemetry(_database(), trace, {})
    with trace.open("w") as output, telemetry._instrumented(app, output) as measured:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=measured), base_url="http://test"
        ) as client:
            await client.get("/lookup/warmup?rows=100")
            await sampler.start()
            replies = await asyncio.gather(
                client.get("/lookup/private?rows=2", headers={"authorization": "confidential"}),
                client.get("/lookup/record?rows=3"),
                client.get("/hidden?query=private"),
            )
            report = await sampler.finish()
    assert [r.status_code for r in replies] == [200, 200, 404]
    assert report["api_requests"] == 3
    counts = report["routes"]["GET /lookup/{secret}"]
    assert counts["requests"] == 2 and counts["candidate_rows"] == 5
    assert counts["response_bytes"] == sum(len(r.content) for r in replies[:2])
    assert counts["elapsed_ms"] >= counts["ranking_ms"] > 0
    assert report["routes"]["GET unmatched"]["requests"] == 1
    raw = trace.read_text()
    for text in ("private", "record", "confidential", "hidden", "rows="):
        assert text not in raw
    assert sorted(json.loads(line)[1].get("candidate_rows", 0) for line in raw.splitlines()) == [
        0,
        2,
        3,
        100,
    ]


async def test_sampler_separates_counters_from_gauges_and_limits_pressure_to_sustained_periods(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    times = iter([0, 31, 35, 54, 112, 115])
    monkeypatch.setattr(telemetry, "monotonic", lambda: next(times))
    sampler = telemetry.Telemetry(_database(waiters=[2, 1, 0, 1, 2, 1]), tmp_path / "log", {})
    await sampler.start()
    for _ in range(4):
        await sampler._sample()
        assert not sampler.exhausted
    report = await sampler.finish()
    assert report["exhausted"] and report["exhaustion_reason"] == "database lock waits"
    assert report["routes"] == {} and report["api_requests"] == 0
    assert report["database"] == {
        "tup_fetched": 50,
        "peak_connections": 4,
        "peak_lock_waiters": 2,
        "peak_active": 1,
        "block_size": 8192,
        "track_io_timing": "off",
    }


async def test_private_process_cpu_and_memory_ignore_other_processes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    times = iter([0, 1, 62])
    output = iter([b"77 0:35.02 4000", b"77 0:36.02 7000", b"77 1:37.02 5000"])

    class Ps:
        async def communicate(self) -> tuple[bytes, bytes]:
            return next(output), b""

    async def launch(*args: str, **kwargs: Any) -> Ps:
        assert args[:3] == ("ps", "-p", "77")
        return Ps()

    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(telemetry, "monotonic", lambda: next(times))
    monkeypatch.setattr(asyncio, "create_subprocess_exec", launch)
    sampler = telemetry.Telemetry(_database(), tmp_path / "log", {"api": 77})
    await sampler.start()
    await sampler._sample()
    report = await sampler.finish()
    assert report["processes"] == {
        "api": {"cpu_seconds": 62.0, "cpu_percent": 100.0, "peak_rss_kib": 7000}
    }
    assert report["exhausted"] and report["exhaustion_reason"] == "api CPU"


async def test_io_measurement_counts_failed_queries_and_excludes_startup() -> None:
    trace: ContextVar[Counter[str] | None] = ContextVar("request", default=None)

    async def acquire() -> str:
        return "connected"

    async def query() -> None:
        raise TimeoutError

    connection = telemetry._timed_io(acquire, "acquire", trace)
    assert await connection() == "connected"
    totals: Counter[str] = Counter()
    trace.set(totals)
    assert await connection() == "connected"
    with pytest.raises(TimeoutError):
        await telemetry._timed_io(query, "query", trace)()
    assert totals["acquisitions"] == totals["query_calls"] == 1
    assert totals["query_ns"] > 0 and totals["acquire_ns"] > 0


async def test_missing_database_statistics_stop_the_sample(tmp_path: Path) -> None:
    class Missing:
        async def fetchrow(self, statement: str) -> None:
            return None

    database = cast("asyncpg.Connection[asyncpg.Record]", Missing())
    with pytest.raises(RuntimeError, match="no statistics"):
        await telemetry.Telemetry(database, tmp_path / "log", {}).start()


def test_startup_rejects_an_application_database(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PERF_PORT", "34199")
    monkeypatch.setenv("HURON_INSTANCE_ID", str(UUID(int=1)))
    monkeypatch.setenv("HURON_ISSUER", "http://127.0.0.1:34199")
    monkeypatch.setenv("HURON_COMPANY_ISSUER", "http://127.0.0.1:34198")
    monkeypatch.setenv("HURON_COMPANY_AUDIENCE", "test")
    monkeypatch.setenv("HURON_DATABASE_URL", "postgresql://example/huron")
    with pytest.raises(ValueError, match="disposable test database"):
        telemetry.main()


def _database(waiters: list[int] | None = None) -> asyncpg.Connection[asyncpg.Record]:
    class Database:
        calls = 0

        async def fetchrow(self, statement: str) -> dict[str, Any]:
            self.calls += 1
            return {
                "connections": 4,
                "active": 1,
                "lock_waiters": waiters[self.calls - 1] if waiters else 0,
                "block_size": 8192,
                "track_io_timing": "off",
                "tup_fetched": 10 * self.calls,
            }

    return cast("asyncpg.Connection[asyncpg.Record]", Database())
