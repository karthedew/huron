"""Start and discard Huron processes owned by this run. Never target a running service."""

from __future__ import annotations

import asyncio
import json
import os
import socket
import sys
import uuid
from contextlib import AsyncExitStack, asynccontextmanager, closing
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

import asyncpg
import httpx

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

ROOT = Path(__file__).resolve().parents[2]
HOST = "127.0.0.1"


@dataclass(frozen=True, slots=True)
class Stack:
    """Loopback origins and process IDs from the current deployment only."""

    api: str
    issuer: str
    web: str
    pids: dict[str, int]
    login_batch: int = 1
    large_catalog: bool = False


def server_url() -> str:
    """Require an explicit maintenance DSN outside application configuration."""
    value = os.environ.get("HURON_PERF_DATABASE_URL", "")
    parts = urlsplit(value)
    if (
        parts.scheme != "postgresql"
        or not parts.hostname
        or parts.path != "/postgres"
        or parts.query
        or parts.fragment
    ):
        raise ValueError("Set HURON_PERF_DATABASE_URL to a dedicated server ending in /postgres")
    live = urlsplit(os.environ.get("HURON_DATABASE_URL", ""))
    if live.hostname and (parts.hostname, parts.port or 5432) == (live.hostname, live.port or 5432):
        raise ValueError("Choose a different server from HURON_DATABASE_URL")
    return value


async def require_disposable(server: str) -> None:
    """Reject a server without the disposable cluster marker before any DDL."""
    db = await asyncpg.connect(server, timeout=5, command_timeout=5)
    try:
        if await db.fetchval("show cluster_name") != "huron-perf-disposable":
            raise ValueError("Use an isolated cluster named huron-perf-disposable")
    finally:
        await db.close()


@asynccontextmanager
async def deployment(
    database: str,
    accounts: dict[str, str],
    metrics: Path,
    pool: int,
    web: bool,
    *,
    cache: str = "disabled",
    login_batch: int = 1,
    large_catalog: bool = False,
) -> AsyncGenerator[Stack]:
    """Start the seeded test issuer, API and optional adapter-node process."""
    if not urlsplit(database).path.startswith("/huron_test_"):
        raise ValueError("A fresh test database is required")
    if web and not (ROOT / "web/build/index.js").exists():
        raise ValueError("Run npm run build in web before web trials")
    api_port, idp_port, web_port = _ports()
    api, issuer, origin = (f"http://{HOST}:{p}" for p in (api_port, idp_port, web_port))
    instance = str(uuid.uuid4())
    async with AsyncExitStack() as stack, httpx.AsyncClient(trust_env=False, timeout=2) as probe:
        pids: dict[str, int] = {}

        async def start(name: str, args: list[str], url: str, **env: str) -> httpx.Response:
            # Never inherit HURON_*, shell proxies, a config file or a live app URL.
            child = await asyncio.create_subprocess_exec(
                *args,
                cwd=ROOT,
                env={"PATH": os.environ["PATH"], **env},
                stdout=asyncio.subprocess.DEVNULL,
            )
            stack.push_async_callback(_stop, child)
            pids[name] = child.pid
            for _ in range(300):
                if child.returncode is not None:
                    raise RuntimeError(f"{name} quit during startup")
                try:
                    response = await probe.get(url)
                    if response.status_code == 200:
                        return response
                except httpx.TransportError:
                    pass
                await asyncio.sleep(0.1)
            raise RuntimeError(f"{name} did not become ready")

        identities = metrics.with_name("accounts.json")
        identities.write_text(json.dumps(accounts))
        await start(
            "issuer",
            ["node", "scripts/performance/idp.mjs", str(idp_port), api, origin],
            issuer + "/.well-known/openid-configuration",
            PERF_ACCOUNTS=str(identities),
        )
        health = await start(
            "api",
            [sys.executable, "-m", "scripts.performance.telemetry"],
            api + "/healthz",
            PERF_PORT=str(api_port),
            PERF_METRICS=str(metrics),
            HURON_CONFIG_FILE="",
            HURON_INSTANCE_ID=instance,
            HURON_DATABASE_URL=database,
            HURON_STORE="postgres",
            HURON_ISSUER=api,
            HURON_COMPANY_ISSUER=issuer,
            HURON_COMPANY_AUDIENCE="huron-cli",
            HURON_GROUP_DIRECTORY_URL=issuer,
            HURON_PLATFORM_ADMIN_GROUP="perf-platform",
            HURON_POOL_SIZE=str(pool),
            HURON_CACHE=json.dumps({"provider": cache}),
            HURON_LOG_LEVEL="WARNING",
        )
        if health.json()["instance_id"] != instance:
            raise RuntimeError("The API is not this run's instance")
        if web:
            await start(
                "web",
                ["node", "web/build/index.js"],
                origin + "/login",
                ORIGIN=origin,
                HOST=HOST,
                PORT=str(web_port),
                HURON_API_URL=api,
                HURON_WEB_OIDC_ISSUER=issuer,
                HURON_WEB_OIDC_CLIENT_ID="huron-web",
                HURON_WEB_OIDC_CLIENT_SECRET="e2e-secret",
                HURON_WEB_API_TIMEOUT_MS="10000",
            )
        yield Stack(api, issuer, origin, pids, login_batch, large_catalog)


def _ports() -> tuple[int, int, int]:
    with (
        closing(socket.socket()) as a,
        closing(socket.socket()) as b,
        closing(socket.socket()) as c,
    ):
        for sock in (a, b, c):
            sock.bind((HOST, 0))
        return a.getsockname()[1], b.getsockname()[1], c.getsockname()[1]


async def _stop(child: asyncio.subprocess.Process) -> None:
    if child.returncode is None:
        child.terminate()
        try:
            await asyncio.wait_for(child.wait(), 8)
        except TimeoutError:
            child.kill()
            await child.wait()
