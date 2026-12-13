"""Drive a private stack locally or on another test host over loopback-only SSH forwards."""

from __future__ import annotations

import asyncio
import json
import os
import platform
import resource
import shlex
import ssl
import sys
import time
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import asdict
from typing import TYPE_CHECKING, Any, Protocol
from urllib.parse import urlsplit

import httpx
from scripts.performance.client import Incorrect, Session, Traffic
from scripts.performance.data import Dataset
from scripts.performance.stack import Stack
from scripts.performance.workload import Step, baseline, exercise, percentiles, race

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Callable

TIMEOUT = 15


class Driver(Protocol):
    """A generator on this machine or a dedicated test host."""

    async def login(self, count: int) -> dict[str, Any]:
        """Start one distinct session per user."""
        ...

    async def run(self, step: Step | None, exhausted: Callable[[], bool]) -> dict[str, Any]:
        """Exercise the target or run its preflight checks."""
        ...


class Generator:
    """Keep all sessions in this process. No credentials cross the control channel."""

    def __init__(
        self,
        stack: Stack,
        size: int,
        seed: int,
        accounts: dict[str, str],
        web: bool,
        *,
        population: int | None = None,
    ):
        self.stack = stack
        self.dataset = Dataset(size, seed, population or len(accounts), stack.large_catalog)
        self.accounts = accounts
        self.web = web
        self.clients = AsyncExitStack()
        self.users: list[Session] = []
        self._tls = ssl.create_default_context()

    async def login(self, count: int) -> dict[str, Any]:
        """Measure a fresh set of logins outside the load interval."""
        await self.clients.aclose()
        self.users = []
        started = time.monotonic()
        times: list[float] = []
        for index, (name, role) in enumerate(self.accounts.items()):
            if index == count:
                break
            client = await self.clients.enter_async_context(
                httpx.AsyncClient(
                    timeout=TIMEOUT,
                    trust_env=False,
                    verify=self._tls,
                    limits=httpx.Limits(keepalive_expiry=3),
                )
            )
            session = Session(
                self.stack,
                self.dataset,
                self.web,
                int(name.removeprefix("perf")),
                name,
                role,
                client,
                Traffic(),
            )
            self.users.append(session)
        for i in range(0, len(self.users), self.stack.login_batch):
            group = self.users[i : i + self.stack.login_batch]
            async with asyncio.TaskGroup() as tasks:
                attempts = [tasks.create_task(user.login()) for user in group]
            times.extend(task.result() for task in attempts)
            if self.web:
                self.clients.push_async_callback(self._logout, group)
        return {
            "sessions": len(times),
            "seconds": time.monotonic() - started,
            "peak_logins": min(len(times), self.stack.login_batch),
            **percentiles(times),
        }

    async def _logout(self, group: list[Session]) -> None:
        replies = await asyncio.gather(
            *(
                s.http.post(self.stack.web + "/logout", headers={"origin": self.stack.web})
                for s in group
            )
        )
        if any(r.status_code != 303 for r in replies):
            raise Incorrect("web sign-out failed")

    async def run(self, step: Step | None, exhausted: Callable[[], bool]) -> dict[str, Any]:
        """Run the checks or a single timed interval."""
        before = resource.getrusage(resource.RUSAGE_SELF)
        if step is None:
            result = await baseline(self.users)
            result["race"] = await race(self.users)
            by_role = {s.role: s for s in self.users}
            if not self.web and "reader" in by_role and "admin" in by_role:
                result["revoke_restore"] = await by_role["reader"].revocation(by_role["admin"])
        else:
            result = await exercise(step, self.users, exhausted)
        after = resource.getrusage(resource.RUSAGE_SELF)
        result["generator"] = {
            "cpu_seconds": round(
                after.ru_utime + after.ru_stime - before.ru_utime - before.ru_stime, 3
            ),
            "peak_rss_kib": after.ru_maxrss // (1024 if sys.platform == "darwin" else 1),
            "cores": os.cpu_count(),
            "system": platform.platform(),
        }
        return result


@asynccontextmanager
async def driver(
    stack: Stack,
    size: int,
    seed: int,
    accounts: dict[str, str],
    web: bool,
    host: str | None,
    checkout: str,
) -> AsyncGenerator[Driver]:
    """Use the same protocol for local and separate-host generators."""
    if not host:
        generator = Generator(stack, size, seed, accounts, web)
        async with generator.clients:
            yield generator
        return
    forwards = []
    for url in (stack.issuer, stack.api, stack.web):
        port = urlsplit(url).port
        forwards.extend(["-R", f"127.0.0.1:{port}:127.0.0.1:{port}"])
    remote = await asyncio.create_subprocess_exec(
        "ssh",
        "-T",
        "-oBatchMode=yes",
        "-oExitOnForwardFailure=yes",
        *forwards,
        "--",
        host,
        f"cd {shlex.quote(checkout)} && exec .venv/bin/python -m scripts.performance.generator",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        limit=2**22,
    )
    try:
        channel = _Remote(remote)
        await channel.send(
            dict(stack=asdict(stack), size=size, seed=seed, accounts=accounts, web=web)
        )
        yield channel
    finally:
        if remote.stdin:
            remote.stdin.close()
        try:
            await asyncio.wait_for(remote.wait(), 5)
        except TimeoutError:
            remote.kill()
            await remote.wait()


class _Remote:
    def __init__(self, process: asyncio.subprocess.Process) -> None:
        self.process = process

    async def send(self, command: dict[str, Any]) -> dict[str, Any]:
        writer, reader = self.process.stdin, self.process.stdout
        assert writer and reader
        writer.write((json.dumps(command) + "\n").encode())
        await writer.drain()
        answer = await reader.readline()
        if not answer:
            raise Incorrect("remote generator stopped, check its error output")
        result: dict[str, Any] = json.loads(answer)
        return result

    async def login(self, count: int) -> dict[str, Any]:
        return await self.send({"count": count})

    async def run(self, step: Step | None, exhausted: Callable[[], bool]) -> dict[str, Any]:
        task = asyncio.create_task(self.send({"step": asdict(step) if step else None}))
        try:
            while not task.done():
                if exhausted():
                    raise Incorrect("sustained resource exhaustion")
                await asyncio.wait([task], timeout=1)
            return task.result()
        finally:
            task.cancel()


async def _serve() -> None:
    config = json.loads(input())
    generator = Generator(Stack(**config.pop("stack")), **config)
    print("{}", flush=True)
    async with generator.clients:
        for line in sys.stdin:
            request = json.loads(line)
            if "count" in request:
                result = await generator.login(request["count"])
            else:
                step = request["step"]
                result = await generator.run(Step(**step) if step else None, lambda: False)
            print(json.dumps(result), flush=True)


if __name__ == "__main__":
    asyncio.run(_serve())
