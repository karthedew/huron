"""A small RESP2 connection pool for a standalone Valkey cache."""

from __future__ import annotations

import asyncio
import ssl
from urllib.parse import unquote, urlsplit

__all__ = ["ValkeyCache"]

type Channel = tuple[asyncio.StreamReader, asyncio.StreamWriter]


class ValkeyCache:
    """Use one outstanding command per connection. Never retry a partially read reply."""

    def __init__(self, url: str, pool_size: int, timeout: float, max_bytes: int) -> None:
        parts = urlsplit(url)
        if parts.scheme not in {"redis", "rediss"} or not parts.hostname:
            raise ValueError("Set the Valkey host and redis or rediss scheme")
        if any((parts.query, parts.fragment, parts.path not in {"", "/"})):
            raise ValueError("Use a dedicated Valkey instance without a path or query")
        if min(timeout, pool_size, max_bytes) <= 0:
            raise ValueError("Use positive Valkey limits")
        self._host = parts.hostname
        self._port = parts.port or 6379
        self._tls = ssl.create_default_context() if parts.scheme == "rediss" else None
        self._auth = tuple(unquote(p).encode() for p in (parts.username, parts.password) if p)
        self._timeout = timeout
        self._max = max_bytes
        self._slots = asyncio.Semaphore(pool_size)
        self._idle: list[Channel] = []

    async def read(self, key: bytes) -> bytes | None:
        """Read one bounded bulk string."""
        return await self._command(b"GET", key)

    async def write(self, key: bytes, value: bytes, ttl: int) -> None:
        """Set the value and expiration atomically."""
        await self._command(b"SET", key, value, b"EX", str(ttl).encode())

    async def delete(self, key: bytes) -> None:
        """Remove the key."""
        await self._command(b"DEL", key)

    async def close(self) -> None:
        """Release sockets after the application drains its requests."""
        while self._idle:
            self._idle.pop()[1].close()

    async def _command(self, *args: bytes) -> bytes | None:
        try:
            async with asyncio.timeout(self._timeout), self._slots:
                return await self._exchange(args)
        except (EOFError, ValueError, asyncio.LimitOverrunError) as exc:
            raise OSError("Invalid cache reply") from exc

    async def _exchange(self, args: tuple[bytes, ...]) -> bytes | None:
        fresh = not self._idle
        channel = (
            await asyncio.open_connection(self._host, self._port, ssl=self._tls, limit=4096)
            if fresh
            else self._idle.pop()
        )
        reader, writer = channel
        try:
            if fresh and self._auth:
                await _send(writer, (b"AUTH", *self._auth))
                if await reader.readuntil(b"\r\n") != b"+OK\r\n":
                    raise OSError("Cache authentication failed")
            await _send(writer, args)
            reply = await _reply(reader, args[0], self._max)
        except BaseException:
            writer.close()
            raise
        self._idle.append(channel)
        return reply


async def _send(writer: asyncio.StreamWriter, args: tuple[bytes, ...]) -> None:
    writer.write(f"*{len(args)}\r\n".encode())
    for arg in args:
        writer.write(f"${len(arg)}\r\n".encode() + arg + b"\r\n")
    await writer.drain()


async def _reply(reader: asyncio.StreamReader, command: bytes, maximum: int) -> bytes | None:
    header = await reader.readuntil(b"\r\n")
    if command == b"GET" and header.startswith(b"$"):
        size = int(header[1:-2])
        if size == -1:
            return None
        if 0 <= size <= maximum:
            value = await reader.readexactly(size + 2)
            if value.endswith(b"\r\n"):
                return value[:-2]
    elif (command == b"SET" and header == b"+OK\r\n") or (
        command == b"DEL" and header in (b":0\r\n", b":1\r\n")
    ):
        return None
    raise OSError("Unexpected cache reply")
