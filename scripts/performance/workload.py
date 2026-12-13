"""Closed users, fixed arrivals and correctness checks share the same measured actions."""

from __future__ import annotations

import asyncio
import contextlib
import math
import random
import time
from collections import Counter, defaultdict, deque
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Any

import httpx
from scripts.performance.client import Incomplete, Incorrect, Traffic

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from scripts.performance.client import Session
    from scripts.performance.data import Case

MIX = (
    "search",
    "browse",
    "detail",
    "search",
    "edit",
    "browse",
    "search",
    "detail",
    "browse",
    "search",
)
TARGETS = {"suggest": 100, "search": 500, "browse": 250, "detail": 250, "edit": 500}


@dataclass(frozen=True, slots=True)
class Step:
    """An interval of the user or fixed arrival schedule."""

    workload: str
    users: int
    seconds: float
    seed: int
    rate: float = 0


@dataclass(frozen=True, slots=True)
class Sample:
    """A complete user action, including all HTTP exchanges and validation."""

    operation: str
    elapsed_ms: float
    role: str
    error: str = ""


class Stop(RuntimeError):
    """Stop this trial when the one-minute error or resource limit is exceeded."""


def percentiles(values: Sequence[float]) -> dict[str, float]:
    """Nearest-rank percentiles, including the high tail of small samples."""
    ordered = sorted(values)
    return (
        {f"p{p}_ms": round(ordered[math.ceil(len(values) * p / 100) - 1], 3) for p in (50, 95, 99)}
        if ordered
        else {}
    )


def summary(
    samples: list[Sample], seconds: float, traffic: Traffic, missed: int = 0
) -> dict[str, Any]:
    """Evaluate each operation independently. Treat partial pages as errors."""
    groups: dict[str, list[Sample]] = defaultdict(list)
    for sample in samples:
        groups[sample.operation].append(sample)
    operations = {}
    failures = ["missed arrivals"] if missed else []
    for name, group in sorted(groups.items()):
        ok = [s.elapsed_ms for s in group if not s.error]
        errors = Counter(s.error for s in group if s.error)
        stats = percentiles(ok)
        fraction = 1 - len(ok) / len(group)
        target = TARGETS.get(name.split("/")[0])
        if len(group) - len(ok) >= len(group) / 1000 or (
            target and stats.get("p95_ms", math.inf) >= target
        ):
            failures.append(name)
        operations[name] = {
            "count": len(group),
            **stats,
            "target_ms": target,
            "errors": dict(errors),
            "error_fraction": round(fraction, 5),
            "roles": {
                role: {
                    "count": count,
                    **percentiles([s.elapsed_ms for s in group if s.role == role and not s.error]),
                }
                for role, count in Counter(s.role for s in group).items()
            },
        }
    return {
        "seconds": round(seconds, 3),
        "actions": len(samples),
        "actions_per_s": round(len(samples) / seconds, 3),
        "action_latency": percentiles([s.elapsed_ms for s in samples if not s.error]),
        "requests_per_s": round(traffic.requests / seconds, 3),
        "traffic": asdict(traffic),
        "missed": missed,
        "operations": operations,
        "errors": sum(bool(s.error) for s in samples),
        "timeouts": sum(s.error == "timeout" for s in samples),
        "incomplete": sum(s.error == "incomplete" for s in samples),
        "failures": failures,
        "passed": bool(samples) and not failures,
    }


async def baseline(sessions: list[Session], *, edits: bool = True) -> dict[str, Any]:
    """Check every role serially, omitting edits for read-only staging plans."""
    operations = ("browse", "detail", "edit") if edits else ("browse", "detail")
    first = []
    for session in sessions:
        for case in session.cases:
            first.append(await _measure(session, "search", case))
        for op in operations:
            first.append(await _measure(session, op, None))
    return {
        "first_by_role": [asdict(s) for s in first],
        "errors": sum(bool(s.error) for s in first),
    }


async def race(sessions: list[Session]) -> dict[str, int]:
    """Race two signed writes to the same row and require one winner."""
    pair = sessions[:2]
    originals = await asyncio.gather(*(s.prepare(0) for s in pair))
    if originals[0]["tag"] != originals[1]["tag"]:
        raise Incorrect("the race started at different versions")
    results = await asyncio.gather(
        *(s.save(0, before) for s, before in zip(pair, originals, strict=True))
    )
    if results.count(412) != 1:
        raise Incorrect("expected a single edit conflict")
    return {"accepted": 1, "intentional_conflicts": 1}


async def exercise(
    step: Step, sessions: list[Session], exhausted: Callable[[], bool]
) -> dict[str, Any]:
    """Run one interval and drain unfinished actions. Never queue missed arrivals."""
    if len(sessions) != step.users or len({s.name for s in sessions}) != step.users:
        raise Incorrect("each active user needs a distinct session")
    traffic = Traffic()
    for s in sessions:
        s.traffic = traffic
    samples: list[Sample] = []
    recent: deque[tuple[float, bool]] = deque()
    active: set[str] = set()
    session_counts = [len(sessions)]
    start = time.monotonic()
    end = start + step.seconds
    next_action = 0
    errors = 0
    finished = asyncio.Event()
    missed = 0

    async def act(user: Session) -> None:
        nonlocal next_action, errors
        action = MIX[next_action % len(MIX)] if step.workload == "mixed" else step.workload
        if action == "search-write":
            action = "edit" if next_action % 2 else "search"
        next_action += 1
        active.add(user.name)
        case = None
        if action == "suggest":
            choices = [c for c in user.cases if c.name.startswith("suggest")]
            case = choices[user.cursor % len(choices)]
            user.cursor += 1
        elif action == "search":
            case = user.cases[user.cursor % len(user.cases)]
            user.cursor += 1
        sample = await _measure(user, action, case)
        samples.append(sample)
        now = time.monotonic()
        recent.append((now, bool(sample.error)))
        errors += bool(sample.error)
        while recent and recent[0][0] < now - 60:
            errors -= recent.popleft()[1]
        if now - start >= 60 and errors > len(recent) * 0.05:
            raise Stop("more than 5% errors for a minute")

    async def closed(user: Session, position: int) -> None:
        rng = random.Random(step.seed + user.index)
        await asyncio.sleep(min(step.seconds / 2, 3.5) * position / step.users)
        while time.monotonic() < end:
            await act(user)
            await asyncio.sleep(min(end - time.monotonic(), rng.uniform(2, 5)))

    async def monitor() -> None:
        # At high concurrency independently revalidate every session in rolling batches.
        index = 0
        while not finished.is_set():
            if exhausted():
                raise Stop("sustained resource exhaustion")
            if step.users >= 200:
                batch = sessions[index : index + 10]
                await asyncio.gather(*(s.verify() for s in batch))
                index += len(batch)
                if index == step.users:
                    session_counts.append(index)
                    index = 0
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(finished.wait(), 1)

    async def open_loop() -> None:
        nonlocal missed
        idle = deque(sessions)

        async def run(user: Session) -> None:
            await act(user)
            idle.append(user)

        async with asyncio.TaskGroup() as group:
            for index in range(math.ceil(step.rate * step.seconds)):
                due = start + index / step.rate
                await asyncio.sleep(max(0, due - time.monotonic()))
                if not idle or time.monotonic() >= min(end, due + 1 / step.rate):
                    missed += 1
                    continue
                group.create_task(run(idle.popleft()))
            await asyncio.sleep(max(0, end - time.monotonic()))

    async with asyncio.TaskGroup() as tasks:
        tasks.create_task(monitor())
        if step.rate:
            await open_loop()
        else:
            async with asyncio.TaskGroup() as group:
                for position, session in enumerate(sessions):
                    group.create_task(closed(session, position))
        finished.set()
    elapsed = time.monotonic() - start
    if not step.rate:
        # A stalled generator can miss a staggered start before the interval closes.
        missed = step.users - len(active)
    report = summary(samples, elapsed, traffic, missed)
    report.update(
        authenticated_sessions=len(sessions),
        active_users=len(active),
        verified_sessions=session_counts,
    )
    return report


async def _measure(user: Session, action: str, case: Case | None) -> Sample:
    started = time.perf_counter()
    operation = action
    if case:
        operation = ("suggest/" if case.name.startswith("suggest") else "search/") + case.name
    error = ""
    try:
        await user.perform(action, case)
    except httpx.TimeoutException:
        error = "timeout"
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code in (401, 403, 404, 409, 412, 422):
            raise Incorrect(f"unexpected {exc.response.status_code} for {operation}") from exc
        error = str(exc.response.status_code)
    except httpx.TransportError as exc:
        error = type(exc).__name__
    except Incomplete:
        error = "incomplete"
    return Sample(operation, round(1000 * (time.perf_counter() - started), 3), user.role, error)
