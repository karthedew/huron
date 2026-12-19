"""Administration of role grants at platform, organization and catalog scope."""

from __future__ import annotations

from typing import TYPE_CHECKING

from huron.core.lake.audit import Action, AuditWriter, ObjectType
from huron.core.lake.lookups import (
    find_catalog,
    find_organization,
    locked_catalog,
    locked_organization,
    protect,
)
from huron.core.lake.organizations.configuration import current_declarations
from huron.core.lake.organizations.declarations import UNMANAGED, Declarations
from huron.core.lake.organizations.models import OrganizationGroups
from huron.core.security.rbac import (
    CATALOG_ROLES,
    ORGANIZATION_ROLES,
    PLATFORM,
    Authorizer,
    EffectiveGroups,
    Grant,
    GrantInvalid,
    GrantSource,
    Privilege,
    Role,
    Scope,
    ScopeType,
    check_grant,
    scope_types_of,
)
from huron.core.security.rbac.roles import role_scope
from huron.pkg.errors import Conflict, NotFound

if TYPE_CHECKING:
    import uuid
    from collections.abc import Iterable

    from huron.core.lake.transaction import Transaction, UnitOfWork
    from huron.core.security.rbac import Actor
    from huron.pkg.clock import Clock

__all__ = ["GrantAdministration", "GrantChange", "record_grant_change"]


class GrantChange:
    """The groups a replacement added and removed."""

    def __init__(self, role: Role, groups: list[str], added: list[str], removed: list[str]) -> None:
        self.role = role
        self.groups = groups
        self.added = added
        self.removed = removed

    def as_dict(self) -> dict[str, object]:
        """Render for the API."""
        return {
            "role": str(self.role),
            "ldap_groups": self.groups,
            "added": self.added,
            "removed": self.removed,
        }


class GrantAdministration:
    """Reads and replaces the groups granted each role.

    The organization-scope groups of a declared organization (all four roles) belong to the
    configuration and cannot be replaced here.
    """

    def __init__(
        self,
        uow: UnitOfWork,
        clock: Clock,
        declarations: Declarations = UNMANAGED,
    ) -> None:
        self._uow = uow
        self._clock = clock
        self._declarations = declarations

    async def platform_admins(self, actor: Actor) -> list[str]:
        """Groups holding Platform Admin; needs ``ORGANIZATION_GRANT``."""
        async with self._uow.transaction() as tx:
            await Authorizer(tx.grants).require(actor, Privilege.ORGANIZATION_GRANT, PLATFORM)
            if actor.authorization_mode == "internal":
                return []
            granted = await tx.grants.groups_for_scope(PLATFORM)
            return sorted(granted.get(Role.PLATFORM_ADMIN, []))

    async def set_platform_admins(
        self, actor: Actor, groups: Iterable[str], previous: list[str] | None = None
    ) -> GrantChange:
        """Replace the Platform Admin groups; the configured group always stays."""
        wanted = sorted(set(groups))
        async with self._uow.transaction() as tx:
            await protect(tx, exclusive=True)
            await Authorizer(tx.grants).require(actor, Privilege.ORGANIZATION_GRANT, PLATFORM)
            config = await tx.grants.configuration()
            group = config.platform_admin_group if config else ""
            if group and group not in wanted:
                raise GrantInvalid(
                    "you cannot revoke the Platform Admin role from the configured"
                    " platform admin group",
                    {"ldap_group": group},
                )
            return await self._replace(
                tx,
                actor,
                PLATFORM,
                Role.PLATFORM_ADMIN,
                wanted,
                ObjectType.PLATFORM,
                None,
                previous,
            )

    async def organization_groups(self, actor: Actor, organization: str) -> OrganizationGroups:
        """Groups per organization-scope role; needs ``ORGANIZATION_READ`` at the organization."""
        async with self._uow.transaction() as tx:
            authz = Authorizer(tx.grants)
            found = await find_organization(tx, authz, actor, organization)
            scope = Scope.organization(found.id)
            await authz.require(actor, Privilege.ORGANIZATION_READ, scope)
            direct: dict[Role, list[str]] = {}
            for grant in await authz.grant_sources(scope, actor):
                if grant.scope == scope:
                    direct.setdefault(grant.role, []).append(grant.ldap_group)
            return OrganizationGroups.of(direct)

    async def set_organization_role(
        self,
        actor: Actor,
        organization: str,
        role: Role,
        groups: Iterable[str],
        previous: list[str] | None = None,
    ) -> GrantChange:
        """Replace the groups of one organization-scope role of an undeclared organization.

        ``org_admin`` needs ``ORGANIZATION_GRANT`` (Platform Admin). The catalog roles, which every
        catalog of the organization inherits, need ``CATALOG_GRANT_ADMIN`` at the organization
        (Org Admin or above): an organization-wide Catalog Admin may grant members on each
        catalog, but not organization-wide.
        """
        if role not in ORGANIZATION_ROLES:
            raise GrantInvalid(f"{role} is not an organization role", {"role": str(role)})
        async with self._uow.transaction() as tx:
            found, authz = await locked_organization(tx, actor, organization, exclusive=True)
            scope = Scope.organization(found.id)
            if role is Role.ORG_ADMIN:
                await authz.require(actor, Privilege.ORGANIZATION_GRANT, PLATFORM)
            else:
                await authz.require(actor, Privilege.CATALOG_GRANT_ADMIN, scope)
            declarations = await current_declarations(tx, self._declarations)
            declarations.require_undeclared(
                organization,
                f"The service configuration sets the {role} groups of this organization in "
                f"`groups.{role}`",
            )
            return await self._replace(
                tx,
                actor,
                scope,
                role,
                sorted(set(groups)),
                ObjectType.ORGANIZATION,
                found.id,
                previous,
            )

    async def catalog_groups(self, actor: Actor, catalog: str) -> EffectiveGroups:
        """Effective groups per role on a catalog, inherited ones included."""
        async with self._uow.transaction() as tx:
            authz = Authorizer(tx.grants)
            found = await find_catalog(tx, authz, actor, catalog)
            await authz.require(actor, Privilege.CATALOG_READ, Scope.catalog(found.id))
            return await authz.effective_groups(Scope.catalog(found.id), actor)

    async def catalog_grant_sources(self, actor: Actor, catalog: str) -> list[GrantSource]:
        """Every grant holding on a catalog, with its scope; needs ``CATALOG_READ``."""
        async with self._uow.transaction() as tx:
            authz = Authorizer(tx.grants)
            found = await find_catalog(tx, authz, actor, catalog)
            await authz.require(actor, Privilege.CATALOG_READ, Scope.catalog(found.id))
            return await authz.grant_sources(Scope.catalog(found.id), actor)

    async def user_grants(
        self, actor: Actor, kind: ScopeType, name: str
    ) -> list[tuple[Scope, Role, uuid.UUID]]:
        """Return direct user grants that apply to this organization or catalog."""
        async with self._uow.transaction() as tx:
            authz = Authorizer(tx.grants)
            scope = await _named_scope(tx, authz, actor, kind, name)
            privilege = _READ_PRIVILEGES[kind]
            await authz.require(actor, privilege, scope)
            grants = {
                (source, role, user)
                for source in await tx.grants.enclosing(scope)
                for role, user in await tx.grants.users_at(source)
            }
            admin = await _configured_user(tx)
            if admin is not None:
                grants.add((PLATFORM, Role.PLATFORM_ADMIN, admin))
            if actor.authorization_mode == "oidc_groups":
                return []
            if actor.authorization_mode == "internal":
                manager = await authz.manages_grants(actor, scope)
                grants = {
                    g
                    for g in grants
                    if g[0].type == role_scope(g[1]) and (manager or g[2] == actor.user_id)
                }
            return sorted(grants)

    async def change_user_role(
        self, actor: Actor, kind: ScopeType, name: str, role: Role, user_id: uuid.UUID, grant: bool
    ) -> None:
        """Grant or revoke one user assignment without replacing any other grant."""
        _check_mode(actor, kind, role, user=True)
        if kind not in scope_types_of(role):
            raise GrantInvalid(
                "this role does not apply at this scope", {"role": role, "scope": kind}
            )
        async with self._uow.transaction() as tx:
            scope = await _user_change_scope(tx, actor, kind, name, role)
            if kind is ScopeType.PLATFORM and user_id == await _configured_user(tx):
                raise GrantInvalid("the service configuration sets this Platform Admin", {})
            if not await tx.grants.user_exists(user_id):
                raise NotFound("the user has not signed in", {"user_id": str(user_id)})
            if await tx.grants.change_user_role(scope, role, user_id, grant):
                object_type = ObjectType(kind.value)
                added, removed = _ACTIONS[object_type]
                await AuditWriter(tx.audit, self._clock).record(
                    actor,
                    added if grant else removed,
                    object_type,
                    scope.id,
                    catalog_id=scope.id if kind is ScopeType.CATALOG else None,
                    organization_id=scope.id if kind is ScopeType.ORGANIZATION else None,
                    detail={"role": str(role), "user_id": str(user_id)},
                )

    async def set_catalog_role(
        self,
        actor: Actor,
        catalog: str,
        role: Role,
        groups: Iterable[str],
        previous: list[str] | None = None,
    ) -> GrantChange:
        """Replace the groups of a catalog role on one catalog.

        The groups add to those the catalog inherits from its organization. ``catalog_admin``
        needs ``CATALOG_GRANT_ADMIN``; ``contributor`` and ``reader`` need
        ``CATALOG_GRANT_MEMBER``.
        """
        if role not in CATALOG_ROLES:
            raise GrantInvalid(f"{role} is not a catalog role", {"role": str(role)})
        async with self._uow.transaction() as tx:
            found = await locked_catalog(
                tx, actor, catalog, _grant_privilege(ScopeType.CATALOG, role)
            )
            scope = Scope.catalog(found.id)
            return await self._replace(
                tx, actor, scope, role, sorted(set(groups)), ObjectType.CATALOG, found.id, previous
            )

    async def _replace(
        self,
        tx: Transaction,
        actor: Actor,
        scope: Scope,
        role: Role,
        groups: list[str],
        object_type: ObjectType,
        object_id: uuid.UUID | None,
        previous: list[str] | None = None,
    ) -> GrantChange:
        _check_mode(actor, scope.type, role, user=False)
        if previous is not None:
            granted = await tx.grants.groups_for_scope(scope)
            if set(previous) != set(granted.get(role, ())):
                raise Conflict("the group list changed. Review the current grants")
        for group in groups:
            check_grant(Grant(scope, role, group))
        added, removed = await tx.grants.replace(scope, role, groups, actor.subject)
        writer = AuditWriter(tx.audit, self._clock)
        await record_grant_change(writer, actor, role, object_type, object_id, added, removed)
        return GrantChange(role, groups, added, removed)


async def record_grant_change(
    writer: AuditWriter,
    actor: Actor | str,
    role: Role,
    object_type: ObjectType,
    object_id: uuid.UUID | None,
    added: Iterable[str],
    removed: Iterable[str],
) -> None:
    """Audit one grant and one revoke entry per group a replacement added and removed."""
    grant_action, revoke_action = _ACTIONS[object_type]
    is_catalog = object_type is ObjectType.CATALOG
    is_organization = object_type is ObjectType.ORGANIZATION
    for action, changed in ((grant_action, added), (revoke_action, removed)):
        for group in changed:
            await writer.record(
                actor,
                action,
                object_type,
                object_id,
                catalog_id=object_id if is_catalog else None,
                organization_id=object_id if is_organization else None,
                detail={"role": str(role), "ldap_group": group},
            )


_ACTIONS = {
    ObjectType.PLATFORM: (Action.PLATFORM_GRANT, Action.PLATFORM_REVOKE),
    ObjectType.ORGANIZATION: (Action.ORGANIZATION_GRANT, Action.ORGANIZATION_REVOKE),
    ObjectType.CATALOG: (Action.CATALOG_GRANT, Action.CATALOG_REVOKE),
}

_READ_PRIVILEGES = {
    ScopeType.PLATFORM: Privilege.ORGANIZATION_GRANT,
    ScopeType.ORGANIZATION: Privilege.ORGANIZATION_READ,
    ScopeType.CATALOG: Privilege.CATALOG_READ,
}


def _check_mode(actor: Actor, kind: ScopeType, role: Role, *, user: bool) -> None:
    if actor.authorization_mode == "directory":
        return
    if user != (actor.authorization_mode == "internal"):
        raise GrantInvalid("this assignment source is inactive", {})
    if kind != role_scope(role):
        raise GrantInvalid("this role requires a different scope", {"scope": role_scope(role)})


async def _named_scope(
    tx: Transaction, authz: Authorizer, actor: Actor, kind: ScopeType, name: str
) -> Scope:
    if kind is ScopeType.ORGANIZATION:
        return Scope.organization((await find_organization(tx, authz, actor, name)).id)
    if kind is ScopeType.CATALOG:
        return Scope.catalog((await find_catalog(tx, authz, actor, name)).id)
    return PLATFORM


async def _configured_user(tx: Transaction) -> uuid.UUID | None:
    config = await tx.grants.configuration()
    return config.platform_admin_user_id if config else None


async def _user_change_scope(
    tx: Transaction, actor: Actor, kind: ScopeType, name: str, role: Role
) -> Scope:
    privilege = _grant_privilege(kind, role)
    if kind is ScopeType.CATALOG:
        catalog = await locked_catalog(tx, actor, name, privilege)
        return Scope.catalog(catalog.id)
    if kind is ScopeType.ORGANIZATION:
        org, authz = await locked_organization(tx, actor, name, exclusive=True)
        scope = Scope.organization(org.id)
    else:
        await protect(tx, exclusive=True)
        authz = Authorizer(tx.grants)
        scope = PLATFORM
    await authz.require(actor, privilege, scope)
    return scope


def _grant_privilege(kind: ScopeType, role: Role) -> Privilege:
    if role in (Role.PLATFORM_ADMIN, Role.ORG_ADMIN):
        return Privilege.ORGANIZATION_GRANT
    if kind is ScopeType.ORGANIZATION or role is Role.CATALOG_ADMIN:
        return Privilege.CATALOG_GRANT_ADMIN
    return Privilege.CATALOG_GRANT_MEMBER
