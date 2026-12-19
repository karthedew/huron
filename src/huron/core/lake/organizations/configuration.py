"""The authorization configuration that the database has accepted."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from huron.core.lake.organizations.declarations import UNMANAGED, Declarations, DeclaredOrganization

if TYPE_CHECKING:
    import uuid

    from huron.core.lake.transaction import Transaction

__all__ = ["AuthorizationConfig", "current_declarations"]


@dataclass(frozen=True, slots=True)
class AuthorizationConfig:
    """The current revision, token policy, configured administrators and managed names."""

    revision: int
    fingerprint: str
    platform_admin_group: str
    platform_admin_user_id: uuid.UUID | None
    policy: str | None
    declared_names: tuple[str, ...] | None
    owns_group: bool


async def current_declarations(tx: Transaction, local: Declarations) -> Declarations:
    """Use the active names for organization views, edit tags and write guards."""
    active = await tx.grants.configuration()
    if active is None:
        return local
    if active.declared_names is None:
        return UNMANAGED
    if local.managed and active.declared_names == tuple(sorted(org.name for org in local)):
        return local
    return Declarations.of(DeclaredOrganization(name) for name in active.declared_names)
