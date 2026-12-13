"""Token exchange and identity bodies."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

__all__ = ["ExchangeIn", "ExchangeOut", "RoleOut", "WhoAmI"]


class ExchangeIn(BaseModel):
    """A company ID token to exchange."""

    company_token: str = Field(min_length=1)


class ExchangeOut(BaseModel):
    """A bearer token and the identity it names."""

    huron_token: str
    token_type: str = "Bearer"
    expires_at: datetime
    subject: str
    name: str
    groups: list[str]


class RoleOut(BaseModel):
    """One role the caller holds."""

    scope: str
    scope_id: str | None
    role: str


class CapabilitiesOut(BaseModel):
    """Non-secret deployment features. Roles and resource policy still control each action."""

    modules: list[str]
    authorization_mode: str
    organizations_managed: bool
    group_assignments: bool
    user_assignments: bool
    collection_files: bool


class WhoAmI(BaseModel):
    """The caller, their groups and their effective roles."""

    subject: str
    user_id: uuid.UUID | None = None
    name: str
    groups: list[str]
    roles: list[RoleOut]
    authorization_mode: str = "directory"
    organizations_managed: bool = False
    raw_profiles: list[str] = []
