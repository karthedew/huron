"""Organization operations."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from huron.core.lake.audit import Action, AuditWriter, ObjectType
from huron.core.lake.errors import VersionConflict
from huron.core.lake.lookups import cursor_value, find_organization, page_of
from huron.core.lake.organizations.declarations import UNMANAGED, Declarations
from huron.core.lake.organizations.errors import OrganizationNotEmpty
from huron.core.lake.organizations.models import Organization, OrganizationView
from huron.core.lake.storage.operations import check_storage
from huron.core.security.rbac import PLATFORM, Authorizer, Privilege, Scope
from huron.pkg.errors import Invalid
from huron.pkg.identifiers import new_id
from huron.pkg.paging import Page, clamp_limit
from huron.schema.naming import check_segment

if TYPE_CHECKING:
    from huron.core.lake.transaction import Transaction, UnitOfWork
    from huron.core.security.rbac import Actor, Role, Visibility
    from huron.pkg.clock import Clock

__all__ = ["Organizations"]


class Organizations:
    """Create, read, list and delete organizations.

    In managed mode (``declarations.managed``) the configuration owns the organizations: creating
    one is refused, and a declared one cannot be deleted.
    """

    def __init__(
        self, uow: UnitOfWork, clock: Clock, declarations: Declarations = UNMANAGED
    ) -> None:
        self._uow = uow
        self._clock = clock
        self._declarations = declarations

    async def create(
        self, actor: Actor, name: str, display_name: str = "", description: str = ""
    ) -> OrganizationView:
        """Create an organization; needs ``ORGANIZATION_CREATE`` and unmanaged mode."""
        check_segment(name)
        async with self._uow.transaction() as tx:
            await Authorizer(tx.grants).require(actor, Privilege.ORGANIZATION_CREATE, PLATFORM)
            self._declarations.require_unmanaged()
            organization = Organization(
                id=new_id(),
                name=name,
                display_name=display_name or name,
                description=description,
                version=1,
                created_at=self._clock.now(),
                created_by=actor.subject,
            )
            await tx.organizations.insert(organization)
            await AuditWriter(tx.audit, self._clock).record(
                actor,
                Action.ORGANIZATION_CREATE,
                ObjectType.ORGANIZATION,
                organization.id,
                organization_id=organization.id,
                detail={"name": name},
            )
            return self._view(organization, 0)

    async def get(self, actor: Actor, name: str) -> OrganizationView:
        """An organization the actor may see."""
        async with self._uow.transaction() as tx:
            authz = Authorizer(tx.grants)
            organization = await find_organization(tx, authz, actor, name)
            return self._view(organization, await _visible_count(tx, authz, actor, organization))

    async def list(
        self, actor: Actor, cursor: str | None = None, limit: int | None = None
    ) -> Page[OrganizationView]:
        """Organizations the actor may see, sorted by name."""
        size = clamp_limit(limit)
        after = cursor_value(cursor)
        async with self._uow.transaction() as tx:
            visible = await Authorizer(tx.grants).visibility(actor)
            return await self._page(tx, visible, size, None if after is None else str(after))

    async def context(
        self, actor: Actor, limit: int
    ) -> tuple[frozenset[tuple[Scope, Role]], Page[OrganizationView]]:
        """Read the actor's roles and the first organization page from the same snapshot."""
        size = clamp_limit(limit)
        async with self._uow.transaction(snapshot=True) as tx:
            authz = Authorizer(tx.grants)
            roles = await authz.roles_for(actor)
            return roles, await self._page(tx, await authz.visibility(actor), size)

    async def update(
        self,
        actor: Actor,
        name: str,
        expected: str,
        display_name: str | None,
        description: str | None,
    ) -> OrganizationView:
        """Update the name and description of an undeclared organization."""
        _validate_changes(display_name, description)
        async with self._uow.transaction() as tx:
            await tx.lock_bootstrap()
            authz = Authorizer(tx.grants)
            org = await find_organization(tx, authz, actor, name)
            await authz.require(actor, Privilege.ORGANIZATION_UPDATE, Scope.organization(org.id))
            self._declarations.require_undeclared(
                name, "Change the organization in the configuration"
            )
            view = self._view(org, await _visible_count(tx, authz, actor, org))
            if view.fingerprint() != expected:
                raise VersionConflict(org.version)
            changed = replace(
                org,
                display_name=display_name or org.display_name,
                description=org.description if description is None else description,
            )
            if changed == org:
                return view
            updated = replace(changed, version=org.version + 1)
            await tx.organizations.update(updated)
            fields = [
                k for k in ("display_name", "description") if getattr(org, k) != getattr(updated, k)
            ]
            await AuditWriter(tx.audit, self._clock).record(
                actor,
                Action.ORGANIZATION_UPDATE,
                ObjectType.ORGANIZATION,
                org.id,
                organization_id=org.id,
                detail={"name": name, "fields": fields},
            )
            return self._view(updated, view.catalog_count)

    async def delete(self, actor: Actor, name: str) -> None:
        """Delete an undeclared organization without catalogs; needs ``ORGANIZATION_DELETE``."""
        async with self._uow.transaction() as tx:
            authz = Authorizer(tx.grants)
            await tx.lock_bootstrap()
            organization = await find_organization(tx, authz, actor, name)
            await authz.require(actor, Privilege.ORGANIZATION_DELETE, PLATFORM)
            self._declarations.require_undeclared(name, "Delete the declaration first")
            count = await tx.organizations.catalog_count(organization.id)
            if count:
                raise OrganizationNotEmpty(
                    f"organization {name!r} has {count} catalogs", {"catalog_count": count}
                )
            if await tx.schemas.list(organization.id, None, 1):
                raise OrganizationNotEmpty(
                    f"organization {name!r} has published schemas", {"organization": name}
                )
            await tx.grants.delete_scope(Scope.organization(organization.id))
            await check_storage(tx, organization.id, deleting=True)
            await tx.organizations.delete(organization.id)
            await AuditWriter(tx.audit, self._clock).record(
                actor,
                Action.ORGANIZATION_DELETE,
                ObjectType.ORGANIZATION,
                organization.id,
                organization_id=organization.id,
                detail={"name": name},
            )

    async def _page(
        self, tx: Transaction, visible: Visibility, size: int, after: str | None = None
    ) -> Page[OrganizationView]:
        ids = None if visible.everything else visible.organization_ids
        rows = await tx.organizations.list(ids, after, size + 1)
        page = page_of(rows, size, lambda org: org.name)
        counts = await tx.organizations.visible_catalog_counts([o.id for o in page.items], visible)
        views = tuple(self._view(o, counts.get(o.id, 0)) for o in page.items)
        return Page(views, page.next_cursor)

    def _view(self, organization: Organization, catalog_count: int) -> OrganizationView:
        declaration = self._declarations.get(organization.name)
        return OrganizationView(organization, catalog_count, declaration)


async def _visible_count(
    tx: Transaction, authz: Authorizer, actor: Actor, organization: Organization
) -> int:
    visible = await authz.visibility(actor)
    counts = await tx.organizations.visible_catalog_counts([organization.id], visible)
    return counts.get(organization.id, 0)


def _validate_changes(display_name: str | None, description: str | None) -> None:
    if display_name is None and description is None:
        raise Invalid("supply a display name or description")
    if display_name is not None and not display_name.strip():
        raise Invalid("the display name cannot be blank")
