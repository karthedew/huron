"""Bounded requests to the operator's internal embedding service."""

from __future__ import annotations

import asyncio
import json
import math
from time import monotonic
from typing import TYPE_CHECKING

import httpx

if TYPE_CHECKING:
    from huron.applications.api.search import SearchSettings
    from huron.pkg.cache import Cache
    from huron.pkg.metrics import Metrics

_MAX_BYTES = 1024 * 1024


class InternalEmbeddings:
    """Send one approved string. Never forward API credentials or log the input."""

    def __init__(
        self,
        client: httpx.AsyncClient,
        settings: SearchSettings,
        *,
        cache: Cache | None = None,
        metrics: Metrics | None = None,
        indexing: bool = False,
    ) -> None:
        if not settings.endpoint or not settings.model.strip():
            raise ValueError("configure a model and endpoint for embeddings")
        self._client = client
        self._settings = settings
        self._endpoint = str(settings.endpoint)
        self._operation = "index" if indexing else "query"
        self._metrics = metrics
        self._cache = None if indexing else cache

    @property
    def model(self) -> str:
        """Identify the exact version requested by this deployment."""
        return self._settings.model

    async def embed(self, text: str) -> tuple[float, ...] | None:
        """Fail back to lexical search on timeout, invalid vector or service failure."""
        if not text.strip():
            return None
        try:
            async with asyncio.timeout(self._settings.timeout_seconds):
                return await self._load(text)
        except (OSError, httpx.HTTPError, ValueError, OverflowError, RecursionError):
            if self._metrics:
                self._metrics.count("embedding_failures", operation=self._operation)
            return None

    async def _load(self, text: str) -> tuple[float, ...]:
        if not self._cache or not self._cache.enabled:
            return await self._request(text)
        key = json.dumps(["embedding", self._endpoint, self.model, self._settings.dimensions, text])

        async def load() -> bytes:
            return json.dumps(await self._request(text)).encode()

        data = await self._cache.get_or_load(key, load)
        return _vector(json.loads(data), self._settings.dimensions)

    async def _request(self, text: str) -> tuple[float, ...]:
        start = monotonic()
        try:
            body = await self._read(text)
            if not isinstance(body, dict) or body.get("model") != self.model:
                raise ValueError("the embedding service returned a different model")
            return _vector(body.get("embedding"), self._settings.dimensions)
        finally:
            if self._metrics:
                self._metrics.observe("embedding_seconds", monotonic() - start, self._operation)

    async def _read(self, text: str) -> object:
        # Build a fresh request, without the client's default cookies or headers.
        request = httpx.Request(
            "POST",
            self._endpoint,
            json={"model": self.model, "input": text},
            headers={"Accept-Encoding": "identity"},
        )
        response = await self._client.send(request, stream=True, auth=None, follow_redirects=False)
        try:
            response.raise_for_status()
            data = bytearray()
            async for chunk in response.aiter_bytes():
                if len(data) + len(chunk) > _MAX_BYTES:
                    raise ValueError("the embedding response exceeds one MiB")
                data.extend(chunk)
            return json.loads(data)
        finally:
            await response.aclose()


def _vector(data: object, dimensions: int) -> tuple[float, ...]:
    if not isinstance(data, list) or len(data) != dimensions:
        raise ValueError("unexpected embedding dimensions")
    if any(type(number) not in {int, float} for number in data):
        raise ValueError("the embedding contains nonnumeric values")
    values = tuple(float(x) for x in data)
    norm = math.hypot(*values)
    if not math.isfinite(norm) or norm == 0:
        raise ValueError("the embedding must be finite and nonzero")
    # Normalization also guarantees that each component fits PostgreSQL real.
    return tuple(value / norm for value in values)
