"""Bounded exchanges with one Polaris service using one principal role."""

from __future__ import annotations

import asyncio
import json
import re
from time import monotonic
from typing import TYPE_CHECKING, Never
from urllib.parse import urlsplit

import httpx

from huron.pkg.errors import Unavailable

if TYPE_CHECKING:
    from collections.abc import Mapping

__all__ = ["PolarisSession", "validate_reader"]

_OAUTH_BYTES = 64 * 1024
_METADATA_BYTES = 1024 * 1024
_UNAVAILABLE = "Polaris is unavailable"


def validate_reader(endpoint: str, role: str) -> None:
    """Reject insecure or ambiguous origins and scopes that can select other roles."""
    origin = urlsplit(endpoint)
    loopback = origin.hostname in {"localhost", "127.0.0.1", "::1"}
    if origin.scheme != "https" and not (loopback and origin.scheme == "http"):
        raise ValueError("use HTTPS for Polaris outside loopback")
    if not origin.hostname or origin.port == 0 or origin.path not in {"", "/"}:
        raise ValueError("supply the Polaris origin without a path")
    if re.search(r"[@?#\\\s\x00-\x1f\x7f]", endpoint):
        raise ValueError("omit credentials, query parameters and fragments from the Polaris origin")
    if not re.fullmatch(r"[a-zA-Z0-9._-]{1,128}", role) or role.upper() == "ALL":
        raise ValueError("select one Polaris principal role")


class PolarisSession:
    """Use the injected connection pool and keep one short-lived bearer for a single realm."""

    def __init__(
        self,
        client: httpx.AsyncClient,
        endpoint: str,
        client_id: str,
        client_secret: str,
        role: str,
    ) -> None:
        validate_reader(endpoint, role)
        if not client_id.strip() or not client_secret.strip():
            raise ValueError("supply both Polaris client credentials")
        self._client = client
        self._base = endpoint.removesuffix("/") + "/api/catalog"
        self._form = {
            "client_id": client_id,
            "client_secret": client_secret,
            "grant_type": "client_credentials",
            "scope": "PRINCIPAL_ROLE:" + role,
        }
        self._lock = asyncio.Lock()
        self._realm = ""
        self._bearer = ""
        self._expires = 0.0

    async def request(
        self,
        realm: str,
        path: str,
        *,
        params: Mapping[str, str] | None = None,
        body: Mapping[str, object] | None = None,
    ) -> tuple[int, dict[str, object]]:
        """GET a catalog resource or POST one JSON document. Discard all error bodies."""
        return await self._exchange(realm, path, params=params, body=body)

    async def _exchange(
        self,
        realm: str,
        path: str,
        *,
        params: Mapping[str, str] | None = None,
        body: Mapping[str, object] | None = None,
        delegation_header: str | None = None,
    ) -> tuple[int, dict[str, object]]:
        if not path.startswith(("/v1/", "/polaris/v1/")) or "/../" in path + "/":
            raise ValueError("supply a relative Polaris catalog path")
        headers = {"Polaris-Realm": realm, "Accept-Encoding": "identity"}
        try:
            async with asyncio.timeout(5):
                bearer = await self._authorize(headers)
                if delegation_header:
                    headers[delegation_header] = "vended-credentials"
                request = httpx.Request(
                    "GET" if body is None else "POST",
                    self._base + path,
                    headers={**headers, "Authorization": "Bearer " + bearer},
                    params=params,
                    json=body,
                )
                status, result = await self._send(request, _METADATA_BYTES)
                if status == 401 and self._bearer == bearer:
                    self._expires = 0.0
                return status, result
        except (OSError, httpx.HTTPError, httpx.InvalidURL, ValueError, RecursionError):
            raise Unavailable(_UNAVAILABLE) from None

    async def _authorize(self, headers: dict[str, str]) -> str:
        async with self._lock:
            now = monotonic()
            realm = headers["Polaris-Realm"]
            if self._realm == realm and now < self._expires:
                return self._bearer
            request = httpx.Request(
                "POST", self._base + "/v1/oauth/tokens", headers=headers, data=self._form
            )
            status, response = await self._send(request, _OAUTH_BYTES)
            token = response.get("access_token")
            lifetime = response.get("expires_in")
            if status != 200 or str(response.get("token_type")).lower() != "bearer":
                raise Unavailable(_UNAVAILABLE)
            if not isinstance(token, str) or not re.fullmatch(
                r"[-a-zA-Z0-9._~+/]{1,8192}={0,2}", token
            ):
                raise Unavailable(_UNAVAILABLE)
            if type(lifetime) is not int or lifetime <= 0:
                raise Unavailable(_UNAVAILABLE)
            self._expires = now + min(lifetime - 5, 60)
            self._realm = realm
            self._bearer = token
            return token

    async def _send(self, request: httpx.Request, limit: int) -> tuple[int, dict[str, object]]:
        # A fresh Request has no caller cookies, delegation flags or default authentication.
        response = await self._client.send(request, auth=None, follow_redirects=False, stream=True)
        try:
            if response.status_code != 200:
                return response.status_code, {}
            if response.headers.get("content-encoding", "identity").lower() != "identity":
                raise Unavailable(_UNAVAILABLE)
            data = bytearray()
            async for chunk in response.aiter_bytes():
                if len(data) + len(chunk) > limit:
                    raise Unavailable(_UNAVAILABLE)
                data.extend(chunk)
            result = json.loads(data.decode(), object_pairs_hook=_unique, parse_constant=_reject)
            if not isinstance(result, dict):
                raise Unavailable(_UNAVAILABLE)
            return 200, result
        finally:
            await response.aclose()


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise Unavailable(_UNAVAILABLE)
    return result


def _reject(value: str) -> Never:
    raise Unavailable(_UNAVAILABLE)
