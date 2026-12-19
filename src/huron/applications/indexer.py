"""Repair PostgreSQL lexical projections and index published collections for ranking."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import hmac
import signal
from typing import TYPE_CHECKING

import asyncpg
import httpx
import uvicorn
from fastapi import FastAPI, Request, Response

from huron.applications.api.settings import Settings
from huron.applications.embeddings import InternalEmbeddings
from huron.core.metastore.search.jobs import IndexQueue
from huron.pkg.metrics import Metrics

if TYPE_CHECKING:
    from huron.core.lake.discovery.provider import Embeddings


class Indexer:
    """Process each lease outside the transaction that recorded the metadata change."""

    def __init__(self, queue: IndexQueue, embeddings: Embeddings) -> None:
        self._queue = queue
        self._embeddings = embeddings

    async def step(self) -> bool:
        """Return false if the queue has no work available now."""
        job = await self._queue.claim()
        if not job:
            return await self._queue.repair()
        vector = await self._embeddings.embed(job.text)
        if vector is None:
            await self._queue.retry(job)
        else:
            await self._queue.complete(job, self._embeddings.model, vector)
        return True

    async def run(self, stop: asyncio.Event) -> None:
        """Poll until shutdown, allowing active inference to finish."""
        while not stop.is_set():
            if not await self.step():
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(stop.wait(), timeout=1)


def metrics_app(token: str, metrics: Metrics) -> FastAPI:
    """Expose only worker metrics. Require the operator's scraping credential."""
    app = FastAPI(openapi_url=None)

    @app.get("/metrics")
    async def scrape(request: Request) -> Response:
        """Return no details unless this is an authenticated scrape."""
        if not token or not hmac.compare_digest(
            request.headers.get("authorization", "").encode(), f"Bearer {token}".encode()
        ):
            return Response(status_code=404)
        return Response(
            metrics.render(),
            media_type="text/plain; version=0.0.4",
            headers={"Cache-Control": "no-store"},
        )

    return app


async def main() -> None:
    """Read the same settings and database secret as the API, with one connection."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--reindex", action="store_true", help="Rebuild lexical rows and queue enabled embeddings."
    )
    args = parser.parse_args()
    settings = Settings()
    if settings.store != "postgres" or (not args.reindex and settings.search.ranking != "hybrid"):
        parser.error("select PostgreSQL and enable hybrid search for the embedding worker")
    stop = asyncio.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        asyncio.get_running_loop().add_signal_handler(sig, stop.set)
    db = await asyncpg.connect(
        settings.database_url, statement_cache_size=settings.statement_cache_size
    )
    try:
        queue = IndexQueue(db)
        if settings.search.ranking == "lexical":
            print(f"Rebuilt {await queue.rebuild()} search records")
            return
        if not await db.fetchval("select to_regtype('vector') is not null"):
            parser.error("enable the vector extension in this database")
        if args.reindex:
            print(f"Queued {await queue.reindex()} records")
            return
        async with httpx.AsyncClient(trust_env=False) as client:
            metrics = Metrics()
            provider = InternalEmbeddings(client, settings.search, metrics=metrics, indexing=True)
            worker = Indexer(queue, provider)
            token = settings.metrics_token.get_secret_value()
            if token:
                await _serve(worker, stop, metrics_app(token, metrics))
            else:
                await worker.run(stop)
    finally:
        await db.close()


async def _serve(worker: Indexer, stop: asyncio.Event, app: FastAPI) -> None:
    server = uvicorn.Server(uvicorn.Config(app, host="0.0.0.0", port=9090, access_log=False))
    async with asyncio.TaskGroup() as group:
        task = group.create_task(server.serve())
        task.add_done_callback(lambda _: stop.set())
        try:
            await worker.run(stop)
        finally:
            server.should_exit = True


if __name__ == "__main__":
    asyncio.run(main())
