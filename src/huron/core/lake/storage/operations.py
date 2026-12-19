"""Bind an empty organization, reserve names and authorize directory operations."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from typing import TYPE_CHECKING

from huron.core.lake.audit import Action, AuditWriter, ObjectType
from huron.core.lake.lookups import find_collection, locked_organization, protect
from huron.core.lake.storage.models import Backends, Directory
from huron.core.security.rbac import PLATFORM, Authorizer, Privilege, Scope
from huron.pkg.errors import Conflict, Invalid, NotFound

if TYPE_CHECKING:
    import uuid

    from huron.core.lake.storage.models import Backend, Owner, Profile
    from huron.core.lake.transaction import Transaction, UnitOfWork
    from huron.core.security.rbac import Actor
    from huron.pkg.clock import Clock


__all__ = ["Provisioner", "Storage", "check_activation", "check_unreserved", "reserve"]


class Storage:
    """An operator approves profiles. Only a platform admin binds one to a stable ID."""

    def __init__(
        self,
        uow: UnitOfWork,
        clock: Clock,
        backends: Backends,
    ) -> None:
        self._uow = uow
        self._clock = clock
        self._profiles = {profile.name: profile for profile in backends.profiles}
        self._backends = backends

    async def bind(
        self, actor: Actor, name: str, org_id: uuid.UUID, profile_name: str
    ) -> Directory:
        """Bind an empty organization once. Never import existing paths implicitly."""
        async with self._uow.transaction() as tx:
            org, authz = await locked_organization(tx, actor, name)
            await authz.require(actor, Privilege.ORGANIZATION_CREATE, PLATFORM)
            self._backends.require_filesystem()
            profile = self._profiles.get(profile_name)
            if not profile:
                raise Invalid("choose a configured storage profile")
            if org.id != org_id:
                raise Conflict("the organization changed")
            existing = await tx.directories.get(org.id)
            if existing:
                if (existing.profile, existing.signature) == (profile.name, profile.signature):
                    return existing
                raise Conflict("this organization already has a binding")
            if await tx.organizations.catalog_count(org.id):
                raise Conflict("bind an empty organization before creating a catalog")
            row = Directory(
                org.id, org.id, None, "organization", profile.name, profile.signature, org.name
            )
            await tx.directories.insert(row)
            await _audit(tx, self._clock, actor, row, Action.STORAGE_BIND)
            return row

    async def status(self, actor: Actor, resource: uuid.UUID, *, retry: bool = False) -> Directory:
        """Authorize a status read or retry at the resource's own scope."""
        async with self._uow.transaction() as tx:
            row = await tx.directories.get(resource)
            if not row:
                raise NotFound("directory operation not found")
            current: Directory | None = row
            if retry:
                await protect(tx, row.organization_id, row.catalog_id)
                current = await tx.directories.get(resource, lock=True)
            await _access(tx, actor, row, retry)
            if current != row:
                raise Conflict("the directory operation changed")
            self.profile(row)
            if retry:
                if row.state != "blocked":
                    raise Conflict("only a blocked operation can be retried")
                row = replace(row, state="pending")
                await tx.directories.update(row)
                await _audit(tx, self._clock, actor, row, Action.STORAGE_RETRY)
            return row

    def profile(self, row: Directory) -> Profile:
        """Refuse a profile whose volume or identity changed."""
        return self._backends.profile(row)

    async def read(self, actor: Actor, collection_id: uuid.UUID, *, download: bool) -> Directory:
        """Verify the collection, its state and current grants before a mediated file request."""
        async with self._uow.transaction() as tx:
            row = await tx.directories.get(collection_id)
            if not row or row.kind != "collection":
                raise NotFound("collection files not found")
            await protect(tx, row.organization_id, row.catalog_id)
            await _access(tx, actor, row, False)
            self.profile(row)
            if row.state != "ready":
                raise Conflict("the collection directory is not ready")
            await _audit(
                tx, self._clock, actor, row, Action.FILE_DOWNLOAD if download else Action.FILE_LIST
            )
            return row


class Provisioner:
    """One owner per profile. No database transaction spans filesystem calls."""

    def __init__(self, uow: UnitOfWork, clock: Clock, profile: Profile, owner: Owner) -> None:
        self._uow = uow
        self._clock = clock
        self._profile = profile
        self._owner = owner

    async def step(self) -> Directory | None:
        """Process a pending operation. A crash leaves the same operation available."""
        async with self._uow.transaction() as tx:
            row = await tx.directories.pending(self._profile)
        if row is None:
            return None
        try:
            inode = await asyncio.to_thread(self._owner.prepare, row)
            result = replace(row, state="ready", inode=inode)
        except OSError:
            result = replace(row, state="blocked")
        async with self._uow.transaction() as tx:
            if await tx.directories.get(row.id, lock=True) != row:
                raise Conflict("the operation changed during provisioning")
            await tx.directories.update(result)
            await _audit(tx, self._clock, "huron-owner", result, Action.STORAGE_PREPARE)
        return result


async def reserve(
    tx: Transaction,
    parent_id: uuid.UUID,
    resource: uuid.UUID,
    kind: str,
    name: str,
    *,
    backends: Backends,
    backend: Backend = "inherit",
) -> None:
    """Select directory work before reading the parent's filesystem reservation."""
    if backend == "polaris":
        if not backends.polaris:
            raise Conflict("Polaris is disabled")
        return
    parent = await tx.directories.get(parent_id)
    if not parent:
        if backend == "filesystem":
            raise Conflict("the parent has no filesystem binding")
        return
    backends.profile(parent)
    if parent.state != "ready" or parent.inode is None:
        raise Conflict("wait for the parent directory to become ready")
    await tx.directories.insert(
        Directory(
            resource,
            parent.organization_id,
            resource if kind == "catalog" else parent.catalog_id,
            kind,
            parent.profile,
            parent.signature,
            parent.path + "/" + name,
            parents=(*parent.parents, parent.inode),
        )
    )


async def check_unreserved(tx: Transaction, resource: uuid.UUID) -> None:
    """Prevent removal of any reserved resource, even while the filesystem is disabled."""
    if await tx.directories.get(resource) is not None:
        raise Conflict("retire the managed directory before removing its record")


async def check_activation(tx: Transaction, resource: uuid.UUID, backends: Backends) -> None:
    """Require a verified directory on the approved filesystem for a bound draft."""
    row = await tx.directories.get(resource)
    if row is None:
        return
    backends.profile(row)
    if row.state != "ready" or row.inode is None:
        raise Conflict("wait for the collection directory to become ready")


async def _access(tx: Transaction, actor: Actor, row: Directory, retry: bool) -> None:
    authz = Authorizer(tx.grants)
    if row.catalog_id is None:
        if not await authz.can_see_organization(actor, row.organization_id):
            raise NotFound("directory operation not found")
        await authz.require(actor, Privilege.ORGANIZATION_CREATE, PLATFORM)
        return
    if row.kind == "collection":
        await find_collection(tx, authz, actor, collection_id=row.id)
    if not await authz.can_see_catalog(actor, row.catalog_id):
        raise NotFound("directory operation not found")
    await authz.require(
        actor,
        Privilege.CATALOG_UPDATE if retry else Privilege.CATALOG_READ,
        Scope.catalog(row.catalog_id),
    )


async def _audit(
    tx: Transaction, clock: Clock, actor: Actor | str, row: Directory, action: Action
) -> None:
    await AuditWriter(tx.audit, clock).record(
        actor,
        action,
        ObjectType(row.kind),
        row.id,
        catalog_id=row.catalog_id,
        organization_id=row.organization_id,
        detail={"storage": row.state},
    )
