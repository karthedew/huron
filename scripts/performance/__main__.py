"""Run with python -m scripts.performance from the repository root."""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import platform
import subprocess
import sys
import tempfile
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import asyncpg
from scripts.performance.client import Incorrect
from scripts.performance.data import ROLES, Dataset, seed
from scripts.performance.generator import TIMEOUT, Driver, driver
from scripts.performance.stack import deployment, server_url
from scripts.performance.telemetry import Telemetry
from scripts.performance.workload import TARGETS, Step, Stop
from tests.support.postgres import migrated_database

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

SIZES = (10_000, 100_000, 1_000_000)
USERS = (1, 10, 25, 50, 100, 200, 500)


def options(argv: list[str]) -> argparse.Namespace:
    """Preview the full schedule by default. Running a test requires an explicit mode."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["plan", "smoke", "run"], nargs="?", default="plan")
    parser.add_argument("--sizes", type=int, nargs="+", choices=SIZES, default=SIZES)
    parser.add_argument("--users", type=int, nargs="+", choices=USERS, default=USERS)
    parser.add_argument("--surfaces", nargs="+", choices=["api", "web"], default=["api", "web"])
    parser.add_argument(
        "--workloads", nargs="+", choices=["search", "mixed"], default=["search", "mixed"]
    )
    parser.add_argument("--warmup", type=int, default=120)
    parser.add_argument("--seconds", type=int, default=600)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--pool", type=int, default=10)
    parser.add_argument("--seed", type=int, default=1212)
    parser.add_argument("--rates", nargs="+", type=float, help="Separate open loop in actions/s")
    parser.add_argument("--soak", action="store_true", help="Add soak, spike and recovery")
    parser.add_argument("--generator-host", help="Optional SSH alias of a dedicated test host")
    parser.add_argument("--checkout", default="huron", help="Huron checkout on the generator")
    parser.add_argument("--output", type=Path, help="New JSON report file")
    args = parser.parse_args(argv)
    if args.mode == "smoke":
        args.sizes, args.users = [10000], [1]
        args.warmup, args.seconds, args.repeats = 0, 10, 1
        args.rates, args.soak = [1.0], False
    if args.warmup < 0 or min(args.seconds, args.repeats, args.pool) < 1:
        parser.error("Use positive settings. Warmup can be zero.")
    if args.rates and any(not math.isfinite(r) or r <= 0 for r in args.rates):
        parser.error("Rates must be finite and positive")
    if args.soak and not args.rates:
        parser.error("Choose --rates to establish a passing rate before the soak")
    args.users = sorted({1, *args.users})
    args.rates = sorted(set(args.rates or []))
    if args.mode != "plan" and not args.output:
        parser.error("Set --output to a new JSON file")
    return args


def main(argv: list[str]) -> int:
    """Create a new scratch database per scale and save results after each interval."""
    args = options(argv)
    config = vars(args).copy()
    for key in ("output", "checkout", "generator_host"):
        del config[key]
    config.update(
        generator="ssh" if args.generator_host else "local",
        targets_ms=TARGETS,
        timeout_seconds=TIMEOUT,
        think_seconds=[2, 5],
        web_api_timeout_seconds=10,
        replicas=1,
        workers=1,
        mixed_percent=dict(search=40, browse=30, detail=20, edit=10),
    )
    if args.mode == "plan":
        print(json.dumps(config, indent=2))
        return 0
    server = server_url()
    report: dict[str, Any] = {
        "started": datetime.now(UTC).isoformat(),
        "settings": config,
        "commit": _git("rev-parse", "HEAD"),
        "dirty": bool(_git("status", "--porcelain")),
        "system": platform.platform(),
        "cores": os.cpu_count(),
        "ram_bytes": _memory(),
        "python": platform.python_version(),
        "trials": [],
        "status": "running",
    }
    args.output.touch(exist_ok=False)

    def save() -> None:
        args.output.write_text(json.dumps(report, indent=2) + "\n")

    try:
        for size in args.sizes:
            with migrated_database(server) as database, tempfile.TemporaryDirectory() as temp:
                asyncio.run(_trial(args, database, Path(temp), size, report, save))
        report["status"] = "finished"
    except BaseException as exc:
        reason = exc
        while isinstance(reason, BaseExceptionGroup):
            reason = reason.exceptions[0]
        report.update(
            status="stopped",
            reason=str(reason) if isinstance(reason, (Incorrect, Stop)) else type(reason).__name__,
        )
        raise
    finally:
        report["ended"] = datetime.now(UTC).isoformat()
        save()
    return 0


def _git(*args: str) -> str:
    return subprocess.check_output(["git", *args], text=True).strip()


def _memory() -> int:
    if sys.platform == "darwin":
        return int(subprocess.check_output(["sysctl", "-n", "hw.memsize"]))
    return os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")


async def _trial(
    args: argparse.Namespace,
    database: str,
    temp: Path,
    size: int,
    report: dict[str, Any],
    save: Callable[[], None],
) -> None:
    accounts = {f"perf{i:03}": ROLES[i % len(ROLES)] for i in range(max(3, max(args.users)))}
    metrics = temp / "requests.jsonl"
    dataset = Dataset(size, args.seed)
    async with deployment(database, accounts, metrics, args.pool, "web" in args.surfaces) as stack:
        db = await asyncpg.connect(database)
        try:
            print(f"Generating {size:,} collections", flush=True)
            await seed(db, size, args.seed)
            settings = await db.fetch("""select name,setting,unit from pg_settings where name in
                ('server_version','max_connections','shared_buffers','work_mem','effective_cache_size',
                 'max_parallel_workers','statement_timeout','track_io_timing')""")
            pids = dict(stack.pids)
            if not args.generator_host:
                pids["generator"] = os.getpid()
            for surface in args.surfaces:
                trial: dict[str, Any] = {
                    "size": size,
                    "surface": surface,
                    "database": [dict(row) for row in settings],
                    "visible": {role: dataset.visible(role) for role in ROLES},
                    "queries": {
                        role: [asdict(case) for case in dataset.cases(role)] for role in ROLES
                    },
                    "steps": [],
                    "limits": [],
                }
                report["trials"].append(trial)
                save()
                async with driver(
                    stack,
                    size,
                    args.seed,
                    accounts,
                    surface == "web",
                    args.generator_host,
                    args.checkout,
                ) as load:

                    async def interval(step: Step | None) -> dict[str, Any]:
                        sampler = Telemetry(db, metrics, pids)
                        await sampler.start()
                        try:
                            result = await load.run(step, lambda: sampler.exhausted)
                        finally:
                            resources = await sampler.finish()
                        result["resources"] = resources
                        return result

                    print(
                        f"Checking {surface} query results, roles and competing writes", flush=True
                    )
                    trial["login"] = await load.login(3)
                    trial["baseline"] = await interval(None)
                    save()
                    if trial["baseline"]["errors"]:
                        raise Stop("baseline contained errors")
                    for workload in args.workloads:
                        await _series(args, trial, workload, load, interval, save)
        finally:
            await db.close()


async def _series(
    args: argparse.Namespace,
    trial: dict[str, Any],
    workload: str,
    load: Driver,
    interval: Callable[[Step], Awaitable[dict[str, Any]]],
    save: Callable[[], None],
) -> None:
    async def measure(phase: str, step: Step, repeat: int) -> bool:
        # Keep the same sessions through the soak, spike and recovery.
        login = None if phase in {"spike", "recovery"} else await load.login(step.users)
        if args.warmup and phase in ("users", "rate"):
            await interval(Step(workload, step.users, args.warmup, step.seed, step.rate))
        result = await interval(step)
        if result["resources"]["exhausted"]:
            raise Stop(result["resources"]["exhaustion_reason"])
        trial["steps"].append(
            dict(phase=phase, repeat=repeat, login=login, **asdict(step), result=result)
        )
        print(
            trial["surface"],
            workload,
            phase,
            step.users,
            step.rate,
            result["requests_per_s"],
            "requests/s",
            result["failures"],
            flush=True,
        )
        save()
        return bool(result["passed"])

    for phase, levels in (("users", args.users), ("rate", args.rates)):
        if not levels:
            continue
        limit: dict[str, Any] = {
            "workload": workload,
            "phase": phase,
            "highest_passing": None,
            "first_failing": None,
            "repeats": args.repeats,
            "limiting_resource": "not established",
        }
        trial["limits"].append(limit)
        for level in levels:
            users, rate = (level, 0) if phase == "users" else (max(args.users), level)
            for repeat in range(1, args.repeats + 1):
                step = Step(workload, users, args.seconds, args.seed + repeat, rate)
                if not await measure(phase, step, repeat):
                    limit["first_failing"] = level
                    measured = trial["steps"][-1]["result"]
                    limit["failed_targets"] = measured["failures"]
                    limit["limiting_resource"] = _pressure(measured)
                    break
            if limit["first_failing"] is not None:
                break
            limit["highest_passing"] = level
        save()
        if phase == "rate" and args.soak and limit["highest_passing"]:
            normal = limit["highest_passing"] * 0.8
            for kind, rate, seconds in (
                ("soak", normal, 3600),
                ("spike", 2 * normal, 60),
                ("recovery", normal, 600),
            ):
                ok = await measure(
                    kind, Step(workload, max(args.users), seconds, args.seed, rate), 1
                )
                if kind == "soak" and not ok:
                    break


def _pressure(result: dict[str, Any]) -> str:
    """Name observed pressure only. A slow response alone cannot localize a bottleneck."""
    resources = result["resources"]
    if resources["database"]["peak_lock_waiters"]:
        return "database lock waits observed"
    for name, process in resources["processes"].items():
        if process["cpu_percent"] >= 90:
            return f"{name} CPU above 90% of one core"
    if result["missed"] and result["traffic"]["peak"] == result["verified_sessions"][0]:
        return "all generator sessions in flight"
    return "not established"


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
