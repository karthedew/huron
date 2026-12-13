"""Disposable cache correctness under eviction, concurrent reads and transport failure."""

from __future__ import annotations

import asyncio
from unittest.mock import patch

import pytest

from huron.pkg.cache import Cache, LocalCache
from huron.pkg.metrics import Metrics
from huron.pkg.valkey import ValkeyCache


async def test_cache_coalesces_reads_and_does_not_cache_large_values_or_errors() -> None:
    calls = 0

    async def load() -> bytes:
        nonlocal calls
        calls += 1
        await asyncio.sleep(0)
        return b"ok"

    async def broken() -> bytes:
        raise OSError("source unavailable")

    disabled = Cache()
    assert not disabled.enabled
    assert await disabled.get_or_load("k", load) == b"ok"
    await disabled.invalidate("k")
    await disabled.close()
    backend = LocalCache(1)
    metrics = Metrics()
    cache = Cache(backend, max_bytes=2, metrics=metrics)
    calls = 0
    assert (
        await asyncio.gather(*(cache.get_or_load("secret", load) for _ in range(20)))
        == [b"ok"] * 20
    )
    assert calls == 1
    assert b'huron_cache_requests_total{operation="hit"} 19.0' in metrics.render()
    assert b"secret" not in metrics.render()
    await cache.invalidate("secret")
    with pytest.raises(OSError, match="source unavailable"):
        await cache.get_or_load("secret", broken)
    await cache.get_or_load("secret", load)
    await cache.get_or_load("other", load)
    await cache.get_or_load("secret", load)
    assert calls == 4
    await cache.close()
    tiny = Cache(backend, max_bytes=1)
    await tiny.get_or_load("secret", load)
    await tiny.get_or_load("secret", load)
    assert calls == 6


async def test_exact_expiry_and_invalid_limits() -> None:
    cache = LocalCache(2)
    with patch("huron.pkg.cache.monotonic", side_effect=[1, 2, 3]):
        await cache.write(b"key", b"", 2)
        assert await cache.read(b"key") == b""
        assert await cache.read(b"key") is None
    with pytest.raises(ValueError):
        LocalCache(0)
    with pytest.raises(ValueError):
        Cache(ttl=0)
    for url in ("", "http://cache", "redis://cache/path", "redis://host?query"):
        with pytest.raises(ValueError):
            ValkeyCache(url, 1, 1, 10)
    with pytest.raises(ValueError):
        ValkeyCache("redis://host", 0, 1, 1)


async def test_bounded_binary_protocol_and_outage_fallback() -> None:
    commands: list[list[bytes]] = []
    replies = iter([b"+OK", b"$-1", b"+OK", b"$3\r\na\x00b", b":1", b"$9999", b"-ERR"])

    async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            while line := await reader.readline():
                fields = []
                for _ in range(int(line[1:])):
                    size = int((await reader.readline())[1:])
                    fields.append((await reader.readexactly(size + 2))[:-2])
                commands.append(fields)
                writer.write(next(replies) + b"\r\n")
                await writer.drain()
        finally:
            writer.close()

    async def load() -> bytes:
        return b"source"

    server = await asyncio.start_server(serve, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    store = ValkeyCache(f"redis://user:p%40ss@127.0.0.1:{port}", 1, 0.5, 32)
    async with server:
        assert await store.read(b"k") is None
        await store.write(b"k", b"a\x00b", 2)
        assert await store.read(b"k") == b"a\x00b"
        await store.delete(b"k")
        assert commands[0] == [b"AUTH", b"user", b"p@ss"]
        assert commands[2] == [b"SET", b"k", b"a\x00b", b"EX", b"2"]
        with pytest.raises(OSError):
            await store.read(b"k")
        with pytest.raises(OSError, match="authentication"):
            await store.read(b"k")
    metrics = Metrics()
    cache = Cache(store, metrics=metrics)
    assert await cache.get_or_load("k", load) == b"source"
    await cache.invalidate("k")
    assert b'operation="error"' in metrics.render()
    await cache.close()


def test_active_users_are_distinct_recent_and_anonymous() -> None:
    metrics = Metrics()
    with patch("huron.pkg.metrics.monotonic", side_effect=[0, 1, 2, 3, 301, 302]):
        metrics.active("alice")
        metrics.active("carol")
        metrics.active("alice")
        metrics.response("search", 200)
        body = metrics.render()
        assert b"alice" not in body and b"carol" not in body
        assert b'huron_http_requests_total{operation="search",status="2xx"} 1' in body
        assert b"huron_active_users 2.0" in body
        assert b"huron_active_users 1.0" in metrics.render()
        assert b"huron_active_users 0.0" in metrics.render()
