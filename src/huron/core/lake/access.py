"""Recheck an operator-approved direct account against its original claim."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Literal

from huron.core.lake.lookups import protect
from huron.core.lake.provision.records import current_binding
from huron.core.security.rbac import Authorizer, Privilege, Scope
from huron.pkg.errors import Forbidden

if TYPE_CHECKING:
    from uuid import UUID

    from huron.core.lake.bindings.models import Binding
    from huron.core.lake.transaction import UnitOfWork
    from huron.core.security.rbac import Actor

__all__ = ["GrantGuard", "ToolGrant"]


@dataclass(frozen=True, slots=True)
class ToolGrant:
    """Approval for one issuer-derived account, native registration and principal role."""

    user_id: UUID
    binding: Binding
    kind: Literal["iceberg", "icechunk"]
    name: str
    mode: Literal["read", "read-write"]
    role: str
    location: str
    table_uuid: UUID | None = None

    def __post_init__(self) -> None:
        link = self.binding
        if link.namespace_id is None or link.target is None or not link.parent_revision:
            raise ValueError("approve a linked namespace with its parent revision")


class GrantGuard:
    """Order each local check with revocation. Release locks before remote operations."""

    def __init__(self, store: UnitOfWork, actor: Actor, grant: ToolGrant) -> None:
        self._store = store
        self._account = replace(actor, groups=frozenset())
        self._grant = grant

    async def __call__(self) -> None:
        """Require an active direct role and the exact original namespace and parent."""
        grant = self._grant
        if not self._account.user_id or self._account.user_id != grant.user_id:
            raise Forbidden("the tool requires the approved account")
        link = grant.binding
        assert link.namespace_id is not None
        privilege = Privilege.CATALOG_READ if grant.mode == "read" else Privilege.COLLECTION_CREATE
        async with self._store.transaction() as tx:
            owner = await tx.catalogs.get(link.catalog_id)
            if owner is None:
                raise Forbidden("the approved catalog is unavailable")
            await tx.lock_catalog(owner.id)
            await protect(tx, owner.organization_id, owner.id)
            await Authorizer(tx.grants).require(self._account, privilege, Scope.catalog(owner.id))
            ns = await tx.namespaces.get(link.namespace_id)
            if ns is None or await current_binding(tx, ns) != link:
                raise Forbidden("the approved link is unavailable")
