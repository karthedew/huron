"""Compare scientific retrieval modes and the effect of post-filtering HNSW neighbors."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import platform
import subprocess
import sys
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from statistics import mean
from time import perf_counter
from typing import TYPE_CHECKING, Any

import asyncpg
import httpx
from scripts.performance.stack import require_disposable, server_url
from scripts.performance.workload import percentiles
from tests.support.catalog import catalog, collection, namespace, tree
from tests.support.postgres import migrated_database

from huron.applications.api.search import SearchSettings
from huron.applications.embeddings import InternalEmbeddings
from huron.applications.indexer import Indexer
from huron.core.lake.collections.models import State
from huron.core.lake.discovery import Discovery, Query, SearchOptions
from huron.core.metastore.postgres import PostgresStore
from huron.core.metastore.search.jobs import IndexQueue
from huron.core.security.rbac import Actor, Role, Scope

if TYPE_CHECKING:
    from collections.abc import Sequence

    from huron.core.lake.discovery.provider import Embeddings


# A deterministic test double exercises retrieval and rank fusion without a model.
# Use the deployment's own model to measure actual discovery quality.
_TOPICS = (
    ("swepam", "Solar wind velocity", "speed of particles escaping the sun"),
    ("mag", "Interplanetary magnetic field", "magnetometer readings in space"),
    ("sst", "Ocean surface temperature", "how warm is the sea"),
    ("cryo", "Glacier mass balance", "ice accumulation and melting"),
    ("aod", "Aerosol optical depth", "haze from airborne particles"),
    ("lunar", "Lunar regolith spectra", "moon dust reflectance"),
    ("quake", "Seismic waveforms", "ground motion after an earthquake"),
    ("corona", "Coronal mass ejections", "solar eruptions"),
    ("ion", "Ionospheric electron density", "charged particles in the upper atmosphere"),
    ("rain", "Precipitation climatology", "long term rainfall patterns"),
)
_READER = Actor("reader", "Reader", frozenset({"readers"}))


@dataclass(frozen=True, slots=True)
class Judgment:
    """One query with one relevant identifier. Missing ranks count as zero."""

    category: str
    expected: str
    returned: tuple[str, ...]

    def rank(self, k: int) -> int:
        """Return a one-based position, or zero for a miss."""
        top = self.returned[:k]
        return top.index(self.expected) + 1 if self.expected in top else 0


def scores(judgments: Sequence[Judgment], k: int = 5) -> dict[str, float]:
    """Use the full K denominator for precision, even for short result lists."""
    if k < 1 or not judgments:
        raise ValueError("use at least one judgment and a positive K")
    ranks = [j.rank(k) for j in judgments]
    exact = [j.rank(k) == 1 for j in judgments if j.category == "identifier"]
    semantic = [bool(j.rank(k)) for j in judgments if j.category == "semantic"]
    hits = sum(bool(r) for r in ranks)
    return {
        f"recall@{k}": hits / len(ranks),
        f"precision@{k}": hits / (k * len(ranks)),
        "mrr": mean(1 / r if r else 0 for r in ranks),
        "identifier_accuracy": mean(exact) if exact else 0,
        "semantic_success": mean(semantic) if semantic else 0,
    }


def main() -> None:
    """Run on a marked cluster in a fresh database. Never load a production configuration."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--search-config", type=Path, help="JSON object for the search setting only"
    )
    parser.add_argument("--neighbors", type=int, default=10000)
    args = parser.parse_args()
    if args.output.exists() or args.neighbors < 1000:
        parser.error("choose a new output path and at least 1000 neighbors")
    settings = None
    if args.search_config:
        settings = SearchSettings.model_validate_json(args.search_config.read_text())
        if settings.ranking != "hybrid":
            parser.error("set ranking to hybrid in the test configuration")
    server = server_url()
    asyncio.run(require_disposable(server))
    with migrated_database(server) as database:
        report = asyncio.run(_run(database, settings, args.neighbors))
    with args.output.open("x") as output:
        json.dump(report, output, indent=2)
        output.write("\n")


class _Fixture:
    model = "deterministic-topic-fixture-v1"

    async def embed(self, text: str) -> tuple[float, ...]:
        for index, (_, title, paraphrase) in enumerate(_TOPICS):
            if title in text or text == paraphrase:
                return tuple(float(i == index) for i in range(len(_TOPICS) + 1))
        return (0.0,) * len(_TOPICS) + (1.0,)


async def _run(database: str, settings: SearchSettings | None, neighbors: int) -> dict[str, Any]:
    db = await asyncpg.connect(database)
    store = PostgresStore(database, pool_size=2)
    try:
        await db.execute("create extension if not exists vector")
        await store.connect()
        async with httpx.AsyncClient(trust_env=False) as client:
            options = settings.options(client) if settings else SearchOptions(embeddings=_Fixture())
            model = options.embeddings
            assert model is not None
            worker_model = (
                InternalEmbeddings(client, settings, indexing=True) if settings else model
            )
            report = await _environment(db)
            report["model"] = model.model
            report["collections"] = len(_TOPICS) + 2
            report["indexing"] = await _populate(store, db, worker_model, options)
            for name, config in [("lexical", SearchOptions()), ("hybrid", options)]:
                report[name] = await _evaluate(Discovery(store, config))
            report["neighbors"] = await _neighbors(db, neighbors)
            return report
    finally:
        await db.close()
        await store.close()


async def _environment(db: asyncpg.Connection) -> dict[str, Any]:
    def git(*args: str) -> str:
        return subprocess.check_output(["git", *args], text=True).strip()

    memory = (
        int(subprocess.check_output(["sysctl", "-n", "hw.memsize"]))
        if sys.platform == "darwin"
        else os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    )
    postgres = await db.fetchrow("""
            select current_setting('server_version') as version,
            current_setting('shared_buffers') as shared_buffers,
            current_setting('work_mem') as work_mem,extversion as pgvector
            from pg_extension where extname='vector'
        """)
    assert postgres is not None
    return {
        "utc": datetime.now(UTC).isoformat(),
        "revision": git("rev-parse", "HEAD"),
        "dirty": bool(git("status", "--porcelain")),
        "host": platform.platform(),
        "cpus": os.cpu_count(),
        "memory_bytes": memory,
        "postgres": dict(postgres),
        "mode": "direct domain, one reader, one worker, pool=2, no HTTP frontend or cache",
        "capacity": "not tested",
    }


async def _populate(
    store: PostgresStore, db: asyncpg.Connection, model: Embeddings, options: SearchOptions
) -> dict[str, Any]:
    org, cat, ns = await tree(store)
    other = catalog(org, cat.schema_id, "hidden")
    hidden = namespace(other, "private")
    rows = [collection(cat, ns, name, metadata={"title": title}) for name, title, _ in _TOPICS]
    async with store.transaction() as tx:
        await tx.grants.replace(Scope.catalog(cat.id), Role.READER, ["readers"], "test")
        await tx.catalogs.insert(other)
        await tx.namespaces.insert(hidden)
        await tx.collections.insert(collection(other, hidden, "private", metadata=rows[0].metadata))
        await tx.collections.insert(
            collection(cat, ns, "draft", state=State.DRAFT, metadata=rows[0].metadata)
        )
        for record in rows:
            await tx.collections.insert(record)
    worker = Indexer(IndexQueue(db), model)
    search = Discovery(store, options)
    start = perf_counter()
    times = []
    read_times = []

    async def consume() -> None:
        while await worker.step():
            times.append(1000 * (perf_counter() - start))

    async with asyncio.TaskGroup() as tasks:
        running = tasks.create_task(consume())
        async with store.transaction() as tx:
            await tx.collections.update(replace(rows[0], version=2))
        while not running.done():
            before = perf_counter()
            results = await search.search(
                _READER, Query(org.name, rows[0].identifier, kind="collection")
            )
            read_times.append(1000 * (perf_counter() - before))
            if results.items[0].id != rows[0].id or not {i.id for i in results.items} <= {
                r.id for r in rows
            }:
                raise RuntimeError("incorrect search during indexing")
    await consume()
    if await db.fetchval("select count(*) from huron.search_jobs where next_attempt is not null"):
        raise RuntimeError("embedding failures left work pending")
    return {
        "from_commit_ms": percentiles(times),
        "jobs": len(times),
        "searches_during_indexing": len(read_times),
        "search_ms": percentiles(read_times),
    }


async def _evaluate(search: Discovery) -> dict[str, Any]:
    allowed = {f"heliophysics.solar-wind.{topic[0]}" for topic in _TOPICS}
    times = []
    judgments = []
    await search.search(_READER, Query("helio", "velocity", kind="collection"))
    start = perf_counter()
    for name, title, synonym in _TOPICS:
        path = f"heliophysics.solar-wind.{name}"
        for category, text in [("identifier", path), ("lexical", title), ("semantic", synonym)]:
            before = perf_counter()
            result = await search.search(
                _READER, Query("helio", text, kind="collection", drafts=True), limit=5
            )
            times.append(1000 * (perf_counter() - before))
            paths = tuple(row.path for row in result.items)
            if set(paths) - allowed:
                raise RuntimeError("unauthorized discovery result")
            judgments.append(Judgment(category, path, paths))
    elapsed = perf_counter() - start
    return {
        "queries": len(times),
        "elapsed_seconds": elapsed,
        "queries_per_second": len(times) / elapsed,
        "warmup_queries": 1,
        "errors": 0,
        "unauthorized": 0,
        **scores(judgments),
        **percentiles(times),
    }


async def _neighbors(db: asyncpg.Connection, count: int) -> dict[str, Any]:
    """Compare exact and post-filtered approximate rankings in an isolated temporary table."""
    await db.execute("create temporary table points(id int, catalog int, draft bool, v vector(32))")
    await db.fetchval("select setseed(0.1212)")
    await db.execute(
        """insert into points
        select i,i%100,i%7=0,array(select (random()+i*0)::real from generate_series(1,32))::vector
        from generate_series(1,$1::int) i""",
        count,
    )
    await db.execute("create index approximate on points using hnsw(v vector_cosine_ops)")
    await db.execute("analyze points")
    vectors = await db.fetch("select v::text as v from points order by id limit 20")
    report: dict[str, Any] = {
        "points": count,
        "dimensions": 32,
        "ef_search": await db.fetchval("show hnsw.ef_search"),
    }
    for visible in (1, 10, 100):
        results = []
        timings: dict[str, list[float]] = {"exact": [], "hnsw": []}
        for row in vectors:
            outputs = {}
            for strategy in timings:
                distance = "v <=> $2::text::vector"
                if strategy == "exact":
                    distance = f"({distance}) + 0"
                sql = (
                    "select id from points where catalog<$1 and not draft "
                    f"order by {distance} limit 5"
                )
                before = perf_counter()
                rows = await db.fetch(sql, visible, row["v"])
                timings[strategy].append(1000 * (perf_counter() - before))
                outputs[strategy] = {r["id"] for r in rows}
                if any(i % 100 >= visible or i % 7 == 0 for i in outputs[strategy]):
                    raise RuntimeError("unauthorized vector result")
            results.append(len(outputs["exact"] & outputs["hnsw"]) / 5)
        plan = await db.fetch("explain (analyze,buffers) " + sql, visible, vectors[0]["v"])
        report[f"visible_{visible}_percent"] = {
            "queries_per_mode": len(results),
            "recall@5": mean(results),
            "unauthorized": 0,
            **{key: percentiles(times) for key, times in timings.items()},
            "plan": [line[0] for line in plan],
        }
    return report


if __name__ == "__main__":
    main()
