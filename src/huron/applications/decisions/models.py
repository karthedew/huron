"""The Polaris decision wire format and deployment-specific operator approvals."""

from __future__ import annotations

import re
from itertools import pairwise
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from huron.core.lake.native.authorization import ApprovedNamespace
from huron.core.lake.provision.models import valid_native_name

__all__ = ["Approval", "DecisionConfig", "DecisionRequest", "Registration"]

_Label = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")]
_Client = Annotated[str, Field(pattern=r"^\S{1,255}$")]


class Registration(BaseModel):
    """Evidence of one resolved native object, with identifiers kept as strings."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)
    realm: _Label
    catalog: str
    namespace: tuple[str, ...] = Field(min_length=1, max_length=16)
    format: Literal["icechunk", "iceberg"]
    name: str
    registration_id: str = Field(pattern=r"^[1-9][0-9]{0,18}$")
    location: str = Field(max_length=2048)
    table_uuid: str | None

    @property
    def address(self) -> tuple[str, str, tuple[str, ...], str, str]:
        """The ordered address a replacement could reuse."""
        return self.realm, self.catalog, self.namespace, self.format, self.name

    @model_validator(mode="after")
    def _validate(self) -> Registration:
        if not all(valid_native_name(part) for part in (self.catalog, *self.namespace, self.name)):
            raise ValueError("Use exact native components.")
        if int(self.registration_id) >= 2**63:
            raise ValueError("Use the original Polaris entity ID.")
        if self.format == "iceberg":
            _check_uuid(self.table_uuid)
        elif self.table_uuid is not None:
            raise ValueError("Omit the Iceberg identity for Icechunk.")
        _check_prefix(self.location)
        return self


class DecisionRequest(Registration):
    """An authenticated service's observation and the action to authorize."""

    request_id: str
    subject: str = Field(min_length=1, max_length=255)
    action: Literal["issue", "renew", "deliver", "commit"]
    mode: Literal["read", "write"]

    @model_validator(mode="after")
    def _operation(self) -> DecisionRequest:
        _check_uuid(self.request_id)
        if not self.subject.isprintable() or not self.subject.strip():
            raise ValueError("Supply a valid subject.")
        if self.action == "commit" and (self.format, self.mode) != ("iceberg", "write"):
            raise ValueError("A commit requires an Iceberg write.")
        return self


class Approval(Registration):
    """An independently approved native identity, exclusive prefix and binding tag."""

    binding_fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")

    def matches(self, request: DecisionRequest) -> bool:
        """Require all identity evidence, even after a same-name replacement."""
        return (
            self.address == request.address
            and self.registration_id == request.registration_id
            and self.location == request.location
            and self.table_uuid == request.table_uuid
        )


class DecisionConfig(BaseModel):
    """The only deployment this process trusts and its reviewed registrations."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)
    instance_id: UUID
    deployment: _Label
    audience: _Client
    client_ids: tuple[_Client, ...] = Field(min_length=1)
    registrations: tuple[Approval, ...] = Field(min_length=1, max_length=100)

    def approved(self, request: DecisionRequest) -> ApprovedNamespace | None:
        """Resolve an exact match to one previously approved namespace."""
        for pin in self.registrations:
            if pin.matches(request):
                return ApprovedNamespace(
                    self.deployment, pin.realm, pin.catalog, pin.namespace, pin.binding_fingerprint
                )
        return None

    @model_validator(mode="after")
    def _exclusive(self) -> DecisionConfig:
        count = len(self.registrations)
        if len({r.address for r in self.registrations}) != count:
            raise ValueError("Approve one original registration at each address.")
        if len({(r.realm, r.registration_id) for r in self.registrations}) != count:
            raise ValueError("Use a distinct Polaris identity for each registration.")
        prefixes = sorted(r.location.removesuffix("/") + "/" for r in self.registrations)
        if any(child.startswith(parent) for parent, child in pairwise(prefixes)):
            raise ValueError("A registration needs its own exclusive prefix.")
        return self


def _check_uuid(value: str | None) -> None:
    if not value or str(parsed := UUID(value)) != value or not parsed.int:
        raise ValueError("Supply a canonical UUID.")


def _check_prefix(location: str) -> None:
    prefix = location.removesuffix("/")
    if not re.fullmatch(r"s3://[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]/[a-zA-Z0-9/_.~-]+", prefix):
        raise ValueError("Use an absolute S3 prefix.")
    if {"", ".", ".."} & set(prefix.split("/")[3:]):
        raise ValueError("Use complete components in each prefix.")
