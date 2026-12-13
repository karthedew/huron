"""Separate real browser timings from the HTTP generator's measurements."""

import json
from unittest.mock import AsyncMock, patch

import pytest
from scripts.performance.browser import measure_browser
from scripts.performance.client import Incorrect
from scripts.performance.data import Dataset
from scripts.performance.stack import Stack


@pytest.mark.parametrize("outcome", ["passed", "exit", "missing login", "missing search"])
async def test_browser_requires_every_login_and_search(outcome: str) -> None:
    stack = Stack("api", "issuer", "http://127.0.0.1:1", {})
    users = {"perf000": "admin", "perf001": "reader"}
    report = {
        "seconds": 2,
        "requests": 20,
        "logins": [] if outcome == "missing login" else [{"elapsed_ms": 76}] * 2,
        "journeys": []
        if outcome == "missing search"
        else [{"suggestion_ms": 320, "search_ms": 40}] * 4,
    }
    process = AsyncMock(returncode=int(outcome == "exit"))
    process.communicate.return_value = (json.dumps(report).encode(), b"")
    with patch("asyncio.create_subprocess_exec", return_value=process):
        measured = measure_browser(stack, Dataset(10000, 1212), users, 2, 2)
        if outcome != "passed":
            with pytest.raises(Incorrect):
                await measured
            return
        result = await measured
    assert result["active_users"] == result["authenticated_sessions"] == 2
    assert result["requests_per_s"] == 10
    assert result["login"]["p95_ms"] == 76
    assert result["suggestion"]["p95_ms"] == 320
    assert result["search"]["p95_ms"] == 40
