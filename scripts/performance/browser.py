"""Run Chromium against the private benchmark stack, including real OIDC and rendering."""

from __future__ import annotations

import asyncio
import json
from typing import TYPE_CHECKING, Any

from scripts.performance.client import Incorrect
from scripts.performance.workload import percentiles

if TYPE_CHECKING:
    from scripts.performance.data import Dataset
    from scripts.performance.stack import Stack


async def measure_browser(
    stack: Stack, data: Dataset, accounts: dict[str, str], users: int, repeats: int
) -> dict[str, Any]:
    """Validate the visible order for every identity before reporting browser timings."""
    payload = {
        "web": stack.web,
        "repeats": repeats,
        "accounts": [
            dict(
                user=user,
                role=role,
                paths=next(c.paths for c in data.cases(role) if c.name == "suggest"),
            )
            for user, role in list(accounts.items())[:users]
        ],
    }
    process = await asyncio.create_subprocess_exec(
        "node",
        "scripts/performance/browser.mjs",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
    )
    try:
        raw, _ = await process.communicate(json.dumps(payload).encode())
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
    if process.returncode:
        raise Incorrect("Chromium journey failed")
    report: dict[str, Any] = json.loads(raw)
    if len(report["journeys"]) != users * repeats or len(report["logins"]) != users:
        raise Incorrect("missing browser actions")
    report.update(
        active_users=users,
        authenticated_sessions=users,
        login=percentiles([item["elapsed_ms"] for item in report["logins"]]),
        requests_per_s=report["requests"] / report["seconds"],
    )
    for op in ("suggestion", "search"):
        report[op] = percentiles([j[op + "_ms"] for j in report["journeys"]])
    return report
