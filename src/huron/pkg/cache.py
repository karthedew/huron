"""Bounded read-through caching of immutable bytes. Authority stays with the caller."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
from collections import OrderedDict
from time import monotonic
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from huron.pkg.metrics import Metrics

__all__ = ["Backend", "Cache", "LocalCache"]


class Backend(Protocol):
    """Operations required from a disposable store."""

    async def read(self, key: bytes) -> bytes | None:
        """Read a fresh item."""

    async def write(self, key: bytes, value: bytes, ttl: int) -> None:
        """Replace an item with a bounded lifetime."""

    async def delete(self, key: bytes) -> None:
        """Forget a cached value."""

    async def close(self) -> None:
        """Release resources."""


class LocalCache:
    """An expiring process-local LRU for small deployments."""

    def __init__(self, capacity: int) -> None:
        if capacity < 1:
            raise ValueError("Use a positive cache capacity")
        self._capacity = capacity
        self._items: OrderedDict[bytes, tuple[float, bytes]] = OrderedDict()

    async def read(self, key: bytes) -> bytes | None:
        """Return an unexpired value and move it to the end of the queue."""
        item = self._items.pop(key, None)
        if item is None or monotonic() >= item[0]:
            return None
        self._items[key] = item
        return item[1]

    async def write(self, key: bytes, value: bytes, ttl: int) -> None:
        """Store a value and enforce the entry limit."""
        self._items[key] = (monotonic() + ttl, value)
        self._items.move_to_end(key)
        if len(self._items) > self._capacity:
            self._items.popitem(last=False)

    async def delete(self, key: bytes) -> None:
        """Discard an item if present."""
        self._items.pop(key, None)

    async def close(self) -> None:
        """Discard all items."""
        self._items.clear()


class Cache:
    """Coalesce misses within a process. Skip the cache on I/O failure or timeout."""

    def __init__(
        self,
        backend: Backend | None = None,
        *,
        namespace: str = "",
        ttl: int = 300,
        max_bytes: int = 262144,
        metrics: Metrics | None = None,
    ) -> None:
        if min(ttl, max_bytes) < 1:
            raise ValueError("Use positive cache limits")
        self._backend = backend
        self._prefix = namespace + ":v1:"
        self._ttl = ttl
        self._max = max_bytes
        self._metrics = metrics
        self._locks = [asyncio.Lock() for _ in range(256)] if backend else []

    @property
    def enabled(self) -> bool:
        """Whether the caller should serialize cache values."""
        return self._backend is not None

    async def get_or_load(self, key: str, load: Callable[[], Awaitable[bytes]]) -> bytes:
        """Load on a miss. Never cache an exception or an oversized value."""
        if self._backend is None:
            return await load()
        digest = self._key(key)
        async with self._locks[digest[-1]]:
            try:
                result = await self._time("read", self._backend.read(digest))
            except OSError:
                return await load()
            if result is not None and len(result) <= self._max:
                self._event("hit")
                return result
            self._event("miss")
            value = await load()
            if len(value) <= self._max:
                await self._change("write", self._backend.write(digest, value, self._ttl))
            return value

    async def invalidate(self, key: str) -> None:
        """Drop an obsolete version. Use a new key for the replacement even on failure."""
        if self._backend:
            digest = self._key(key)
            async with self._locks[digest[-1]]:
                await self._change("delete", self._backend.delete(digest))

    async def close(self) -> None:
        """Release the backing store."""
        if self._backend:
            await self._backend.close()

    def _key(self, key: str) -> bytes:
        return b"huron:" + hashlib.sha256((self._prefix + key).encode()).digest()

    def _event(self, result: str) -> None:
        if self._metrics:
            self._metrics.count("cache_requests", operation=result)

    async def _change(self, operation: str, action: Awaitable[None]) -> None:
        with contextlib.suppress(OSError):
            await self._time(operation, action)

    async def _time[T](self, operation: str, action: Awaitable[T]) -> T:
        start = monotonic()
        try:
            return await action
        except OSError:
            self._event("error")
            raise
        finally:
            if self._metrics:
                self._metrics.observe("cache_seconds", monotonic() - start, operation)
