"""Verification of ID tokens issued by the institutional OIDC provider."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import httpx
import jwt

from huron.core.security.broker.tokens import TokenInvalid
from huron.pkg.errors import Unavailable

if TYPE_CHECKING:
    from huron.pkg.clock import Clock

__all__ = ["CompanyIdentity", "CompanyTokenVerifier"]

_ALGORITHMS = ["RS256", "ES256"]
_REFRESH_INTERVAL = timedelta(minutes=1)
_LEEWAY = timedelta(seconds=30)


@dataclass(frozen=True, slots=True)
class CompanyIdentity:
    """Who the company token says the user is."""

    subject: str
    username: str
    display_name: str
    issuer: str
    groups: frozenset[str] = frozenset()
    evidence_expiry: datetime | None = None

    @property
    def user_id(self) -> uuid.UUID:
        """A stable Huron account ID for this issuer and subject pair."""
        return uuid.uuid5(uuid.NAMESPACE_URL, json.dumps([self.issuer, self.subject]))


class CompanyTokenVerifier:
    """Verifies company ID tokens against the issuer's published keys.

    The discovery document and the JWKS are fetched on first use and cached; an unknown ``kid``
    refreshes the JWKS at most once a minute. Only signing keys are kept: encryption keys and
    entries that cannot be loaded are ignored.
    """

    def __init__(
        self,
        http: httpx.AsyncClient,
        issuer: str,
        audience: str,
        clock: Clock,
        groups_pointer: str | None = None,
        client_ids: tuple[str, ...] = (),
        *,
        max_group_age: int = 900,
    ) -> None:
        self._http = http
        self._issuer = issuer
        self._groups_pointer = groups_pointer
        self._audience = audience
        self._client_ids = client_ids
        self._max_group_age = min(900, max_group_age)
        self._clock = clock
        self._jwks_uri: str | None = None
        self._keys: dict[str, Any] = {}
        self._fetched_at: datetime | None = None

    async def verify(self, token: str) -> CompanyIdentity:
        """Return the identity in a valid company token; raises ``TokenInvalid`` otherwise."""
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as error:
            raise TokenInvalid("the company token is not a JWT") from error
        if header.get("alg") not in _ALGORITHMS:
            raise TokenInvalid("the company token uses an unsupported algorithm")
        key = await self._key(str(header.get("kid", "")))
        try:
            payload = jwt.decode(
                token,
                key,
                algorithms=_ALGORITHMS,
                audience=self._audience,
                issuer=self._issuer,
                options={"verify_exp": False, "verify_iat": False, "require": ["sub", "exp"]},
            )
        except jwt.PyJWTError as error:
            raise TokenInvalid(f"the service rejected the company token: {error}") from error
        _check_audience(payload, self._client_ids)
        if type(payload["exp"]) is not int or payload["exp"] < 0 or payload["exp"] >= 253402300800:
            raise TokenInvalid("the company token has an invalid expiry")
        if datetime.fromtimestamp(payload["exp"], UTC) + _LEEWAY <= self._clock.now():
            raise TokenInvalid("the company token expired")
        return _identity(payload, self._groups_pointer, self._clock.now(), self._max_group_age)

    async def _key(self, kid: str) -> Any:
        if kid not in self._keys and self._may_refresh():
            await self._refresh()
        if kid not in self._keys:
            raise TokenInvalid("an unknown key signed the company token")
        return self._keys[kid]

    def _may_refresh(self) -> bool:
        return self._fetched_at is None or self._clock.now() - self._fetched_at >= _REFRESH_INTERVAL

    async def _refresh(self) -> None:
        if self._jwks_uri is None:
            discovery = await self._get_json(
                f"{self._issuer.rstrip('/')}/.well-known/openid-configuration"
            )
            self._jwks_uri = str(discovery["jwks_uri"])
        jwks = await self._get_json(self._jwks_uri)
        self._keys = _signing_keys(jwks)
        self._fetched_at = self._clock.now()

    async def _get_json(self, url: str) -> dict[str, Any]:
        try:
            response = await self._http.get(url)
            response.raise_for_status()
            document: dict[str, Any] = response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise Unavailable(
                "the company identity provider is unreachable", {"url": url}
            ) from error
        return document


def _signing_keys(jwks: dict[str, Any]) -> dict[str, Any]:
    # Providers such as Keycloak also publish encryption keys (``use: enc``, ``alg: RSA-OAEP``),
    # which PyJWT cannot load as verification keys; skip those and anything else unusable.
    keys: dict[str, Any] = {}
    for entry in jwks.get("keys", []):
        if "kid" not in entry or entry.get("use", "sig") != "sig":
            continue
        try:
            keys[str(entry["kid"])] = jwt.PyJWK(entry).key
        except jwt.PyJWTError:
            continue
    return keys


def _check_audience(payload: dict[str, Any], clients: tuple[str, ...]) -> None:
    audience = payload["aud"]
    recipients = audience if isinstance(audience, list) else [audience]
    client = payload.get("azp", recipients[0] if len(recipients) == 1 else None)
    if not client or client not in recipients or (clients and client not in clients):
        raise TokenInvalid("the company token has a different authorized party")


def _identity(
    payload: dict[str, Any], pointer: str | None, now: datetime, max_group_age: int
) -> CompanyIdentity:
    subject = str(payload["sub"])
    username = str(payload.get("preferred_username") or subject)
    name = str(payload.get("name") or username)
    if pointer is None:
        return CompanyIdentity(subject, username, name, payload["iss"])
    groups = _claim_groups(payload, pointer)
    issued = payload.get("iat")
    if type(issued) is not int or issued > now.timestamp() + 30:
        raise TokenInvalid("the group evidence needs a valid issue time")
    deadline = min(issued + max_group_age, payload["exp"])
    if deadline <= now.timestamp():
        raise TokenInvalid("the group evidence expired")
    return CompanyIdentity(
        subject, username, name, payload["iss"], groups, datetime.fromtimestamp(deadline, UTC)
    )


def _claim_groups(payload: dict[str, Any], pointer: str) -> frozenset[str]:
    value: Any = payload
    for token in pointer.split("/")[1:]:
        key = token.replace("~1", "/").replace("~0", "~")
        value = _pointer_child(value, key)
    if not isinstance(value, list) or len(value) > 512:
        raise TokenInvalid("the group claim must contain at most 512 groups")
    if not all(
        isinstance(group, str) and group.strip() and len(group) <= 255 and "\x00" not in group
        for group in value
    ):
        raise TokenInvalid("the group claim contains an invalid group")
    return frozenset(value)


def _pointer_child(value: Any, key: str) -> Any:
    if isinstance(value, dict):
        return value.get(key)
    if isinstance(value, list) and key.isascii() and key.isdigit() and len(key) < 8:
        index = int(key)
        if str(index) == key and index < len(value):
            return value[index]
    return None
