"""The PostgreSQL unit of work: an asyncpg pool and transactions over one connection."""

from __future__ import annotations

import json
import uuid
from contextlib import asynccontextmanager
from time import monotonic
from typing import TYPE_CHECKING, Any

import asyncpg
from opentelemetry import trace

from huron.core.metastore.audit.postgres import PostgresAudit
from huron.core.metastore.catalogs.postgres import PostgresCatalogs
from huron.core.metastore.collections.postgres import PostgresCollections
from huron.core.metastore.discovery import PostgresDiscovery
from huron.core.metastore.grants.postgres import PostgresGrants
from huron.core.metastore.keys.postgres import PostgresKeys
from huron.core.metastore.namespaces.postgres import PostgresNamespaces
from huron.core.metastore.organizations.postgres import PostgresOrganizations
from huron.core.metastore.schemas.postgres import PostgresSchemas
from huron.core.metastore.storage.store import PostgresDirectories
from huron.pkg.errors import Unavailable

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from huron.core.metastore.rows import Db
    from huron.pkg.metrics import Metrics

__all__ = ["BOOTSTRAP_LOCK", "PostgresStore", "PostgresTransaction", "lock_key"]


def lock_key(namespace: str, value: uuid.UUID) -> int:
    """A signed 64-bit advisory-lock key for ``value`` within a lock namespace."""
    digest = uuid.uuid5(uuid.NAMESPACE_URL, f"huron:{namespace}:{value}")
    return int.from_bytes(digest.bytes[:8], "big", signed=True)


BOOTSTRAP_LOCK = uuid.UUID("0192b6a0-b007-7000-8000-000000000000")
"""The value whose ``bootstrap`` advisory-lock key serializes service bootstraps."""


class PostgresTransaction:
    """Every area's PostgreSQL store sharing one connection inside one transaction."""

    def __init__(self, connection: Db) -> None:
        self.connection = connection
        self.organizations = PostgresOrganizations(connection)
        self.catalogs = PostgresCatalogs(connection)
        self.namespaces = PostgresNamespaces(connection)
        self.collections = PostgresCollections(connection)
        self.directories = PostgresDirectories(connection)
        self.discovery = PostgresDiscovery(connection)
        self.schemas = PostgresSchemas(connection)
        self.audit = PostgresAudit(connection)
        self.grants = PostgresGrants(connection)
        self.keys = PostgresKeys(connection)

    async def lock_catalog(self, catalog_id: uuid.UUID) -> None:
        """Take the catalog's transaction-scoped advisory lock."""
        await self.connection.execute(
            "select pg_advisory_xact_lock($1)", lock_key("catalog", catalog_id)
        )

    async def lock_bootstrap(self) -> None:
        """Take the transaction-scoped advisory lock every bootstrap shares."""
        await self.connection.execute(
            "select pg_advisory_xact_lock($1)", lock_key("bootstrap", BOOTSTRAP_LOCK)
        )


class PostgresStore:
    """A unit of work over an asyncpg pool."""

    def __init__(
        self,
        dsn: str,
        pool_size: int = 10,
        *,
        metrics: Metrics | None = None,
        statement_cache_size: int = 100,
    ) -> None:
        self._metrics = metrics
        self._statements = statement_cache_size
        self._dsn = dsn
        self._pool_size = pool_size
        self._pool: asyncpg.Pool[asyncpg.Record] | None = None

    async def connect(self) -> None:
        """Open the pool; raises ``Unavailable`` when the database is unreachable."""
        try:
            self._pool = await asyncpg.create_pool(
                self._dsn,
                min_size=1,
                max_size=self._pool_size,
                init=self._init_connection,
                statement_cache_size=self._statements,
            )
        except (OSError, asyncpg.PostgresError) as error:
            raise Unavailable("the database is unreachable") from error

    async def close(self) -> None:
        """Close the pool."""
        if self._pool is not None:
            await self._pool.close()
            self._pool = None

    async def ping(self) -> bool:
        """Whether the database is available with the current search projection."""
        if self._pool is None:
            return False
        try:
            value = await self._pool.fetchval(
                "select to_regclass('huron.search_documents') is not null and "
                "to_regclass('huron.search_jobs') is not null"
            )
            return value is True
        except (OSError, asyncpg.PostgresError, asyncpg.InterfaceError):
            return False

    @asynccontextmanager
    async def transaction(self) -> AsyncGenerator[PostgresTransaction]:
        """A transaction on one pooled connection; an exception rolls it back."""
        if self._pool is None:
            raise Unavailable("the database pool is not open")
        started = monotonic()
        async with self._pool.acquire() as connection:
            if self._metrics:
                self._metrics.observe("pool_wait_seconds", monotonic() - started)
            with trace.get_tracer(__name__).start_as_current_span(
                "postgresql.transaction",
                kind=trace.SpanKind.CLIENT,
                record_exception=False,
                set_status_on_exception=False,
            ):
                async with connection.transaction():
                    yield PostgresTransaction(connection)

    async def collect_metrics(self, hybrid: bool) -> None:
        """Sample current utilization and, when enabled, the oldest indexing job."""
        pool, metrics = self._pool, self._metrics
        if pool is None or metrics is None:
            return
        metrics.gauge("pool_in_use", pool.get_size() - pool.get_idle_size())
        metrics.gauge("pool_capacity", pool.get_max_size())
        if hybrid:
            row = await pool.fetchrow(
                "select count(*) as depth, "
                "coalesce(extract(epoch from now()-min(queued_at)),0)::float as age "
                "from huron.search_jobs where next_attempt is not null",
                timeout=2,
            )
            if row is not None:
                metrics.gauge("index_queue_depth", row["depth"])
                metrics.gauge("index_oldest_seconds", row["age"])

    async def _init_connection(self, connection: asyncpg.Connection[asyncpg.Record]) -> None:
        for name in ("jsonb", "json"):
            await connection.set_type_codec(
                name, encoder=_dumps, decoder=json.loads, schema="pg_catalog"
            )
        if self._metrics:
            connection.add_query_logger(self._query)

    def _query(self, record: asyncpg.connection.LoggedQuery) -> None:
        if self._metrics:
            self._metrics.observe("database_query_seconds", record.elapsed)


def _dumps(value: Any) -> str:
    return json.dumps(value, separators=(",", ":"))
