"""Local revisions and expected native identities. A claim alone proves no access."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal, Protocol

from huron.pkg.canonical import document_sha256
from huron.pkg.errors import Conflict, Invalid

if TYPE_CHECKING:
    import uuid

__all__ = ["Binding", "BindingStore", "NativeTarget"]


@dataclass(frozen=True, slots=True)
class NativeTarget:
    """One explicit address and the registration identity an administrator expects."""

    deployment: str
    realm: str
    catalog: str
    namespace: tuple[str, ...]
    identity: str

    def __post_init__(self) -> None:
        for label in (self.deployment, self.realm):
            if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}", label):
                raise Invalid("supply a deployment and a realm of at most 64 characters each")
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._:-]{0,127}", self.identity):
            raise Invalid("supply a native identity of at most 128 characters")
        names = (self.catalog, *self.namespace)
        if any(not name.strip() or not name.isprintable() for name in names):
            raise Invalid("supply a nonblank native name without control characters")
        if len(self.namespace) > 16 or sum(len(name.encode()) for name in names) > 1024:
            raise Invalid("use at most 16 namespace components and 1024 bytes of native names")

    def check_parent(self, parent: NativeTarget | None) -> None:
        """Require a direct child of the explicitly linked native parent."""
        if (
            parent is None
            or not self.namespace
            or self.deployment != parent.deployment
            or self.realm != parent.realm
            or self.catalog != parent.catalog
            or self.namespace[:-1] != parent.namespace
        ):
            raise Conflict("select a direct child of the linked parent")

    def as_dict(self) -> dict[str, Any]:
        """Keep components separate and preserve all digits of the identity."""
        return {
            "deployment": self.deployment,
            "realm": self.realm,
            "catalog": self.catalog,
            "namespace": list(self.namespace),
            "identity": self.identity,
        }


@dataclass(frozen=True, slots=True)
class Binding:
    """The current claim or the revision left after its removal."""

    catalog_id: uuid.UUID
    namespace_id: uuid.UUID | None
    revision: int = 0
    target: NativeTarget | None = None
    parent_revision: int | None = None

    @property
    def resource_id(self) -> uuid.UUID:
        """The local subject of the binding."""
        return self.namespace_id or self.catalog_id

    @property
    def state(self) -> Literal["unverified", "unlinked"]:
        """Local claims remain unverified until a trusted service proves continuity."""
        return "unlinked" if self.target is None else "unverified"

    def require_unlinked(self) -> None:
        """Prevent deletion or replacement while the claim remains active."""
        if self.target is not None:
            raise Conflict("remove the existing Polaris link first")

    def as_dict(self) -> dict[str, Any]:
        """Render the management view without credentials or service addresses."""
        return {
            "catalog_id": str(self.catalog_id),
            "namespace_id": str(self.namespace_id) if self.namespace_id else None,
            "revision": self.revision,
            "parent_revision": self.parent_revision,
            "state": self.state,
            "target": self.target.as_dict() if self.target else None,
        }

    def fingerprint(self) -> str:
        """Identify the resource, claim and current parent generation together."""
        return document_sha256(self.as_dict())


class BindingStore(Protocol):
    """Claims in one transaction. Callers serialize hierarchy writes on the catalog."""

    async def get(self, catalog_id: uuid.UUID, namespace_id: uuid.UUID | None = None) -> Binding:
        """Read the current local revision or return a new unlinked view."""
        ...

    async def resolve(
        self, deployment: str, realm: str, catalog: str, namespace: tuple[str, ...]
    ) -> Binding | None:
        """Return the single current claim for an exact native address, without its parent."""
        ...

    async def save(self, binding: Binding, expected: int) -> None:
        """Advance the expected revision if the native target is available."""
        ...

    async def has_children(self, binding: Binding) -> bool:
        """Whether any direct child still claims a native namespace."""
        ...
