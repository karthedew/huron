"""Safety, measurements and the stop rules of the isolated performance runner."""

from __future__ import annotations

import asyncio
import json
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, cast

import pytest
from scripts.performance.__main__ import _series, main, options
from scripts.performance.client import Incorrect, Session, Traffic
from scripts.performance.data import Case, Dataset
from scripts.performance.generator import Driver
from scripts.performance.stack import deployment, server_url
from scripts.performance.workload import MIX, Sample, Step, Stop, exercise, percentiles, summary


def test_plan_needs_no_server_and_covers_all_sizes_and_roles(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("HURON_PERF_DATABASE_URL", raising=False)
    assert main([]) == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["sizes"] == [10_000, 100_000, 1_000_000]
    assert plan["users"] == [1, 10, 25, 50, 100, 200, 500]
    assert plan["surfaces"] == ["api", "web"]
    assert plan["workloads"] == ["search", "mixed"]
    assert (plan["warmup"], plan["seconds"], plan["repeats"]) == (120, 600, 3)
    assert Counter(MIX) == {"search": 4, "browse": 3, "detail": 2, "edit": 1}
    short = options(["smoke", "--output", "result.json"])
    assert short.users == [1] and short.sizes == [10_000]
    assert short.repeats == 1 and short.seconds == 10


@pytest.mark.parametrize(
    "flags",
    [
        ["run"],
        ["--sizes", "50"],
        ["--users", "0"],
        ["--warmup", "-1"],
        ["--seconds", "0"],
        ["--repeats", "0"],
        ["--rates", "nan"],
        ["--rates", "-1"],
        ["--soak"],
    ],
)
def test_invalid_plans_stop_before_deployment(flags: list[str]) -> None:
    with pytest.raises(SystemExit):
        options(flags)


async def test_suite_refuses_service_urls_and_existing_databases(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    monkeypatch.setenv("HURON_DATABASE_URL", "postgresql://host/huron")
    for value in (
        "",
        "postgresql://host/postgres",
        "postgresql://perf/huron",
        "postgresql://perf/postgres?dbname=huron",
        "http://localhost:8080/postgres",
    ):
        monkeypatch.setenv("HURON_PERF_DATABASE_URL", value)
        with pytest.raises(ValueError):
            server_url()
    monkeypatch.setenv("HURON_PERF_DATABASE_URL", "postgresql://perf/postgres")
    assert server_url() == "postgresql://perf/postgres"
    with pytest.raises(ValueError, match="fresh test"):
        async with deployment(server_url(), {}, tmp_path, 10, False):
            pytest.fail("never attach a service to the maintenance database")


def test_targets_are_strict_and_failure_rates_are_per_operation() -> None:
    assert percentiles([]) == {}
    assert percentiles(list(range(1, 101))) == {"p50_ms": 50, "p95_ms": 95, "p99_ms": 99}
    ok = Sample("detail", 10, "reader")
    bad = Sample("detail", 15_000, "reader", "timeout")
    assert summary([ok] * 1000 + [bad], 1, Traffic())["passed"]
    report = summary(
        [ok] * 999
        + [
            bad,
            Sample("search/common", 1000, "admin"),
            Sample("suggest/typing", 250, "admin"),
            Sample("search/fanout", 1, "admin", "incomplete"),
        ],
        2,
        Traffic(requests=110, peak=2),
        missed=2,
    )
    assert set(report["failures"]) == {
        "missed arrivals",
        "detail",
        "search/common",
        "search/fanout",
        "suggest/typing",
    }
    assert report["requests_per_s"] == 55
    assert report["operations"]["detail"]["p99_ms"] == 10
    assert report["incomplete"] == report["timeouts"] == 1
    assert not report["passed"] and not summary([], 1, Traffic())["passed"]


async def test_fixed_arrivals_drop_excess_work_and_closed_users_keep_their_own_sessions() -> None:
    users = [_User(i) for i in range(2)]
    closed = await exercise(Step("mixed", 2, 0.02, 1), cast("list[Session]", users), lambda: False)
    assert closed["active_users"] == 2 and closed["verified_sessions"] == [2]
    assert closed["actions"] == 2
    opened = await exercise(
        Step("search", 1, 0.05, 1, 200), cast("list[Session]", users[:1]), lambda: False
    )
    assert opened["missed"] and opened["missed"] + opened["actions"] == 10
    with pytest.raises(Incorrect):
        await exercise(Step("mixed", 2, 1, 1), cast("list[Session]", users[:1] * 2), lambda: False)
    with pytest.raises(BaseExceptionGroup) as caught:
        await exercise(Step("search", 2, 1, 1), cast("list[Session]", users), lambda: True)
    assert caught.value.subgroup(Stop)


@pytest.mark.parametrize("soak_passes", [True, False])
async def test_capacity_increases_only_after_each_repeat_passes(soak_passes: bool) -> None:
    trial: dict[str, Any] = {"surface": "api", "limits": [], "steps": []}
    plan = options(["--users", "10", "25", "--rates", "5", "10", "--soak"])
    runs: list[Step] = []

    async def interval(step: Step) -> dict[str, Any]:
        runs.append(step)
        passed = step.users == 1 or step.rate == 5 or (soak_passes and step.rate == 4)
        return {
            "passed": passed,
            "failures": [] if passed else ["browse"],
            "requests_per_s": 1,
            "resources": {
                "exhausted": False,
                "database": {"peak_lock_waiters": 0},
                "processes": {"api": {"cpu_percent": 93}},
            },
        }

    await _series(plan, trial, "mixed", cast("Driver", _Users()), interval, lambda: None)
    closed, opened = trial["limits"]
    assert (closed["highest_passing"], closed["first_failing"]) == (1, 10)
    assert (opened["highest_passing"], opened["first_failing"]) == (5, 10)
    assert "CPU" in opened["limiting_resource"]
    assert sum(s.seconds == 120 for s in runs) == 8
    endurance = [s for s in trial["steps"] if s["phase"] not in ("users", "rate")]
    expected = [("soak", 3600, 4)]
    if soak_passes:
        # Continue after the failed spike to measure recovery with the same sessions.
        expected.extend([("spike", 60, 8), ("recovery", 600, 4)])
    assert [(s["phase"], s["seconds"], s["rate"]) for s in endurance] == expected
    assert endurance[0]["login"] == {"sessions": 25}
    assert all(s["login"] is None for s in endurance[1:])


async def test_stress_records_every_miss_and_continues_without_relaxing_safety() -> None:
    args = options(
        [
            "stress",
            "--output",
            "unused.json",
            "--users",
            "750",
            "2000",
            "--sizes",
            "2000000",
            "--repeats",
            "2",
            "--warmup",
            "0",
        ]
    )
    assert args.sizes == [2000000]
    trial: dict[str, Any] = {"surface": "api", "limits": [], "steps": []}
    stop = False

    async def sample(step: Step) -> dict[str, Any]:
        return {
            "passed": step.users == 750,
            "requests_per_s": 8,
            "failures": ["suggest"],
            "resources": {
                "exhausted": stop,
                "exhaustion_reason": "database lock waits",
                "database": {"peak_lock_waiters": 1},
                "processes": {},
            },
        }

    await _series(args, trial, "search", cast("Driver", _Users()), sample, lambda: None)
    assert [s["users"] for s in trial["steps"]] == [1, 1, 750, 750, 2000, 2000]
    assert trial["limits"][0]["first_failing"] == 1
    assert trial["limits"][0]["highest_passing"] == 750
    stop = True
    with pytest.raises(Stop, match="lock waits"):
        await _series(args, trial, "mixed", cast("Driver", _Users()), sample, lambda: None)
    assert trial["steps"][-1]["result"]["resources"]["exhausted"]
    assert trial["steps"][-1]["users"] == 1
    args.warmup = 1
    with pytest.raises(Stop, match="lock waits"):
        await _series(args, trial, "mixed", cast("Driver", _Users()), sample, lambda: None)
    assert trial["interrupted"]["phase"] == "warmup"


def test_fixture_scales_past_the_milestones_and_profiles_restrict_catalogs() -> None:
    data = Dataset(30000000, 17, 2000)
    assert len({data.edit_id(i) for i in range(2001)}) == 2001
    assert data.cases("platform") == data.cases("admin")
    assert data.visible("catalog") == data.visible("reader")
    assert any(c.ids for c in data.cases("catalog") if c.name == "drafts")
    assert all(len(c.ids) == len(set(c.ids)) for c in data.cases("platform"))
    assert data.detail.endswith("tile0000001")
    for invalid in (
        ["--browser-users", "-1"],
        ["--login-batch", "0"],
        ["--workloads", "publish"],
        ["--surfaces", "api", "--workloads", "publish"],
    ):
        with pytest.raises(SystemExit):
            options(invalid)


@dataclass
class _User:
    index: int
    cursor: int = 0
    cases: tuple[Case, ...] = field(default_factory=lambda: Dataset(10_000, 1).cases("reader"))
    role: str = "reader"
    traffic: Traffic = field(default_factory=Traffic)

    @property
    def name(self) -> str:
        return f"perf{self.index}"

    async def perform(self, action: str, case: Case | None) -> None:
        await asyncio.sleep(0.015)


class _Users:
    async def login(self, count: int) -> dict[str, int]:
        return {"sessions": count}
