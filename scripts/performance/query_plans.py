"""Measure browse reads and replay each unique statement with PostgreSQL buffer statistics."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import platform
import subprocess
import sys
from collections import Counter
from datetime import UTC, datetime
from functools import partial
from math import ceil
from pathlib import Path
from time import perf_counter
from typing import TYPE_CHECKING, Any

import asyncpg
from scripts.performance.data import Dataset, seed
from scripts.performance.stack import require_disposable, server_url
from tests.support.clock import frozen
from tests.support.lake import SETTINGS, actor
from tests.support.postgres import migrated_database
from tests.support.queries import RecordedStore

from huron.core.lake.bootstrap import build_lake
from huron.core.lake.collections.models import Search
from huron.core.metastore.postgres import PostgresStore

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable


def main() -> None:
    """Create and discard a synthetic database, then write the plans to a new file."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--size", type=int, default=10_000)
    parser.add_argument("--seed", type=int, default=1212)
    parser.add_argument("--samples", type=int, default=20)
    args = parser.parse_args()
    if args.samples < 1 or args.output.exists():
        parser.error("Use a positive sample count and a new output path")
    data = Dataset(args.size, args.seed)
    server = server_url()
    asyncio.run(require_disposable(server))
    with migrated_database(server) as database:
        report = asyncio.run(_measure(database, data, args.samples))
    with args.output.open("x") as output:
        json.dump(report, output, indent=2)
        output.write("\n")


async def _measure(database: str, data: Dataset, samples: int) -> dict[str, Any]:
    connection = await asyncpg.connect(database)
    try:
        await seed(connection, data.size, data.seed)
        await connection.execute("analyze")
        settings = await connection.fetch(
            "select name, setting, unit from pg_settings where name = any($1)",
            ["server_version", "work_mem", "shared_buffers", "max_connections", "lc_collate"],
        )
    finally:
        await connection.close()
    store = PostgresStore(database, pool_size=1)
    await store.connect()
    try:
        observed = RecordedStore(store)
        lake = build_lake(observed, frozen(), SETTINGS)
        reader = actor("reader", "perf-reader")
        admin = actor("admin", "perf-admin")
        path = data.detail.split(".", 1)[1].rsplit(".", 1)[0]
        searches = {
            "catalog-search": Search("observation"),
            "catalog-labels": Search("observation", (("site", "north"), ("band", "red"))),
        }
        actions: dict[str, Callable[[], Awaitable[object]]] = {
            "organizations": lambda: lake.organizations.list(reader),
            "catalogs": lambda: lake.catalogs.list(admin, "survey", limit=25),
            "namespaces": lambda: lake.namespaces.children(reader, "atlas", limit=25),
            "namespace": lambda: lake.namespaces.get(reader, "atlas", path),
            "collections": lambda: lake.collections.list(reader, "atlas", path, limit=25),
            "detail": lambda: lake.collections.get(reader, identifier=data.detail),
        }
        for key, query in searches.items():
            actions[key] = partial(lake.collections.search, reader, "atlas", query, limit=25)
        return {
            "time": datetime.now(UTC).isoformat(),
            "commit": _git("rev-parse", "HEAD"),
            "dirty": bool(_git("status", "--porcelain")),
            "system": platform.platform(),
            "cpus": os.cpu_count(),
            "memory_bytes": _memory(),
            "postgres": [dict(row) for row in settings],
            "size": data.size,
            "seed": data.seed,
            "samples": samples,
            "warmup_calls": 1,
            "pool": 1,
            "mode": "serial domain reads, one local process, no HTTP or shared cache",
            "operations": {
                key: await _inspect(observed, fn, samples) for key, fn in actions.items()
            },
        }
    finally:
        await store.close()


async def _inspect(
    observed: RecordedStore, action: Callable[[], Awaitable[object]], samples: int
) -> dict[str, Any]:
    start = perf_counter()
    expected = await action()
    warmup = perf_counter() - start
    elapsed = []
    for _ in range(samples):
        observed.statements.clear()
        start = perf_counter()
        actual = await action()
        elapsed.append(1000 * (perf_counter() - start))
        if actual != expected:
            raise RuntimeError("A read changed on an immutable fixture")
    counts = Counter(statement.query for statement in observed.statements)
    plans = []
    async with observed.store.transaction() as tx:
        await tx.connection.execute("set transaction read only")
        for statement in observed.statements:
            if calls := counts.pop(statement.query, 0):
                plan = await tx.connection.fetchval(
                    "explain (analyze, buffers, format json) " + statement.query,
                    *statement.args,
                )
                plans.append({"calls": calls, "sql": statement.query, **plan[0]})
    return {
        "warmup_ms": warmup * 1000,
        "errors": 0,
        "duration_ms": sum(elapsed),
        "queries_per_call": len(observed.statements),
        "latency_ms": {f"p{k}": sorted(elapsed)[ceil(samples * k / 100) - 1] for k in (50, 95, 99)},
        "plans": plans,
    }


def _git(*args: str) -> str:
    return subprocess.check_output(["git", *args], text=True).strip()


def _memory() -> int:
    if sys.platform == "darwin":
        return int(subprocess.check_output(["sysctl", "-n", "hw.memsize"]))
    return os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")


if __name__ == "__main__":
    main()
