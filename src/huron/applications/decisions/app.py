"""Separate, read-only decision service for a single authenticated Polaris deployment."""

from __future__ import annotations

import hmac
import json
import os
import re
import sys
from contextlib import AsyncExitStack, asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from huron.applications.api.settings import Settings
from huron.applications.decisions.models import DecisionConfig, DecisionRequest
from huron.core.lake.bootstrap import LakeSettings
from huron.core.lake.native.authorization import NativeAuthorization
from huron.core.metastore.postgres import PostgresStore
from huron.core.security.broker import CompanyTokenVerifier, TokenInvalid
from huron.core.security.rbac import Actor
from huron.pkg.clock import SystemClock

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from huron.core.lake.transaction import UnitOfWork
    from huron.pkg.clock import Clock

__all__ = ["create_app"]


def create_app(
    *,
    settings: Settings | None = None,
    store: UnitOfWork | None = None,
    http: httpx.AsyncClient | None = None,
    clock: Clock | None = None,
) -> FastAPI:
    """Start a separate application without bootstrapping accounts, grants or signing keys."""
    try:
        current = settings or Settings()
        config = DecisionConfig.model_validate(
            _parse(Path(os.environ["HURON_DECISION_FILE"]).read_bytes())
        )
        secret = os.environ["HURON_DECISION_SECRET"]
        _validate(current, config, secret)
    except Exception:
        raise ValueError("Check the private decision service configuration.") from None

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        async with AsyncExitStack() as stack:
            client = (
                http
                if http is not None
                else await stack.enter_async_context(httpx.AsyncClient(trust_env=False))
            )
            uow = store or await _connect(stack, current)
            app.state.service = _Service(current, config, client, uow, clock or SystemClock())
            yield

    app = FastAPI(lifespan=lifespan, openapi_url=None, redirect_slashes=False)

    @app.post("/private/v1/decisions")
    async def decide(request: Request) -> JSONResponse:
        """Authenticate the service independently of the original caller's signed evidence."""
        if not _authenticated(request, secret):
            return _response(401)
        try:
            body = await _read(request)
        except (ValueError, RecursionError):
            return _response(400)
        service: _Service = request.app.state.service
        return await service.decide(body, request.headers["x-huron-evidence"])

    return app


def _validate(settings: Settings, config: DecisionConfig, secret: str) -> None:
    if not re.fullmatch(r"[a-f0-9]{64}", secret):
        raise ValueError
    if settings.authorization_mode != "oidc_groups" or not settings.polaris_enabled:
        raise ValueError
    if settings.instance_id != config.instance_id or settings.token_ttl_seconds <= 0:
        raise ValueError
    clients = {settings.company_audience, *settings.company_client_ids}
    if clients.intersection((config.audience, *config.client_ids)):
        raise ValueError
    issuer = urlsplit(settings.company_issuer)
    if not _secure(issuer.scheme, issuer.hostname):
        raise ValueError


async def _connect(stack: AsyncExitStack, settings: Settings) -> PostgresStore:
    uri = urlsplit(settings.database_url)
    if (
        settings.store != "postgres"
        or uri.scheme not in {"postgres", "postgresql"}
        or not uri.path.strip("/")
    ):
        raise ValueError("Set the decision database URL.")
    database = PostgresStore(
        settings.database_url,
        pool_size=settings.pool_size,
        pool_min_size=settings.pool_min_size,
        pool_acquire_timeout_seconds=settings.pool_acquire_timeout_seconds,
        statement_cache_size=settings.statement_cache_size,
    )
    stack.push_async_callback(database.close)
    try:
        await database.connect()
    except Exception:
        raise RuntimeError("The decision database is unavailable.") from None
    return database


def _secure(scheme: str, host: str | None) -> bool:
    return scheme == "https" or (scheme == "http" and host in {"localhost", "127.0.0.1", "::1"})


def _authenticated(request: Request, secret: str) -> bool:
    if not _secure(request.url.scheme, request.client.host if request.client else None):
        return False
    credentials = request.headers.getlist("authorization")
    evidence = request.headers.getlist("x-huron-evidence")
    return (
        len(credentials) == 1
        and hmac.compare_digest(credentials[0].encode(), f"Bearer {secret}".encode())
        and len(evidence) == 1
        and 0 < len(evidence[0]) <= 65536
    )


async def _read(request: Request) -> DecisionRequest:
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise ValueError
    raw = bytearray()
    async for data in request.stream():
        if len(raw) + len(data) > 32768:
            raise ValueError
        raw.extend(data)
    return DecisionRequest.model_validate(_parse(raw))


def _parse(raw: bytes | bytearray) -> object:
    def unique(items: list[tuple[str, object]]) -> dict[str, object]:
        result = dict(items)
        if len(result) != len(items):
            raise ValueError("Repeated field.")
        return result

    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique)


def _response(
    status: int,
    body: DecisionRequest | None = None,
    actor: Actor | None = None,
    scope: str | None = None,
    allowed: bool = False,
) -> JSONResponse:
    record = {
        "timestamp": datetime.now(UTC).isoformat(),
        "event": "native.decision",
        "request_id": body.request_id if body else None,
        "action": body.action if body else None,
        "mode": body.mode if body else None,
        "scope": scope,
        "actor_id": str(actor.user_id) if actor else None,
        "status": status,
        "allow": allowed,
    }
    # Never pass request data, driver exceptions or token errors to an access logger.
    print(json.dumps(record), file=sys.stderr, flush=True)
    answer = (
        {"request_id": body.request_id, "allow": allowed}
        if body and status == 200
        else {"allow": False}
    )
    return JSONResponse(answer, status_code=status, headers={"Cache-Control": "no-store"})


class _Service:
    def __init__(
        self,
        settings: Settings,
        config: DecisionConfig,
        http: httpx.AsyncClient,
        store: UnitOfWork,
        clock: Clock,
    ) -> None:
        self._verifier = CompanyTokenVerifier(
            http,
            settings.company_issuer,
            config.audience,
            clock,
            settings.groups_pointer,
            config.client_ids,
            max_group_age=settings.token_ttl_seconds,
        )
        self._policy = settings.policy
        self._config = config
        policy = LakeSettings(
            platform_admin_group=settings.platform_admin_group,
            organizations=settings.declarations,
            authorization_mode=settings.authorization_mode,
            policy=settings.policy,
            authorization_revision=settings.authorization_revision,
            polaris_enabled=settings.polaris_enabled,
        )
        self._auth = NativeAuthorization(store, clock, policy)

    async def decide(self, body: DecisionRequest, token: str) -> JSONResponse:
        actor = None
        approved = self._config.approved(body)
        scope = approved.fingerprint if approved else None
        try:
            identity = await self._verifier.verify(token)
            actor = Actor(
                identity.subject,
                identity.display_name,
                identity.groups,
                identity.user_id,
                "oidc_groups",
                self._policy,
                identity.evidence_expiry,
            )
            allowed = (
                identity.subject == body.subject
                and approved is not None
                and await self._auth.allows(actor, approved, body.mode)
            )
        except TokenInvalid:
            allowed = False
        except Exception:
            return _response(503, body, actor, scope)
        return _response(200, body, actor, scope, allowed)
