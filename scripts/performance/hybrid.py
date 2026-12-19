"""Measure permission-filtered pgvector search and concurrent Valkey reads."""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import random
import subprocess
from contextlib import AsyncExitStack
from pathlib import Path
from time import perf_counter
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit
from uuid import uuid4

import asyncpg
import httpx
from scripts.performance.data import Dataset, seed
from scripts.performance.stack import require_disposable, server_url
from scripts.performance.workload import percentiles
from tests.support.postgres import migrated_database
from tests.support.queries import RecordedStore

from huron.applications.api.search import SearchSettings
from huron.core.lake.discovery import Discovery, Query
from huron.core.metastore.postgres import PostgresStore
from huron.core.security.rbac import Actor
from huron.pkg.cache import Cache
from huron.pkg.valkey import ValkeyCache

if TYPE_CHECKING:
    from collections.abc import Sequence

    from huron.core.lake.discovery import SearchOptions

_MODEL = "synthetic-384-v1"
_DIMENSIONS = 384


def valkey_url() -> str:
    """Require an explicit local cache separate from the application and web sessions."""
    value = os.environ.get("HURON_PERF_VALKEY_URL", "")
    parts = urlsplit(value)
    if (
        parts.scheme not in {"redis", "rediss"}
        or parts.hostname != "127.0.0.1"
        or not parts.port
        or parts.path not in {"", "/"}
        or parts.query
        or parts.fragment
    ):
        raise ValueError(
            "Set HURON_PERF_VALKEY_URL to a disposable primary on 127.0.0.1 with a port"
        )
    for key in ("HURON_CACHE_URL", "HURON_WEB_SESSION_URL", "HURON_TEST_WEB_VALKEY_URL"):
        live = urlsplit(os.environ.get(key, ""))
        if live.hostname in {"localhost", "127.0.0.1", "::1"} and (live.port or 6379) == parts.port:
            raise ValueError("Use a separate Valkey primary for this test")
    return value


def main(argv: Sequence[str] | None = None) -> None:
    """Measure one synthetic database and write a new report."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--samples", type=int, default=50)
    parser.add_argument("--size", type=int, default=10_000)
    args = parser.parse_args(argv)
    if args.output.exists() or args.samples < 1 or args.size < 10_000:
        parser.error("Use a new path, a positive sample count and at least 10000 collections")
    data = Dataset(args.size, 1212)
    server, primary = server_url(), valkey_url()
    asyncio.run(require_disposable(server))
    with migrated_database(server) as database:
        report = asyncio.run(_measure(database, primary, data, args.samples))
    with args.output.open("x") as output:
        json.dump(report, output, indent=2)
        output.write("\n")


class _Primary(ValkeyCache):
    """Count actual GET commands separately from application requests."""

    reads = 0

    async def read(self, key: bytes) -> bytes | None:
        self.reads += 1
        return await super().read(key)


async def _prepare(database: str, data: Dataset, vector: list[float]) -> dict[str, Any]:
    db = await asyncpg.connect(database)
    try:
        await db.execute("create extension if not exists vector")
        await seed(db, data.size, data.seed)
        await db.execute(
            """update huron.search_jobs set model=$1,embedding=$2::real[],next_attempt=null""",
            _MODEL,
            vector,
        )
        await db.execute("analyze")
        settings = await db.fetchrow(
            """select current_setting('server_version') as version,
                current_setting('work_mem') as work_mem, extversion as pgvector
                from pg_extension where extname='vector'"""
        )
        assert settings is not None
        return dict(settings)
    finally:
        await db.close()


async def _measure(database: str, primary: str, data: Dataset, samples: int) -> dict[str, Any]:
    generator = random.Random(data.seed)
    values = [generator.random() for _ in range(_DIMENSIONS)]
    norm = math.hypot(*values)
    vector = [value / norm for value in values]
    calls = 0

    async def embed(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json={"model": _MODEL, "embedding": vector})

    settings = await _prepare(database, data, vector)
    async with AsyncExitStack() as stack:
        store = PostgresStore(database, pool_size=1)
        await store.connect()
        stack.push_async_callback(store.close)
        backend = _Primary(primary, pool_size=4, timeout=0.25, max_bytes=262144)
        cache = Cache(backend, namespace=f"hybrid-test-{uuid4()}")
        stack.push_async_callback(cache.close)
        client = await stack.enter_async_context(
            httpx.AsyncClient(transport=httpx.MockTransport(embed))
        )
        options = SearchSettings.model_validate(
            {
                "endpoint": "http://fixture.invalid",
                "model": _MODEL,
                "ranking": "hybrid",
                "dimensions": _DIMENSIONS,
            }
        ).options(client, cache)
        searches = {
            role: await _search(store, data, options, role, samples) for role in ("admin", "reader")
        }
        if calls != 1:
            raise RuntimeError("Expected one embedding request followed by Valkey hits")
        payload = json.dumps(vector).encode()
        batches = {
            name: await _batches(cache, backend, payload, keys, samples)
            for name, keys in (
                ("single", ["0"]),
                ("same_key", ["0"] * 16),
                ("distinct_keys", [str(i) for i in range(16)]),
            )
        }
        return {
            "revision": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
            "dirty": bool(
                subprocess.check_output(
                    ["git", "status", "--porcelain", "--", "src", "scripts/performance"]
                )
            ),
            "mode": "serial domain searches, tied distances, synthetic model, one process",
            "postgres": settings,
            "collections": data.size,
            "samples": samples,
            "dimensions": _DIMENSIONS,
            "embedding_requests": calls,
            "search": searches,
            "cache_value_bytes": len(payload),
            "valkey": batches,
        }


async def _search(
    store: PostgresStore, data: Dataset, options: SearchOptions, role: str, samples: int
) -> dict[str, Any]:
    observed = RecordedStore(store)
    service = Discovery(observed, options)
    actor = Actor(role, role, frozenset({"perf-" + role}))
    query = Query("survey", "outflow", kind="collection")
    # Equal distances sort by path, just like the fixture's common heading.
    expected = next(case.paths for case in data.cases(role) if case.name == "common")
    durations = []
    for _ in range(samples + 1):
        observed.statements.clear()
        start = perf_counter()
        page = await service.search(actor, query)
        durations.append(1000 * (perf_counter() - start))
        if tuple(item.path for item in page.items) != expected or any(
            item.reason != "Semantic" for item in page.items
        ):
            raise RuntimeError("Unexpected semantic result, order or visibility")
    statement = next(stmt for stmt in observed.statements if "<=>" in stmt.query)
    async with store.transaction(snapshot=True) as tx:
        await tx.connection.execute("set local plan_cache_mode = force_custom_plan")
        plan = await tx.connection.fetchval(
            "explain (analyze, buffers, format json) " + statement.query, *statement.args
        )
    return {
        "visible": data.visible(role),
        "first_ms": durations[0],
        **percentiles(durations[1:]),
        "temp_written_blocks": plan[0]["Plan"]["Temp Written Blocks"],
        "temp_read_blocks": plan[0]["Plan"]["Temp Read Blocks"],
    }


async def _batches(
    cache: Cache, backend: _Primary, payload: bytes, keys: list[str], samples: int
) -> dict[str, Any]:
    async def prime() -> bytes:
        return payload

    async def unexpected() -> bytes:
        raise RuntimeError("Valkey missed a warm cache entry")

    for key in sorted(set(keys)):
        await cache.get_or_load(key, prime)
    before = backend.reads
    durations = []
    for _ in range(samples):
        start = perf_counter()
        values = await asyncio.gather(*(cache.get_or_load(k, unexpected) for k in keys))
        durations.append(1000 * (perf_counter() - start))
        if any(item != payload for item in values):
            raise RuntimeError("Valkey returned unexpected bytes")
    return {
        "requests_per_batch": len(keys),
        "gets_per_batch": (backend.reads - before) / samples,
        **percentiles(durations),
    }


if __name__ == "__main__":
    main()
