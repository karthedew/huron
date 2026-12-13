"""Opt-in Playwright server. Never mount a real volume or use a configured database."""

import asyncio
import os
import secrets
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
from fastapi import FastAPI

from huron.applications.api.app import create_app
from huron.applications.api.runtime import build_runtime
from huron.applications.api.settings import Settings
from huron.applications.storage.owner import DirectoryOwner
from huron.applications.storage.reader import Reader
from huron.core.lake.storage.operations import Provisioner
from tests.support.volume import profile, temporary_volume


@asynccontextmanager
async def lifespan(server: FastAPI) -> AsyncGenerator[None]:
    """Use a separate temporary tree with the real worker, reader and API."""
    if os.getenv("HURON_STORE") != "memory" or os.getenv("HURON_E2E_RAW") != "1":
        raise RuntimeError("the Raw test server requires the isolated test stack")
    with TemporaryDirectory() as directory:
        root = Path(directory)
        conf = profile(root)
        settings = Settings(raw_profiles={"demo": conf}, store="memory")  # type: ignore[call-arg]
        token = secrets.token_urlsafe(32)
        os.environ[conf.reader_secret_env] = token
        volume = temporary_volume(conf)
        reader = Reader(volume, token)
        mounts = {conf.reader_url: httpx.ASGITransport(app=reader.app)}
        async with httpx.AsyncClient(mounts=mounts) as client:
            runtime = await build_runtime(settings, http=client)
            server.state.runtime = runtime
            with volume.open(reader=False) as fd:
                worker = Provisioner(
                    runtime.store, runtime.clock, conf.identity("demo"), DirectoryOwner(fd, volume)
                )
                task = asyncio.create_task(_process(worker, root))
                try:
                    yield
                finally:
                    task.cancel()
                    with suppress(asyncio.CancelledError):
                        await task
                    await runtime.close()


async def _process(worker: Provisioner, root: Path) -> None:
    while True:
        row = await worker.step()
        if row and row.kind == "collection" and row.state == "ready":
            destination = root / row.path
            item = destination / "observations.csv"
            item.write_text("seconds,temperature\n1,13\n")
            item.chmod(0o660)
            (destination / "private.txt").touch(mode=0o600)
            (destination / "measurements").mkdir()
            (destination / "measurements").chmod(0o2770)
        await asyncio.sleep(0.05)


app = create_app()
app.router.lifespan_context = lifespan
