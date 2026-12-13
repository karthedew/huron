"""Run one scheduled shard on a dedicated staging deployment with expiring admission."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import hmac
import json
import math
import os
import platform
import re
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
from scripts.performance.__main__ import _git, _memory
from scripts.performance.client import Incorrect
from scripts.performance.data import DISTRIBUTION
from scripts.performance.generator import Generator
from scripts.performance.stack import Stack
from scripts.performance.workload import TARGETS, Step, Stop, baseline

__all__ = ["Admission", "run"]

_MEASUREMENTS = ("timestamp", "cpu_cores", "memory_bytes", "database_connections")


@dataclass(frozen=True)
class Admission:
    """The operator authorizes one short-lived, synthetic test at these exact origins."""

    api: str
    issuer: str
    web: str
    instance: str
    database: str
    size: int
    seed: int
    users: int
    shards: int
    start: int
    warmup: int
    seconds: int
    workload: str
    surface: str
    api_replicas: int
    web_replicas: int
    pool: int
    cache: str
    visibility: str = "realistic"
    large_catalog: bool = False

    def accounts(self, shard: int) -> dict[str, str]:
        """Allocate disjoint users and write targets to each generator."""
        if not 0 <= shard < self.shards <= self.users:
            raise ValueError("Invalid generator shard")
        roles = ("platform",) if self.visibility == "admin" else DISTRIBUTION
        return {f"perf{i:03}": roles[i % len(roles)] for i in range(shard, self.users, self.shards)}

    def validate(self, now: float) -> None:
        """Refuse ambiguous origins, unbounded load, stale schedules and live database names."""
        counts = (
            self.users,
            self.shards,
            self.start,
            self.seconds,
            self.warmup,
            self.seed,
            self.pool,
            self.size,
            self.api_replicas,
            self.web_replicas,
        )
        if any(type(value) is not int for value in counts) or not 1 <= self.shards <= self.users:
            raise ValueError("Use whole numbers and at least one user per shard")
        if type(self.large_catalog) is not bool or self.cache not in (
            "disabled",
            "local",
            "valkey",
        ):
            raise ValueError("Check the corpus size mode and cache provider")
        origins = {self.web, self.api, self.issuer}
        if len(origins) != 3 or not all(
            re.fullmatch(r"https://[a-z0-9.-]+(:[0-9]{1,5})?", v) for v in origins
        ):
            raise ValueError("Use three distinct HTTPS staging origins")
        if UUID(self.instance).version != 4 or not re.fullmatch(
            r"huron_test_[a-f0-9]{12}", self.database
        ):
            raise ValueError("Use a new instance and disposable benchmark database")
        if (
            not now < self.start <= now + 3600
            or self.warmup < 0
            or self.seconds + self.warmup > 7200
        ):
            raise ValueError("Choose a future start within one hour and at most two hours of load")
        if (
            self.size < 10000
            or min(self.pool, self.api_replicas, self.web_replicas, self.seconds) < 1
        ):
            raise ValueError("Invalid size, duration or capacity settings")
        if self.surface not in ("api", "web") or self.visibility not in ("realistic", "admin"):
            raise ValueError("Unknown surface or role distribution")
        if self.workload not in (
            "search",
            "mixed",
            "edit",
            "browse",
            "detail",
            "suggest",
            "search-write",
        ):
            raise ValueError("Unknown staging workload")

    def attest(
        self,
        origin: str,
        key: bytes,
        *,
        safe: bool,
        timestamp: float,
        cpu_cores: float,
        memory_bytes: int,
        database_connections: int,
    ) -> dict[str, Any]:
        """Sign a controller's fresh sample for one approved origin and schedule."""
        if origin not in (self.api, self.web, self.issuer):
            raise ValueError("Use an origin from the approved manifest")
        sample = {
            "safe": safe,
            "timestamp": timestamp,
            "cpu_cores": cpu_cores,
            "memory_bytes": memory_bytes,
            "database_connections": database_connections,
        }
        _validate_sample(sample)
        return dict(sample, signature=self._signature(origin, sample, key))

    async def check(self, client: httpx.AsyncClient, key: bytes) -> dict[str, Any]:
        """Require a fresh signed admission and current safety signal on every route."""
        _require_key(key)
        health = await client.get(self.api + "/healthz")
        if health.status_code != 200 or health.json().get("instance_id") != self.instance:
            raise Stop("unexpected staging service")
        for origin in (self.issuer, self.web, self.api):
            response = await client.get(origin + "/.well-known/huron-benchmark")
            response.raise_for_status()
            try:
                sample = self._verify(origin, response.json(), key)
            except ValueError as error:
                raise Stop("invalid staging safety signal") from error
        if time.time() > self.start + self.warmup + self.seconds + 30:
            raise Stop("staging window expired")
        return {k: sample[k] for k in _MEASUREMENTS}

    def _verify(self, origin: str, data: Any, key: bytes) -> dict[str, Any]:
        if not isinstance(data, dict) or not isinstance(data.get("signature"), str):
            raise Stop("missing staging authorization")
        signature = data.pop("signature")
        _validate_sample(data)
        expected = self._signature(origin, data, key)
        if not hmac.compare_digest(signature.encode(), expected.encode()):
            raise Stop("invalid staging authorization")
        now = time.time()
        if not data["safe"] or not now - 15 <= data["timestamp"] <= now + 15:
            raise Stop("stale or unsafe staging resource status")
        return data

    def _signature(self, origin: str, sample: dict[str, Any], key: bytes) -> str:
        _require_key(key)
        payload = {"manifest": asdict(self), "origin": origin, "sample": sample}
        encoded = json.dumps(payload, allow_nan=False, sort_keys=True, separators=(",", ":"))
        return hmac.new(key, encoded.encode(), hashlib.sha256).hexdigest()


async def run(
    plan: Admission, shard: int, key: bytes, *, report: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Verify the environment before login and monitor it through the timed step."""
    plan.validate(time.time())
    if report is None:
        report = {}
    accounts = plan.accounts(shard)
    stack = Stack(plan.api, plan.issuer, plan.web, {}, 10, large_catalog=plan.large_catalog)
    load = Generator(
        stack, plan.size, plan.seed, accounts, plan.surface == "web", population=plan.users
    )
    samples: list[dict[str, Any]] = []
    done = asyncio.Event()
    report.update(
        {
            "plan": asdict(plan),
            "shard": shard,
            "commit": _git("rev-parse", "HEAD"),
            "dirty": bool(_git("status", "--porcelain")),
            "system": platform.platform(),
            "cores": os.cpu_count(),
            "ram_bytes": _memory(),
            "targets_ms": TARGETS,
            "resources": samples,
            "phase": "admission",
        }
    )
    async with httpx.AsyncClient(timeout=4, trust_env=False) as client, load.clients:
        samples.append(await plan.check(client, key))

        async def monitor() -> None:
            while not done.is_set():
                try:
                    await asyncio.wait_for(done.wait(), 5)
                except TimeoutError:
                    samples.append(await plan.check(client, key))

        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(monitor())
            report["phase"] = "login"
            report["login"] = await load.login(len(accounts))
            representatives = {user.role: user for user in load.users}
            report["phase"] = "baseline"
            report["baseline"] = await baseline(
                list(representatives.values()),
                edits=plan.workload in ("mixed", "edit", "search-write"),
            )
            if report["baseline"]["errors"]:
                raise Incorrect("staging preflight failed")
            delay = plan.start - time.time()
            if delay < 0:
                raise Stop("generator missed the coordinated start")
            await asyncio.sleep(delay)
            for phase, duration in (("warmup", plan.warmup), ("result", plan.seconds)):
                if duration:
                    report["phase"] = phase
                    # The user index is already unique across shards.
                    step = Step(plan.workload, len(accounts), duration, plan.seed)
                    report[phase] = await load.run(step, lambda: False)
            done.set()
    report["phase"] = "complete"
    return report


def _validate_sample(data: dict[str, Any]) -> None:
    if set(data) != {"safe", *_MEASUREMENTS} or type(data["safe"]) is not bool:
        raise ValueError("Invalid staging resource sample")
    for name in _MEASUREMENTS:
        value = data[name]
        if type(value) not in (int, float) or not 0 <= value < math.inf:
            raise ValueError("Supply finite, nonnegative staging measurements")


def _require_key(key: bytes) -> None:
    if len(key) < 32:
        raise ValueError("Set a staging admission key with at least 32 random bytes")


def _main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--shard", required=True, type=int)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    plan = Admission(**json.loads(args.manifest.read_text()))
    key = bytes.fromhex(os.environ["HURON_PERF_ADMISSION_KEY"])
    with args.output.open("x") as report:
        data: dict[str, Any] = {"shard": args.shard}
        try:
            asyncio.run(run(plan, args.shard, key, report=data))
        except BaseException as error:
            while isinstance(error, BaseExceptionGroup):
                error = error.exceptions[0]
            data.update(status="stopped", failure=type(error).__name__)
            json.dump(data, report, indent=2)
            raise
        json.dump(data, report, indent=2)


if __name__ == "__main__":
    _main()
