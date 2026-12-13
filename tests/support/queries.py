"""Count live asyncpg statements inside an application transaction."""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

from huron.core.metastore.postgres import PostgresStore, PostgresTransaction


@dataclass(frozen=True, slots=True)
class Statement:
    """The executed SQL and its bound values, only for synthetic test data."""

    query: str
    args: tuple[Any, ...]


class RecordedStore:
    """Capture application queries without counting pool or transaction management."""

    def __init__(self, store: PostgresStore) -> None:
        self.store = store
        self.statements: list[Statement] = []
        self.acquisitions = 0

    @asynccontextmanager
    async def transaction(self, *, snapshot: bool = False) -> AsyncGenerator[PostgresTransaction]:
        """Observe the real driver on the leased connection."""
        async with self.store.transaction(snapshot=snapshot) as tx:
            self.acquisitions += 1
            with tx.connection.query_logger(self._record):
                yield tx
                # The driver schedules synchronous loggers for the next event loop turn.
                await asyncio.sleep(0)

    async def close(self) -> None:
        """The enclosing database fixture owns the store and closes it."""

    def _record(self, record: Any) -> None:
        self.statements.append(Statement(record.query, record.args))
