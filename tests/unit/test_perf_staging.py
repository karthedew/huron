"""Refuse production-shaped, unsigned, expired and overloaded benchmark targets."""

from __future__ import annotations

import json
import sys
import time
from dataclasses import asdict, replace
from functools import partial
from pathlib import Path
from typing import Any, cast
from uuid import uuid4

import httpx
import pytest
from scripts.performance.client import Session
from scripts.performance.staging import Admission, _main
from scripts.performance.workload import Stop, baseline


@pytest.fixture
def stage() -> Admission:
    return Admission(
        "https://api.test",
        "https://issuer.test",
        "https://web.test",
        str(uuid4()),
        "huron_test_666666666666",
        10000,
        1212,
        1500,
        4,
        int(time.time() + 300),
        120,
        600,
        "mixed",
        "web",
        4,
        4,
        8,
        "disabled",
    )


def test_generators_have_distinct_identities_and_disjoint_write_targets(stage: Admission) -> None:
    stage.validate(time.time())
    shards = [stage.accounts(i) for i in range(stage.shards)]
    assert all(len(s) == 375 for s in shards)
    assert len(set().union(*shards)) == 1500
    assert set(replace(stage, visibility="admin").accounts(0).values()) == {"platform"}
    for i in (-1, 4):
        with pytest.raises(ValueError):
            stage.accounts(i)


def test_staging_requires_disposable_database_and_a_finite_approved_schedule(
    stage: Admission,
) -> None:
    for item in (
        replace(stage, api="http://demo"),
        replace(stage, web=stage.api),
        replace(stage, issuer="https://staging@live.test"),
        replace(stage, start=0),
        replace(stage, database="production"),
        replace(stage, size=2),
        replace(stage, users=2, shards=3),
        replace(stage, shards=0),
        replace(stage, seconds=True),
        replace(stage, cache="unknown"),
        replace(stage, seconds=99999),
        replace(stage, workload="anything"),
        replace(stage, surface="external"),
    ):
        with pytest.raises(ValueError):
            item.validate(time.time())


async def test_each_origin_must_attest_the_exact_load_and_current_safety(stage: Admission) -> None:
    key = b"x" * 32
    reading: dict[str, Any] = {
        "timestamp": time.time(),
        "safe": True,
        "cpu_cores": 2,
        "memory_bytes": 80,
        "database_connections": 6,
    }
    tamper: dict[str, Any] = {}
    attest_as = None

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/healthz":
            return httpx.Response(200, json={"instance_id": stage.instance})
        approval = stage.attest(attest_as or f"https://{request.url.host}", key, **reading)
        return httpx.Response(200, content=json.dumps(approval | tamper))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        sample = await stage.check(client, key)
        assert sample == {k: v for k, v in reading.items() if k != "safe"}
        with pytest.raises(ValueError):
            await stage.check(client, b"")
        with pytest.raises(ValueError):
            stage.attest("https://production.test", key, **reading)
        for changed in (
            replace(stage, users=2000),
            replace(stage, large_catalog=True),
            replace(stage, instance=str(uuid4())),
        ):
            with pytest.raises(Stop):
                await changed.check(client, key)
        attest_as = stage.issuer
        with pytest.raises(Stop, match="invalid staging authorization"):
            await stage.check(client, key)
        attest_as = None
        for field, value in (
            ("timestamp", time.time() + 1),
            ("signature", None),
            ("cpu_cores", 3),
            ("database_connections", 0),
            ("memory_bytes", 10),
            ("timestamp", float("nan")),
            ("memory_bytes", float("inf")),
            ("cpu_cores", True),
            ("database_connections", -1),
            ("safe", "true"),
        ):
            tamper = {field: value}
            with pytest.raises(Stop):
                await stage.check(client, key)
        tamper.clear()
        reading["safe"] = False
        with pytest.raises(Stop, match="unsafe"):
            await stage.check(client, key)
        tamper["safe"] = True
        with pytest.raises(Stop, match="invalid staging authorization"):
            await stage.check(client, key)
        reading.update(safe=True, timestamp=0)
        tamper.clear()
        with pytest.raises(Stop, match="stale"):
            await stage.check(client, key)
        tamper["timestamp"] = time.time()
        with pytest.raises(Stop, match="invalid staging authorization"):
            await stage.check(client, key)


async def test_read_only_preflight_skips_metadata_edits() -> None:
    class Reader:
        cases: tuple[()] = ()
        role = "reader"

        async def perform(self, op: str, case: object) -> None:
            requests.append(op)

    requests: list[str] = []
    sessions = [cast("Session", Reader())]
    await baseline(sessions, edits=False)
    assert requests == ["browse", "detail"]
    requests.clear()
    await baseline(sessions)
    assert requests == ["browse", "detail", "edit"]


def test_abort_retains_approved_samples_without_recording_keys(
    stage: Admission,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    key = b"x" * 32
    plan = replace(stage, surface="api", users=2, shards=2)
    manifest = tmp_path / "manifest.json"
    output = tmp_path / "stopped.json"
    manifest.write_text(json.dumps(asdict(plan)))

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/healthz":
            return httpx.Response(200, json={"instance_id": plan.instance})
        if request.url.path == "/.well-known/huron-benchmark":
            return httpx.Response(
                200,
                json=plan.attest(
                    f"https://{request.url.host}",
                    key,
                    safe=True,
                    timestamp=time.time(),
                    cpu_cores=2,
                    memory_bytes=128,
                    database_connections=8,
                ),
            )
        assert request.url.path == "/test/id-token"
        return httpx.Response(503)

    monkeypatch.setattr("scripts.performance.staging._git", lambda *args: "fixture")
    monkeypatch.setattr("scripts.performance.staging._memory", lambda: 2**30)
    monkeypatch.setenv("HURON_PERF_ADMISSION_KEY", key.hex())
    monkeypatch.setattr(
        sys, "argv", ["staging", str(manifest), "--shard", "1", "--output", str(output)]
    )
    monkeypatch.setattr(
        httpx, "AsyncClient", partial(httpx.AsyncClient, transport=httpx.MockTransport(handler))
    )
    with pytest.raises(ExceptionGroup):
        _main()
    saved = output.read_text()
    data = json.loads(saved)
    assert data["status"] == "stopped" and data["phase"] == "login"
    assert data["shard"] == 1 and data["plan"] == asdict(plan)
    assert data["failure"] == "HTTPStatusError"
    assert data["resources"][0]["database_connections"] == 8
    assert key.hex() not in saved and '"signature"' not in saved
