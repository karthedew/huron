"""Durable requests to create a direct child of an approved namespace."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal, Protocol

if TYPE_CHECKING:
    from uuid import UUID

    from huron.core.lake.bindings.models import Binding
    from huron.core.security.rbac import Actor

__all__ = [
    "Intent",
    "ProvisionKind",
    "ProvisionObservation",
    "ProvisionState",
    "ProvisionStore",
    "Provisioner",
    "valid_native_name",
]

type ProvisionKind = Literal["namespace", "icechunk"]
type ProvisionState = Literal["pending", "dispatched", "blocked", "applied", "cancelled"]
type ProvisionObservation = Literal["unknown", "missing", "conflict", "matched"]


@dataclass(frozen=True, slots=True)
class Intent:
    """The requested native child, original authority and latest observation."""

    id: UUID
    binding: Binding
    actor: Actor = field(repr=False)
    kind: ProvisionKind
    name: str
    receipt: str = field(repr=False)
    state: ProvisionState = "pending"
    observed: ProvisionObservation = "unknown"


class ProvisionStore(Protocol):
    """Keep the original request immutable. Serialize changes under its catalog lock."""

    async def requests(self, namespace_id: UUID, before: UUID | None, limit: int) -> list[Intent]:
        """Read requests in descending id order for the visibility check."""
        ...

    async def get(self, request_id: UUID) -> Intent | None:
        """Read one request, including completed history."""
        ...

    async def insert(self, request: Intent) -> None:
        """Reserve one child for the current namespace binding revision."""
        ...

    async def save(self, request: Intent) -> None:
        """Update only the state and observation."""
        ...

    async def outstanding(self, namespace_id: UUID) -> bool:
        """Whether removal of the parent link must wait for reconciliation."""
        ...


class Provisioner(Protocol):
    """A private worker credential for a single approved operation."""

    def approves(self, request: Intent) -> bool:
        """Compare the exact approval locally without external I/O."""
        ...

    async def create(self, request: Intent) -> None:
        """Attempt creation exactly once, with the private request marker."""
        ...

    async def inspect(self, request: Intent) -> Literal["missing", "conflict", "matched"]:
        """Read only the current evidence for the expected registration."""
        ...


def valid_native_name(name: str) -> bool:
    """Accept a single component that the companion can register without normalization."""
    return (
        bool(name)
        and name.isprintable()
        and name == name.strip()
        and name not in {".", ".."}
        and not re.search(r'[/\\:*?"<>|#+\x60]', name)
        and len(name.encode()) <= 1024
    )
