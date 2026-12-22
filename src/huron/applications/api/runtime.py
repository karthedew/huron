"""Everything the service builds once at startup and shares across requests."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Protocol

import httpx
import structlog
from opentelemetry import trace

from huron import __version__
from huron.applications.api.settings import Settings
from huron.core.lake.bootstrap import BootstrapResult, Lake, LakeSettings, bootstrap, build_lake
from huron.core.lake.native.operations import NativeMetadata
from huron.core.lake.organizations.declarations import UNMANAGED, Declarations
from huron.core.lake.transaction import UnitOfWork
from huron.core.metastore.postgres import PostgresStore
from huron.core.metastore.store import MemoryStore
from huron.core.security.broker import (
    CompanyTokenVerifier,
    GroupDirectory,
    HttpGroupDirectory,
    KeyRing,
    TokenExchange,
    TokenIssuer,
    TokenVerifier,
)
from huron.pkg.cache import Cache
from huron.pkg.clock import Clock, SystemClock
from huron.pkg.errors import Unavailable
from huron.pkg.metrics import Metrics

__all__ = ["VERSION", "ClosableStore", "Runtime", "build_runtime"]

VERSION = __version__

#: The startup reconcile report's logger: one ``bootstrap.*`` event per organization it touched.
_bootstrap_log = structlog.get_logger("huron.api.bootstrap")


class ClosableStore(UnitOfWork, Protocol):
    """A unit of work the runtime can close."""

    async def close(self) -> None:
        """Release connections."""
        ...


@dataclass
class Runtime:
    """The service's shared objects."""

    settings: Settings
    native: NativeMetadata
    polaris_http: httpx.AsyncClient | None
    store: ClosableStore
    clock: Clock
    lake: Lake
    http: httpx.AsyncClient
    company: CompanyTokenVerifier
    groups: GroupDirectory | None
    tracer: trace.Tracer
    metrics: Metrics = field(default_factory=Metrics)
    cache: Cache = field(default_factory=Cache)
    owns_http: bool = False
    declarations: Declarations = UNMANAGED
    _ring: KeyRing | None = field(default=None, repr=False)
    _ring_loaded_at: datetime | None = field(default=None, repr=False)
    _ring_load: asyncio.Task[KeyRing] | None = field(default=None, repr=False)

    async def ring(self, *, refresh: bool = False) -> KeyRing:
        """The key ring, reloaded at most every ``key_cache_seconds`` unless ``refresh``."""
        if not refresh and (current := self._cached_ring()) is not None:
            return current
        if self.settings.key_cache_seconds <= 0:
            return await self.lake.keys.ring()
        # Share both the result and any checkout failure. A rotation always
        # starts a fresh read, even when an older read is still in flight.
        if refresh or self._ring_load is None:
            self._ring_loaded_at = self.clock.now()
            self._ring = None
            self._ring_load = asyncio.create_task(self.lake.keys.ring())
            self._ring_load.add_done_callback(self._ring_finished)
        return await asyncio.shield(self._ring_load)

    async def verifier(self) -> TokenVerifier:
        """A verifier over the current key ring."""
        return TokenVerifier(
            await self.ring(),
            self.settings.issuer,
            self.settings.audience,
            self.clock,
            self.settings.policy,
        )

    async def exchange(self) -> TokenExchange:
        """The token exchange over the current key ring."""
        issuer = TokenIssuer(
            await self.ring(),
            self.clock,
            self.settings.issuer,
            self.settings.audience,
            self.settings.token_ttl,
            self.settings.policy,
        )
        return TokenExchange(self.company, self.groups, issuer)

    async def ready(self) -> dict[str, bool]:
        """Readiness of each dependency."""
        ping = getattr(self.store, "ping", None)
        database = True if ping is None else bool(await ping())
        try:
            ring = await self.ring() if database else self._cached_ring()
            keys = bool(ring and ring.current.kid)
        except (LookupError, Unavailable):
            keys = False
        return {"database": database, "signing_keys": keys}

    async def close(self) -> None:
        """Release the store and the HTTP client the runtime created."""
        if self.polaris_http:
            await self.polaris_http.aclose()
        await self.cache.close()
        await self.store.close()
        if self.owns_http:
            await self.http.aclose()

    def _cached_ring(self) -> KeyRing | None:
        if self._ring_loaded_at is None:
            return None
        age = self.clock.now() - self._ring_loaded_at
        return self._ring if age < timedelta(seconds=self.settings.key_cache_seconds) else None

    def _ring_finished(self, task: asyncio.Task[KeyRing]) -> None:
        # Retrieve errors even if every caller disconnected. Only the latest
        # load may update the cache, and a failed read can be retried immediately.
        loaded = None if task.cancelled() or task.exception() else task.result()
        if self._ring_load is task:
            self._ring_load = None
            self._ring = loaded


async def build_runtime(
    settings: Settings,
    *,
    store: ClosableStore | None = None,
    http: httpx.AsyncClient | None = None,
    groups: GroupDirectory | None = None,
    clock: Clock | None = None,
    metrics: Metrics | None = None,
    tracer: trace.Tracer | None = None,
) -> Runtime:
    """Connect the store, bootstrap the lake and assemble the runtime."""
    clock = clock or SystemClock()
    metrics = metrics or Metrics()
    cache = settings.cache.build(str(settings.instance_id), settings.cache_url, metrics)
    declarations = settings.declarations
    lake_settings = LakeSettings(
        settings.platform_admin_group,
        settings.key_overlap,
        declarations,
        settings.platform_admin_user_id,
        tuple(v.identity(k) for k, v in settings.active_raw_profiles.items()),
        filesystem_enabled=settings.filesystem_enabled is not False,
        polaris_enabled=settings.polaris_enabled,
        polaris_provisioning_enabled=settings.polaris_provisioning_enabled,
        authorization_revision=settings.authorization_revision,
        authorization_mode=settings.authorization_mode,
        policy=settings.policy,
    )
    store = await _start_store(settings, store, metrics, tracer, clock, lake_settings, cache)
    owns_http = http is None
    client = http or httpx.AsyncClient(timeout=httpx.Timeout(10.0))
    native, polaris_http = _metadata(settings, store, clock)
    return Runtime(
        settings=settings,
        native=native,
        polaris_http=polaris_http,
        store=store,
        clock=clock,
        lake=build_lake(
            store, clock, lake_settings, search=settings.search.options(client, cache, metrics)
        ),
        cache=cache,
        metrics=metrics,
        tracer=tracer or trace.get_tracer("huron.applications.api.observability"),
        http=client,
        company=CompanyTokenVerifier(
            client,
            settings.company_issuer,
            settings.company_audience,
            clock,
            settings.groups_pointer,
            settings.company_client_ids,
            max_group_age=settings.token_ttl_seconds,
        ),
        groups=None
        if settings.authorization_mode != "directory"
        else groups
        or (
            HttpGroupDirectory(client, settings.group_directory_url)
            if settings.group_directory_url
            else None
        ),
        owns_http=owns_http,
        declarations=declarations,
    )


def _metadata(
    settings: Settings, store: ClosableStore, clock: Clock
) -> tuple[NativeMetadata, httpx.AsyncClient | None]:
    profiles = settings.polaris_readers if settings.polaris_enabled else ()
    polaris_http = httpx.AsyncClient(trust_env=False) if profiles else None
    readers = tuple(
        reader
        for profile in profiles
        if polaris_http and (reader := profile.reader(polaris_http)) is not None
    )
    return NativeMetadata(store, clock, settings.polaris_enabled, readers), polaris_http


async def _start_store(
    settings: Settings,
    supplied: ClosableStore | None,
    metrics: Metrics,
    tracer: trace.Tracer | None,
    clock: Clock,
    lake_settings: LakeSettings,
    cache: Cache,
) -> ClosableStore:
    store = supplied if supplied is not None else await _store(settings, metrics, tracer)
    try:
        _report(await bootstrap(store, clock, lake_settings))
    except BaseException:
        await cache.close()
        if supplied is None:
            await store.close()
        raise
    return store


def _report(result: BootstrapResult) -> None:
    """Log what the reconcile of the declared organizations changed, one event per change.

    Created, updated (display name or description) and regranted organizations are ``INFO``;
    organizations the configuration no longer declares are kept and reported at ``WARNING``.
    """
    reconciled = result.organizations
    for name in reconciled.created:
        _bootstrap_log.info("bootstrap.organization_created", name=name)
    for name in reconciled.updated:
        _bootstrap_log.info("bootstrap.organization_updated", name=name)
    for name in reconciled.regranted:
        _bootstrap_log.info("bootstrap.organization_regranted", name=name)
    for organization in reconciled.undeclared:
        _bootstrap_log.warning(
            "bootstrap.organization_undeclared",
            name=organization.name,
            catalog_count=organization.catalog_count,
        )


async def _store(
    settings: Settings, metrics: Metrics, tracer: trace.Tracer | None
) -> ClosableStore:
    if settings.store == "memory":
        return MemoryStore()
    store = PostgresStore(
        settings.database_url,
        settings.pool_size,
        pool_min_size=settings.pool_min_size,
        pool_acquire_timeout_seconds=settings.pool_acquire_timeout_seconds,
        metrics=metrics,
        tracer=tracer,
        statement_cache_size=settings.statement_cache_size,
    )
    await store.connect()
    return store
