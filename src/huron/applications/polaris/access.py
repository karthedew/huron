"""Issue short-lived S3 credentials only inside a trusted, isolated tool process."""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal
from urllib.parse import quote
from uuid import UUID

from huron.applications.polaris.transport import PolarisSession
from huron.core.lake.provision.models import valid_native_name
from huron.pkg.clock import SystemClock
from huron.pkg.errors import Forbidden, Unavailable

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Mapping

    import httpx

    from huron.core.lake.bindings.models import NativeTarget
    from huron.pkg.clock import Clock

__all__ = ["S3Lease", "ToolAccess"]

_DENIED = "Polaris did not authorize this registration"
_UNAVAILABLE = "Polaris did not supply usable storage credentials"
_REFRESH = "client.refresh-credentials-endpoint"
type _Kind = Literal["icechunk", "iceberg"]
type _Mode = Literal["read", "read-write"]


@dataclass(frozen=True, slots=True, repr=False)
class S3Lease:
    """Temporary storage keys for one prefix. Never serialize them into metadata or logs."""

    access_key_id: str
    secret_access_key: str
    session_token: str
    expires_at_ms: int
    prefix: str
    _session: object


class ToolAccess:
    """One approved identity, registration and non-reassignable principal role."""

    def __init__(
        self,
        client: httpx.AsyncClient,
        endpoint: str,
        client_id: str,
        client_secret: str,
        role: str,
        *,
        target: NativeTarget,
        kind: _Kind,
        name: str,
        mode: _Mode,
        location: str,
        max_lifetime_seconds: int,
        authorize: Callable[[], Awaitable[None]],
        exclusive_registration: bool,
        table_uuid: UUID | None = None,
        clock: Clock | None = None,
    ) -> None:
        if exclusive_registration is not True:
            raise ValueError("require an exclusive Polaris role for this registration")
        if type(max_lifetime_seconds) is not int or max_lifetime_seconds <= 0:
            raise ValueError("supply a positive credential lifetime")
        _check_scope(kind, mode, table_uuid)
        self._path = _resource(target, kind, name)
        self._name = name
        self._realm = target.realm
        self._kind = kind
        self._prefix = _prefix(location, kind)
        self._table_uuid = str(table_uuid)
        self._params = {"access-mode": mode} if kind == "icechunk" else {}
        suffix = "?access-mode=" + mode if self._params else ""
        self._refresh = self._path[1:] + "/credentials" + suffix
        self._lifetime_ms = max_lifetime_seconds * 1000
        self._authorize = authorize
        self._clock = clock or SystemClock()
        self._session = object()
        self._transport = _ToolSession(client, endpoint, client_id, client_secret, role)

    async def issue(self) -> S3Lease:
        """Verify the live registration before vending with this tool's identity."""
        return await self._obtain(renew=False)

    async def renew(self, lease: S3Lease) -> S3Lease:
        """Use only the original session, registration and approved refresh path."""
        if lease._session is not self._session or lease.expires_at_ms <= self._now():
            raise Forbidden(_DENIED)
        return await self._obtain(renew=True)

    async def _obtain(self, *, renew: bool) -> S3Lease:
        try:
            async with asyncio.timeout(15):
                await self._authorize()
                try:
                    document = await self._load(renew)
                finally:
                    await self._authorize()
        except TimeoutError:
            raise Unavailable(_UNAVAILABLE) from None
        config = _credentials(document, self._kind, self._prefix, self._refresh, renew)
        expires = config.get("s3.session-token-expires-at-ms")
        if not isinstance(expires, str) or not re.fullmatch(r"[1-9][0-9]{0,18}", expires):
            raise Unavailable(_UNAVAILABLE)
        if not 0 < int(expires) - self._now() <= self._lifetime_ms:
            raise Unavailable(_UNAVAILABLE)
        return S3Lease(
            _secret(config, "s3.access-key-id"),
            _secret(config, "s3.secret-access-key"),
            _secret(config, "s3.session-token"),
            int(expires),
            self._prefix,
            self._session,
        )

    async def _load(self, renew: bool) -> dict[str, object]:
        self._verify(_body(await self._transport.request(self._realm, self._path)))
        if renew:
            # The credentials response carries no registration evidence of its own.
            result = await self._transport.request(
                self._realm, self._path + "/credentials", params=self._params
            )
            document = _body(result)
            self._verify(_body(await self._transport.request(self._realm, self._path)))
        else:
            document = await self._transport.issue(self._realm, self._path, self._params)
            self._verify(document)
        return document

    def _verify(self, document: dict[str, object]) -> None:
        if self._kind == "icechunk":
            registration = document.get("repository")
            if not isinstance(registration, dict) or registration.get("name") != self._name:
                raise Forbidden(_DENIED)
        else:
            registration = document.get("metadata")
            if (
                not isinstance(registration, dict)
                or registration.get("table-uuid") != self._table_uuid
            ):
                raise Forbidden(_DENIED)
            _locations(registration.get("properties", {}), self._prefix)
        if registration.get("location") != self._prefix:
            raise Forbidden(_DENIED)

    def _now(self) -> int:
        return int(self._clock.now().timestamp() * 1000)


class _ToolSession(PolarisSession):
    """Only the tool client requests delegation. OAuth and renewal omit the header."""

    async def issue(self, realm: str, path: str, params: Mapping[str, str]) -> dict[str, object]:
        """Request a scoped lease from the native detail endpoint."""
        header = (
            "Polaris-Icechunk-Repository-Access-Delegation"
            if params
            else "X-Iceberg-Access-Delegation"
        )
        return _body(await self._exchange(realm, path, params=params, delegation_header=header))


def _check_scope(kind: _Kind, mode: _Mode, table_uuid: UUID | None) -> None:
    if kind not in {"icechunk", "iceberg"} or mode not in {"read", "read-write"}:
        raise ValueError("select a supported format and access mode")
    if kind == "iceberg" and (not isinstance(table_uuid, UUID) or not table_uuid.int):
        raise ValueError("pin the original Iceberg table UUID")
    if kind == "icechunk" and table_uuid is not None:
        raise ValueError("omit the table UUID for Icechunk")


def _resource(target: NativeTarget, kind: _Kind, name: str) -> str:
    parts = (target.catalog, *target.namespace, name)
    if not target.namespace or not all(valid_native_name(part) for part in parts):
        raise ValueError("select one native registration in a linked namespace")
    catalog = quote(target.catalog, safe="")
    namespace = "%1F".join(quote(level, safe="") for level in target.namespace)
    base = f"/v1/{catalog}/namespaces/{namespace}"
    key = quote(name, safe="")
    if kind == "icechunk":
        return f"/polaris{base}/icechunk-repositories/{key}"
    return f"{base}/tables/{key}"


def _prefix(location: str, kind: _Kind) -> str:
    base = location.removesuffix("/")
    if len(base) > 2048 or not re.fullmatch(r"s3://[\w.-]+/[^*?#\\%$\s]+", base):
        raise ValueError("supply one absolute S3 prefix without wildcards or credentials")
    if not base.isprintable() or {"", ".", ".."} & set(base.split("/")[3:]):
        raise ValueError("use a complete S3 prefix without relative components")
    return base + "/" if kind == "icechunk" else base


def _body(response: tuple[int, dict[str, object]]) -> dict[str, object]:
    status, document = response
    if status in {403, 404}:
        raise Forbidden(_DENIED)
    if status != 200:
        raise Unavailable(_UNAVAILABLE)
    return document


def _locations(properties: object, prefix: str) -> None:
    # The native service may include additional write locations in the same grant.
    if not isinstance(properties, dict):
        raise Unavailable(_UNAVAILABLE)
    for key in ("write.data.path", "write.metadata.path"):
        if key not in properties:
            continue
        location = properties[key]
        if not isinstance(location, str) or not location.startswith(prefix + "/"):
            raise Forbidden(_DENIED)
        try:
            _prefix(location, "iceberg")
        except ValueError:
            raise Forbidden(_DENIED) from None


def _credentials(
    document: dict[str, object], kind: _Kind, prefix: str, refresh: str, renew: bool
) -> dict[str, object]:
    key = "storage-credentials" if kind == "iceberg" else "storage-access-configs"
    grants = document.get(key)
    if not isinstance(grants, list) or len(grants) != 1 or not isinstance(grants[0], dict):
        raise Unavailable(_UNAVAILABLE)
    grant = grants[0]
    if grant.get("prefix") != prefix:
        raise Forbidden(_DENIED)
    config = grant.get("config")
    if not isinstance(config, dict):
        raise Unavailable(_UNAVAILABLE)
    if kind == "icechunk":
        _check_refresh(config, refresh)
    elif not renew:
        _check_refresh(document.get("config"), refresh)
    return config


def _check_refresh(source: object, refresh: str) -> None:
    if not isinstance(source, dict) or source.get(_REFRESH) != refresh:
        raise Unavailable(_UNAVAILABLE)


def _secret(config: dict[str, object], key: str) -> str:
    value = config.get(key)
    if not isinstance(value, str) or not re.fullmatch(r"[!-~]{1,16384}", value):
        raise Unavailable(_UNAVAILABLE)
    return value
