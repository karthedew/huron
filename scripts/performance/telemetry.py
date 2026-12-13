"""Instrument only the private benchmark API. Collect resource deltas per trial."""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
from collections import Counter, defaultdict
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from pathlib import Path
from time import monotonic, perf_counter_ns
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from scripts.performance.workload import percentiles

from huron.core.lake.discovery.ranking import Ranking
from huron.pkg.metrics import Metrics

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Generator
    from typing import TextIO

    import asyncpg
    from starlette.types import ASGIApp, Message, Receive, Scope, Send

type _Trace = ContextVar[Counter[str] | None]
type _Usage = dict[str, tuple[float, int]]

_STATS = """
select tup_returned, tup_fetched, tup_inserted, tup_updated, tup_deleted,
       blks_read, blks_hit, temp_bytes, temp_files, blk_read_time, blk_write_time,
       deadlocks, xact_commit, xact_rollback,
       current_setting('track_io_timing') as track_io_timing,
       current_setting('block_size')::int as block_size,
       activity.connections, activity.active, activity.lock_waiters
from pg_stat_database cross join (
    select count(*) as connections,
           count(*) filter (where state = 'active') as active,
           count(*) filter (where wait_event_type = 'Lock') as lock_waiters
    from pg_stat_activity
    where datname = current_database() and pid <> pg_backend_pid()
) as activity
where datname = current_database()
"""


class Telemetry:
    """Sample one scratch database and the named processes during an interval."""

    def __init__(
        self, db: asyncpg.Connection[asyncpg.Record], metrics: Path, pids: dict[str, int]
    ) -> None:
        self.db = db
        self.metrics = metrics
        self.pids = pids
        self.exhausted = False
        self.exhaustion_reason = ""
        self._pressure: dict[str, float] = {}
        self._peak: Counter[str] = Counter()
        self._rss: Counter[str] = Counter()
        self._previous: _Usage = {}
        self._last = 0.0
        self._done = asyncio.Event()

    async def start(self) -> None:
        """Start after login or warmup. Count only new entries in the shared trace."""
        self._initial, self._cpu = await self._sample()
        self._started = self._last
        self._offset = self.metrics.stat().st_size if self.metrics.exists() else 0
        self._task = asyncio.create_task(self._poll())

    async def finish(self) -> dict[str, Any]:
        """Stop sampling and sum timed requests by route, including web fan-out."""
        self._done.set()
        await self._task
        final, usage = await self._sample()
        duration = max(self._last - self._started, 1e-9)
        processes = {}
        for name, (cpu, _) in usage.items():
            if name in self._cpu:
                delta = max(0.0, cpu - self._cpu[name][0])
                processes[name] = {
                    "cpu_seconds": round(delta, 3),
                    "cpu_percent": round(100 * delta / duration, 2),
                    "peak_rss_kib": self._rss[name],
                }
        routes, pool = _routes(self.metrics, self._offset)
        return {
            "api_requests": sum(values["requests"] for values in routes.values()),
            "routes": routes,
            "pool": pool,
            "processes": processes,
            "database": self._deltas(final),
            "exhausted": self.exhausted,
            "exhaustion_reason": self.exhaustion_reason,
        }

    def _deltas(self, final: dict[str, Any]) -> dict[str, Any]:
        values = {}
        for key, value in final.items():
            if key in self._peak:
                values["peak_" + key] = self._peak[key]
            elif key in {"track_io_timing", "block_size"}:
                values[key] = value
            else:
                values[key] = round(value - self._initial[key], 3)
        return values

    async def _poll(self) -> None:
        while not self._done.is_set():
            try:
                await asyncio.wait_for(self._done.wait(), 1)
            except TimeoutError:
                await self._sample()

    async def _sample(self) -> tuple[dict[str, Any], _Usage]:
        row = await self.db.fetchrow(_STATS)
        if row is None:
            raise RuntimeError("The test database has no statistics")
        usage = await _processes(self.pids)
        now = monotonic()
        for key in ("connections", "active", "lock_waiters"):
            self._peak[key] = max(self._peak[key], row[key])
        self._watch("database lock waits", row["lock_waiters"] > 0, now)
        for name, (cpu, rss) in usage.items():
            self._rss[name] = max(self._rss[name], rss)
            if name in self._previous and now - self._last >= 0.5:
                fraction = (cpu - self._previous[name][0]) / (now - self._last)
                self._watch(name + " CPU", fraction >= 0.95, now)
        self._previous = usage
        self._last = now
        return dict(row), usage

    def _watch(self, reason: str, busy: bool, now: float) -> None:
        if not busy:
            self._pressure.pop(reason, None)
        elif now - self._pressure.setdefault(reason, now) >= 60:
            self.exhausted = True
            self.exhaustion_reason = reason


def main() -> None:
    """Serve Huron on loopback, using only the benchmark's fresh database."""
    import uvicorn

    from huron.applications.api.app import create_app
    from huron.applications.api.settings import Settings

    port = int(os.environ["PERF_PORT"])
    settings = Settings()  # pyright: ignore
    dsn = urlsplit(settings.database_url)
    if (
        settings.store != "postgres"
        or dsn.scheme != "postgresql"
        or dsn.query
        or dsn.fragment
        or not re.fullmatch(r"/huron_test_[a-f0-9]{12}", dsn.path)
        or settings.issuer != f"http://127.0.0.1:{port}"
    ):
        raise ValueError("Use a disposable test database and a loopback issuer")
    app = create_app(settings)
    with (
        Path(os.environ["PERF_METRICS"]).open("a", encoding="utf-8") as output,
        _instrumented(app, output) as measured,
    ):
        uvicorn.run(measured, host="127.0.0.1", port=port, access_log=False, log_level="warning")


@contextmanager
def _instrumented(app: ASGIApp, output: TextIO) -> Generator[ASGIApp]:
    # Instrument the actual pool and ranking calls in this child only. Context variables
    # isolate overlapping requests. Time cursor fetches per batch, not per buffered row.
    from asyncpg import cursor, pool

    trace: _Trace = ContextVar("request_metrics", default=None)
    with ExitStack() as restore:
        for owner, name, kind in (
            (pool.Pool, "_acquire", "acquire"),
            (pool.Pool, "release", "release"),
            (pool.PoolConnectionProxy, "fetch", "query"),
            (pool.PoolConnectionProxy, "fetchrow", "query"),
            (pool.PoolConnectionProxy, "fetchval", "query"),
            (pool.PoolConnectionProxy, "execute", "query"),
            (cursor.BaseCursor, "_bind_exec", "query"),
            (cursor.BaseCursor, "_exec", "query"),
        ):
            original = getattr(owner, name)
            restore.callback(setattr, owner, name, original)
            setattr(owner, name, _timed_io(original, kind, trace))
        for name in ("consider", "results"):
            original = getattr(Ranking, name)
            restore.callback(setattr, Ranking, name, original)
            setattr(Ranking, name, _timed_rank(original, trace, name == "consider"))
        count = Metrics.count

        def record(self: Metrics, name: str, amount: int = 1, operation: str = "") -> None:
            counters = trace.get()
            if counters is not None:
                if name == "search_candidates":
                    counters["candidate_rows"] += amount
                if name == "cache_requests":
                    counters["cache_" + operation] += amount
            count(self, name, amount, operation)

        attribute = "count"
        restore.callback(setattr, Metrics, attribute, count)
        setattr(Metrics, attribute, record)
        yield _Recorder(app, output, trace)


class _Request(Counter[str]):
    """Track overlapping checkouts only during the current HTTP request."""

    def __init__(self) -> None:
        super().__init__(requests=1)
        self.checkouts: dict[int, int] = {}
        self.samples: dict[str, list[int]] = defaultdict(list)


class _Recorder:
    def __init__(self, app: ASGIApp, output: TextIO, trace: _Trace) -> None:
        self.app, self.output, self.trace = app, output, trace

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        counters = _Request()
        token = self.trace.set(counters)
        start = perf_counter_ns()

        async def observe(message: Message) -> None:
            if message["type"] == "http.response.body":
                counters["response_bytes"] += len(message.get("body", b""))
            await send(message)

        try:
            await self.app(scope, receive, observe)
        finally:
            self.trace.reset(token)
            counters["elapsed_ns"] = perf_counter_ns() - start
            # Store only a route template. Never record URLs, headers, bodies or SQL.
            path = getattr(scope.get("route"), "path", "unmatched")
            route = f"{scope['method']} {path}"
            self.output.write(json.dumps([route, dict(counters, pool=counters.samples)]) + "\n")
            self.output.flush()


def _timed_io(
    call: Callable[..., Awaitable[Any]], kind: str, trace: _Trace
) -> Callable[..., Awaitable[Any]]:
    async def timed(*args: Any, **kwargs: Any) -> Any:
        counters = trace.get()
        if counters is None:
            return await call(*args, **kwargs)
        start = perf_counter_ns()
        if kind == "release" and isinstance(counters, _Request):
            connection = args[1] if len(args) > 1 else kwargs["connection"]
            acquired = counters.checkouts.pop(id(connection), None)
            if acquired is not None:
                counters["hold_ns"] += start - acquired
                counters.samples["hold"].append(start - acquired)
        try:
            result = await call(*args, **kwargs)
        except BaseException:
            counters[kind + "_ns"] += perf_counter_ns() - start
            if kind != "query":
                counters[kind + "_failures"] += 1
            raise
        else:
            end = perf_counter_ns()
            counters[kind + "_ns"] += end - start
            if kind != "query" and isinstance(counters, _Request):
                counters.samples[kind].append(end - start)
                if kind == "acquire":
                    counters.checkouts[id(result)] = end
            return result
        finally:
            key = {"acquire": "acquisitions", "query": "query_calls", "release": "releases"}
            counters[key[kind]] += 1

    return timed


def _timed_rank(call: Callable[..., Any], trace: _Trace, candidate: bool) -> Callable[..., Any]:
    def timed(*args: Any, **kwargs: Any) -> Any:
        counters = trace.get()
        if counters is None:
            return call(*args, **kwargs)
        start = perf_counter_ns()
        try:
            return call(*args, **kwargs)
        finally:
            counters["ranking_ns"] += perf_counter_ns() - start
            if candidate:
                counters["candidate_rows"] += 1

    return timed


class _PoolTimes:
    """Combine individual checkouts, never averages or request-level percentiles."""

    def __init__(self) -> None:
        self.samples: dict[str, list[float]] = defaultdict(list)
        self.totals: Counter[str] = Counter()

    def add(self, samples: dict[str, list[int]], fields: dict[str, int]) -> None:
        for phase, durations in samples.items():
            self.samples[phase].extend(ns / 1e6 for ns in durations)
        self.totals.update(fields)

    def report(self) -> dict[str, Any]:
        return {
            phase: {
                "count": len(self.samples[phase]),
                "failures": self.totals[phase + "_failures"],
                "total_ms": round(self.totals[phase + "_ns"] / 1e6, 3),
                **percentiles(self.samples[phase]),
            }
            for phase in ("acquire", "hold", "release")
        }


def _routes(metrics: Path, offset: int) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    pool = _PoolTimes()
    by_route: dict[str, _PoolTimes] = defaultdict(_PoolTimes)
    if not metrics.exists():
        return {}, pool.report()
    totals: dict[str, Counter[str]] = defaultdict(Counter)
    times: dict[str, list[float]] = defaultdict(list)
    with metrics.open("rb") as stream:
        stream.seek(offset)
        for line in stream:
            if line.endswith(b"\n"):
                route, fields = json.loads(line)
                samples = fields.pop("pool", {})
                by_route[route].add(samples, fields)
                pool.add(samples, fields)
                totals[route].update(fields)
                times[route].append(fields["elapsed_ns"] / 1e6)
    return {
        route: {
            **percentiles(times[route]),
            "pool": by_route[route].report(),
            **{
                k: values[k]
                for k in (
                    "requests",
                    "response_bytes",
                    "acquisitions",
                    "query_calls",
                    "candidate_rows",
                    "cache_hit",
                    "cache_miss",
                    "cache_error",
                )
            },
            **{
                k + "_ms": round(values[k + "_ns"] / 1e6, 3)
                for k in ("elapsed", "acquire", "hold", "release", "query", "ranking")
            },
        }
        for route, values in sorted(totals.items())
    }, pool.report()


async def _processes(pids: dict[str, int]) -> _Usage:
    if not pids:
        return {}
    if sys.platform.startswith("linux"):
        return _linux_processes(pids)
    # Darwin reports cumulative user+system time to centiseconds. Read no command lines.
    process = await asyncio.create_subprocess_exec(
        "ps",
        "-p",
        ",".join(map(str, pids.values())),
        "-o",
        "pid=",
        "-o",
        "time=",
        "-o",
        "rss=",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    output, _ = await process.communicate()
    by_pid = {pid: name for name, pid in pids.items()}
    usage = {}
    for line in output.decode().splitlines():
        pid, stamp, rss = line.split()
        days, _, clock = stamp.rpartition("-")
        seconds = 0.0
        for part in clock.split(":"):
            seconds = 60 * seconds + float(part)
        usage[by_pid[int(pid)]] = (seconds + int(days or "0") * 86400, int(rss))
    return usage


def _linux_processes(pids: dict[str, int]) -> _Usage:
    ticks, page = os.sysconf("SC_CLK_TCK"), os.sysconf("SC_PAGE_SIZE")
    usage = {}
    for name, pid in pids.items():
        try:
            # /proc/<pid>/stat fields 14, 15 and 24. The executable in (field 2)
            # can contain spaces or parentheses.
            stats = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        except FileNotFoundError:
            continue
        usage[name] = ((int(stats[11]) + int(stats[12])) / ticks, int(stats[21]) * page // 1024)
    return usage


if __name__ == "__main__":
    main()
