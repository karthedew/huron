"""Operator approval for each metadata reader, independent of catalog writes."""

from __future__ import annotations

import os
from dataclasses import replace
from uuid import UUID

import httpx
from pydantic import BaseModel, ConfigDict, Field, model_validator

from huron.applications.polaris import PolarisReader, validate_reader
from huron.core.lake.bindings.models import NativeTarget
from huron.core.lake.native import Reader, Registration
from huron.pkg.errors import Invalid

__all__ = ["NamespaceApproval", "ReaderSettings"]


class NamespaceApproval(BaseModel):
    """Exact object grants within one independently approved namespace."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    namespace_id: UUID
    namespace: tuple[str, ...] = Field(min_length=1, max_length=16)
    identity: str
    detail_role: str | None = None
    icechunk: tuple[str, ...] = Field(default=(), max_length=100)
    iceberg: dict[str, UUID] = Field(default_factory=dict, max_length=100)

    def registration(self, root: NativeTarget) -> Registration:
        """Pin the parent, name, namespace identity and Iceberg table UUIDs."""
        child = replace(root, namespace=self.namespace, identity=self.identity)
        return Registration(
            self.namespace_id,
            child,
            self.icechunk,
            tuple((name, str(uid)) for name, uid in self.iceberg.items()),
        )


class ReaderSettings(BaseModel):
    """A catalog-specific principal with only immutable, individually reviewed grants."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    catalog_id: UUID
    deployment: str
    realm: str
    catalog: str
    identity: str
    endpoint: str
    role: str
    client_id: str = Field(pattern=r"^\S+$")
    client_secret_env: str = Field(pattern=r"^HURON_POLARIS_READER_[A-Z0-9_]+$")
    namespaces: tuple[NamespaceApproval, ...] = Field(max_length=32)

    def reader(self, client: httpx.AsyncClient) -> Reader | None:
        """Leave this catalog unavailable if the operator withheld the credential."""
        secret = os.getenv(self.client_secret_env, "").strip()
        if not secret:
            return None
        connection = PolarisReader(client, self.endpoint, self.client_id, secret, self.role)
        root = self._root()
        approved = []
        for ns in self.namespaces:
            registration = ns.registration(root)
            if ns.detail_role:
                verifier = PolarisReader(
                    client, self.endpoint, self.client_id, secret, ns.detail_role
                )
                registration = replace(registration, verifier=verifier)
            approved.append(registration)
        return Reader(self.catalog_id, root, tuple(approved), connection)

    @property
    def roles(self) -> tuple[str, ...]:
        """Include each dedicated namespace verifier in the isolation check."""
        return (
            self.role,
            *(ns.detail_role for ns in self.namespaces if ns.detail_role is not None),
        )

    @model_validator(mode="after")
    def _validate(self) -> ReaderSettings:
        for role in self.roles:
            validate_reader(self.endpoint, role)
        if any(len(ns.namespace) > 1 and not ns.detail_role for ns in self.namespaces):
            raise ValueError("use a separate detail role for each nested namespace")
        for key in ("namespace", "namespace_id", "identity"):
            if len({getattr(ns, key) for ns in self.namespaces}) != len(self.namespaces):
                raise ValueError("use a different identity and path for each namespace")
        try:
            root = self._root()
            for ns in self.namespaces:
                ns.registration(root)
        except Invalid as exc:
            raise ValueError(exc.message) from exc
        return self

    def _root(self) -> NativeTarget:
        return NativeTarget(self.deployment, self.realm, self.catalog, (), self.identity)
