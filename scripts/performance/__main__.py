"""Run with python -m scripts.performance from the repository root."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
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
from scripts.performance.browser import measure_browser
from scripts.performance.client import Incorrect
from scripts.performance.data import DISTRIBUTION, PROFILES, Dataset, seed
from scripts.performance.generator import TIMEOUT, Driver, driver
from scripts.performance.stack import deployment, require_disposable, server_url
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
    parser.add_argument(
        "mode", choices=["plan", "smoke", "run", "performance", "stress"], nargs="?", default="plan"
    )
    parser.add_argument("--sizes", type=int, nargs="+", default=SIZES)
    parser.add_argument(
        "--large-catalog", action="store_true", help="Apply each size to the atlas catalog alone"
    )
    parser.add_argument("--users", type=int, nargs="+", default=USERS)
    parser.add_argument("--surfaces", nargs="+", choices=["api", "web"], default=["api", "web"])
    parser.add_argument(
        "--workloads",
        nargs="+",
        choices=[
            "search",
            "mixed",
            "browse",
            "detail",
            "edit",
            "schema",
            "publish",
            "suggest",
            "search-write",
        ],
        default=["search", "mixed"],
    )
    parser.add_argument(
        "--browser-users", type=int, default=0, help="Additional real Chromium sessions"
    )
    parser.add_argument("--visibility", choices=["realistic", "admin"], default="realistic")
    parser.add_argument("--warmup", type=int, default=120)
    parser.add_argument("--seconds", type=int, default=600)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--pool", type=int, default=10)
    parser.add_argument("--login-batch", type=int, default=1, help="Simultaneous OIDC sign-ins")
    parser.add_argument("--cache", choices=["disabled", "local"], default="disabled")
    parser.add_argument("--seed", type=int, default=1212)
    parser.add_argument("--rates", nargs="+", type=float, help="Separate open loop in actions/s")
    parser.add_argument(
        "--endurance-seconds",
        nargs=3,
        type=int,
        default=[3600, 60, 600],
        metavar=("SOAK", "SPIKE", "RECOVERY"),
    )
    parser.add_argument("--soak", action="store_true", help="Add soak, spike and recovery")
    parser.add_argument("--generator-host", help="Optional SSH alias of a dedicated test host")
    parser.add_argument("--checkout", default="huron", help="Huron checkout on the generator")
    parser.add_argument("--output", type=Path, help="New JSON report file")
    args = parser.parse_args(argv)
    if args.mode == "smoke":
        args.sizes, args.users = [10000], [1]
        args.warmup, args.seconds, args.repeats = 0, 10, 1
        args.rates, args.soak = [1.0], False
    if args.browser_users < 0 or (args.browser_users and "web" not in args.surfaces):
        parser.error("Browser checks require the web surface and a positive user count")
    if min(args.sizes) < 10000 or min(args.users) < 1:
        parser.error("Choose at least 10000 collections and one user")
    if "web" in args.surfaces and set(args.workloads) & {"publish", "schema"}:
        parser.error("Use --surfaces api for schema workloads")
    if "publish" in args.workloads and args.visibility != "admin":
        parser.error("Use --visibility admin for publication")
    if args.warmup < 0 or min(args.seconds, args.repeats, args.pool, args.login_batch) < 1:
        parser.error("Use positive settings. Warmup can be zero.")
    if args.rates and any(not math.isfinite(r) or r <= 0 for r in args.rates):
        parser.error("Rates must be finite and positive")
    if min(args.endurance_seconds) < 1:
        parser.error("Use positive durations for endurance steps")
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
    asyncio.run(require_disposable(server))
    report: dict[str, Any] = {
        "started": datetime.now(UTC).isoformat(),
        "settings": config,
        "commit": _git("rev-parse", "HEAD"),
        "dirty": bool(_git("status", "--porcelain")),
        "diff_sha256": hashlib.sha256(_git("diff", "HEAD").encode()).hexdigest(),
        "source_sha256": _fingerprint(),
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


def _fingerprint() -> str:
    """Include untracked implementation files without retaining source or credentials."""
    digest = hashlib.sha256()
    for name in sorted(
        _git(
            "ls-files",
            "-co",
            "--exclude-standard",
            "-z",
            "src",
            "scripts/performance",
            "migrations",
            "web/src",
            "uv.lock",
            "web/package-lock.json",
        ).split("\0")
    ):
        if name and Path(name).is_file():
            digest.update(name.encode() + b"\0" + hashlib.sha256(Path(name).read_bytes()).digest())
    return digest.hexdigest()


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
    distribution = ("platform",) if args.visibility == "admin" else DISTRIBUTION
    accounts = {
        f"perf{i:03}": distribution[i % len(distribution)]
        for i in range(max(len(PROFILES), max(args.users), args.browser_users))
    }
    metrics = temp / "requests.jsonl"
    dataset = Dataset(size, args.seed, len(accounts), args.large_catalog)
    async with deployment(
        database,
        accounts,
        metrics,
        args.pool,
        "web" in args.surfaces,
        cache=args.cache,
        login_batch=args.login_batch,
        large_catalog=args.large_catalog,
    ) as stack:
        db = await asyncpg.connect(database)
        try:
            print(f"Generating {size:,} collections", flush=True)
            await seed(db, size, args.seed, len(accounts), large_catalog=args.large_catalog)
            settings = await db.fetch("""select name,setting,unit from pg_settings where name in
                ('server_version','max_connections','shared_buffers','work_mem','effective_cache_size',
                 'max_parallel_workers','statement_timeout','track_io_timing')""")
            pids = dict(stack.pids)
            if not args.generator_host:
                pids["generator"] = os.getpid()
            for surface in args.surfaces:
                trial: dict[str, Any] = {
                    "size": size,
                    "total_collections": await db.fetchval(
                        "select count(*) from huron.collections"
                    ),
                    "surface": surface,
                    "database": [dict(row) for row in settings],
                    "visible": {role: dataset.visible(role) for role in PROFILES},
                    "queries": {
                        role: [asdict(case) for case in dataset.cases(role)] for role in PROFILES
                    },
                    "steps": [],
                    "limits": [],
                }
                report["trials"].append(trial)
                save()
                if surface == "web" and args.browser_users:
                    sampler = Telemetry(db, metrics, pids)
                    await sampler.start()
                    try:
                        trial["browser"] = await measure_browser(
                            stack, dataset, accounts, args.browser_users, args.repeats
                        )
                    finally:
                        resources = await sampler.finish()
                    trial["browser"]["resources"] = resources
                    save()
                    if resources["exhausted"]:
                        raise Stop(resources["exhaustion_reason"])
                async with driver(
                    stack,
                    size,
                    args.seed,
                    accounts,
                    surface == "web",
                    args.generator_host,
                    args.checkout,
                ) as load:

                    async def interval(
                        step: Step | None, current: dict[str, Any] = trial
                    ) -> dict[str, Any]:
                        sampler = Telemetry(db, metrics, pids)
                        await sampler.start()
                        try:
                            result = await load.run(step, lambda: sampler.exhausted)
                        except BaseException:
                            current["interrupted"] = {
                                "step": asdict(step) if step else None,
                                "resources": await sampler.finish(),
                            }
                            save()
                            raise
                        result["resources"] = await sampler.finish()
                        return result

                    print(
                        f"Checking {surface} query results, roles and competing writes", flush=True
                    )
                    trial["login"] = await load.login(len(PROFILES))
                    trial["baseline"] = await interval(None)
                    save()
                    if trial["baseline"]["resources"]["exhausted"]:
                        raise Stop(trial["baseline"]["resources"]["exhaustion_reason"])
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
        warmup = None
        if args.warmup and phase in ("users", "rate"):
            initial = Step(workload, step.users, args.warmup, step.seed, step.rate)
            warmup = await interval(initial)
            if warmup["resources"]["exhausted"]:
                trial["interrupted"] = dict(
                    phase="warmup", login=login, result=warmup, **asdict(initial)
                )
                save()
                raise Stop(warmup["resources"]["exhaustion_reason"])
        result = await interval(step)
        trial["steps"].append(
            dict(
                phase=phase,
                repeat=repeat,
                login=login,
                warmup_result=warmup,
                **asdict(step),
                result=result,
            )
        )
        if result["resources"]["exhausted"]:
            save()
            raise Stop(result["resources"]["exhaustion_reason"])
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
            passed = True
            for repeat in range(1, args.repeats + 1):
                step = Step(workload, users, args.seconds, args.seed + repeat, rate)
                if not await measure(phase, step, repeat):
                    passed = False
                    if limit["first_failing"] is None:
                        limit["first_failing"] = level
                        measured = trial["steps"][-1]["result"]
                        limit["failed_targets"] = measured["failures"]
                        limit["limiting_resource"] = _pressure(measured)
                    if args.mode != "stress":
                        break
            if passed:
                limit["highest_passing"] = level
            elif args.mode != "stress":
                break
        save()
        if phase == "rate" and args.soak and limit["highest_passing"]:
            normal = limit["highest_passing"] * 0.8
            for kind, rate, seconds in zip(
                ("soak", "spike", "recovery"),
                (normal, 2 * normal, normal),
                args.endurance_seconds,
                strict=True,
            ):
                ok = await measure(
                    kind, Step(workload, max(args.users), seconds, args.seed, rate), 1
                )
                if kind == "soak" and not ok and args.mode != "stress":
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
