"""Evaluate one native access request against Huron's active group assignments."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Literal

from huron.core.lake.lookups import protect
from huron.core.security.rbac import Authorizer, Privilege, Scope
from huron.pkg.errors import Conflict

if TYPE_CHECKING:
    from huron.core.lake.bootstrap import LakeSettings
    from huron.core.lake.catalogs.models import Catalog
    from huron.core.lake.transaction import Transaction, UnitOfWork
    from huron.core.security.rbac import Actor
    from huron.pkg.clock import Clock

__all__ = ["ApprovedNamespace", "NativeAuthorization"]


@dataclass(frozen=True, slots=True)
class ApprovedNamespace:
    """An operator's pin on the address, local identities and both binding revisions."""

    deployment: str
    realm: str
    catalog: str
    namespace: tuple[str, ...]
    fingerprint: str

    async def locked_catalog(self, tx: Transaction) -> Catalog | None:
        """Return the catalog only if the original mapping survives the lock wait."""
        match = await tx.bindings.resolve(self.deployment, self.realm, self.catalog, self.namespace)
        if match is None or match.namespace_id is None:
            return None
        await tx.lock_catalog(match.catalog_id)
        ns = await tx.namespaces.get(match.namespace_id)
        if ns is None or ns.catalog_id != match.catalog_id:
            return None
        current = await tx.bindings.get(ns.catalog_id, ns.id)
        if current.target is None or current.target != match.target:
            return None
        parent = await tx.bindings.get(ns.catalog_id, ns.parent_id)
        try:
            current.target.check_parent(parent.target)
        except Conflict:
            return None
        if replace(current, parent_revision=parent.revision).fingerprint() != self.fingerprint:
            return None
        return await tx.catalogs.get(match.catalog_id)


class NativeAuthorization:
    """Order each independent decision with grant, policy and binding changes."""

    def __init__(self, store: UnitOfWork, clock: Clock, settings: LakeSettings) -> None:
        self._store = store
        self._clock = clock
        self._settings = settings
        self._fingerprint = settings.fingerprint()

    async def allows(
        self, actor: Actor, approval: ApprovedNamespace, mode: Literal["read", "write"]
    ) -> bool:
        """Apply the same current organization and catalog roles as metadata discovery."""
        if mode not in {"read", "write"} or not self._settings.polaris_enabled:
            return False
        privilege = Privilege.CATALOG_READ if mode == "read" else Privilege.COLLECTION_CREATE
        async with self._store.transaction() as tx:
            owner = await approval.locked_catalog(tx)
            if owner is None:
                return False
            await protect(tx, owner.organization_id, owner.id)
            if not await self._current(tx, actor):
                return False
            allowed = await Authorizer(tx.grants).holds(actor, privilege, Scope.catalog(owner.id))
        return (
            allowed
            and actor.group_deadline is not None
            and self._clock.now() < actor.group_deadline
        )

    async def _current(self, tx: Transaction, actor: Actor) -> bool:
        if actor.authorization_mode != "oidc_groups" or not actor.user_id or not actor.policy:
            return False
        active = await tx.grants.configuration()
        return (
            active is not None
            and active.revision == self._settings.authorization_revision
            and active.fingerprint == self._fingerprint
            and active.policy == actor.policy
        )
