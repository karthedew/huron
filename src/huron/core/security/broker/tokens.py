"""Huron-signed JWTs: claims, issuer and verifier."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import jwt

from huron.pkg.errors import HuronError, register

if TYPE_CHECKING:
    from collections.abc import Iterable

    from huron.core.security.broker.keys import KeyRing
    from huron.pkg.clock import Clock

__all__ = ["HuronClaims", "TokenInvalid", "TokenIssuer", "TokenVerifier"]

TOKEN_INVALID = register("TOKEN_INVALID", 401, "Token invalid")

_REQUIRED = ("sub", "name", "groups", "iss", "aud", "iat", "exp", "jti")


class TokenInvalid(HuronError):
    """A token that is not a valid, current Huron token."""

    error_code = TOKEN_INVALID


@dataclass(frozen=True, slots=True)
class HuronClaims:
    """The claims of a Huron token."""

    sub: str
    name: str
    groups: tuple[str, ...]
    iss: str
    aud: str
    iat: datetime
    exp: datetime
    jti: str
    user_id: uuid.UUID | None = None
    policy: str | None = None

    def as_payload(self) -> dict[str, Any]:
        """Render as a JWT payload."""
        return {
            **({"policy": self.policy} if self.policy else {}),
            "sub": self.sub,
            "name": self.name,
            "groups": list(self.groups),
            "iss": self.iss,
            "aud": self.aud,
            "iat": int(self.iat.timestamp()),
            "exp": int(self.exp.timestamp()),
            "jti": self.jti,
            **({"user_id": str(self.user_id)} if self.user_id is not None else {}),
        }


class TokenIssuer:
    """Signs Huron tokens with the current key of a key ring."""

    def __init__(
        self,
        ring: KeyRing,
        clock: Clock,
        issuer: str,
        audience: str,
        ttl: timedelta,
        policy: str | None = None,
    ) -> None:
        self._ring = ring
        self._clock = clock
        self._issuer = issuer
        self._audience = audience
        self._policy = policy
        self._ttl = ttl

    def issue(
        self,
        subject: str,
        name: str,
        groups: Iterable[str],
        user_id: uuid.UUID | None = None,
        *,
        until: datetime | None = None,
    ) -> tuple[str, HuronClaims]:
        """Return a signed token and its claims."""
        now = self._clock.now().replace(microsecond=0)
        claims = HuronClaims(
            sub=subject,
            name=name,
            groups=tuple(sorted(set(groups))),
            iss=self._issuer,
            aud=self._audience,
            iat=now,
            exp=now + self._ttl if until is None else min(now + self._ttl, until),
            policy=self._policy,
            jti=str(uuid.uuid4()),
            user_id=user_id,
        )
        key = self._ring.current
        token = jwt.encode(
            claims.as_payload(), key.private_pem, algorithm="ES256", headers={"kid": key.kid}
        )
        return token, claims


class TokenVerifier:
    """Verifies Huron tokens against the key ring and the configured issuer and audience."""

    def __init__(
        self, ring: KeyRing, issuer: str, audience: str, clock: Clock, policy: str | None = None
    ) -> None:
        self._ring = ring
        self._issuer = issuer
        self._audience = audience
        self._policy = policy
        self._clock = clock

    def verify(self, token: str) -> HuronClaims:
        """Return the claims of a valid token; raises :class:`TokenInvalid` otherwise."""
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as error:
            raise TokenInvalid("the token is not a JWT") from error
        if header.get("alg") != "ES256":
            raise TokenInvalid("the token algorithm is not ES256")
        key = self._ring.find(str(header.get("kid", "")))
        if key is None:
            raise TokenInvalid("an unknown key signed the token")
        try:
            payload = jwt.decode(
                token,
                jwt.PyJWK(key.public_jwk).key,
                algorithms=["ES256"],
                audience=self._audience,
                issuer=self._issuer,
                options={"verify_exp": False, "verify_iat": False, "require": list(_REQUIRED)},
            )
        except jwt.PyJWTError as error:
            raise TokenInvalid(f"the service rejected the token: {error}") from error
        return self._claims(payload)

    def _claims(self, payload: dict[str, Any]) -> HuronClaims:
        if payload.get("policy") != self._policy:
            raise TokenInvalid("the authorization settings changed. Sign in again")
        expires = datetime.fromtimestamp(payload["exp"], UTC)
        if expires <= self._clock.now():
            raise TokenInvalid("the token expired")
        groups = payload["groups"]
        if not isinstance(groups, list) or not all(isinstance(g, str) for g in groups):
            raise TokenInvalid("the groups claim of the token is not a list of strings")
        return HuronClaims(
            sub=str(payload["sub"]),
            name=str(payload["name"]),
            groups=tuple(groups),
            iss=str(payload["iss"]),
            aud=str(payload["aud"]),
            iat=datetime.fromtimestamp(payload["iat"], UTC),
            exp=expires,
            jti=str(payload["jti"]),
            user_id=_user_id(payload),
            policy=self._policy,
        )


def _user_id(payload: dict[str, Any]) -> uuid.UUID | None:
    if "user_id" not in payload:
        return None
    try:
        return uuid.UUID(str(payload["user_id"]))
    except ValueError as error:
        raise TokenInvalid("the account ID of the token is invalid") from error
