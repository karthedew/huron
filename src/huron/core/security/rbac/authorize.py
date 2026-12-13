"""Authorization: privilege checks, visibility and effective groups per catalog."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from huron.core.security.rbac.grants import PLATFORM, Scope
from huron.core.security.rbac.privileges import Privilege
from huron.core.security.rbac.roles import ROLE_PRIVILEGES, Role, ScopeType, role_scope
from huron.pkg.errors import Forbidden

if TYPE_CHECKING:
    import uuid

    from huron.core.security.rbac.actor import Actor
    from huron.core.security.rbac.ports import GrantReader

__all__ = ["Authorizer", "EffectiveGroups", "GrantSource", "Visibility"]


@dataclass(frozen=True, slots=True)
class Visibility:
    """What an actor may see: everything, or these organizations and catalogs.

    ``managed_organization_ids`` are the organizations where the actor holds any role at
    organization scope (Org Admin, or a catalog role granted organization-wide), so every catalog
    in them is visible; ``organization_ids`` adds the organizations of
    individually granted catalogs.
    """

    everything: bool
    organization_ids: frozenset[uuid.UUID]
    catalog_ids: frozenset[uuid.UUID]
    managed_organization_ids: frozenset[uuid.UUID] = frozenset()


@dataclass(frozen=True, slots=True)
class EffectiveGroups:
    """The groups holding each role on a catalog, inherited ones included."""

    platform_admin: tuple[str, ...] = ()
    org_admin: tuple[str, ...] = ()
    catalog_admin: tuple[str, ...] = ()
    contributor: tuple[str, ...] = ()
    reader: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, list[str]]:
        """Render as the API body of ``GET /catalogs/{catalog}/grants``."""
        return {role.value: list(getattr(self, role.value)) for role in Role}


@dataclass(frozen=True, slots=True)
class GrantSource:
    """One group holding one role on a catalog, and the scope the grant was made at.

    A catalog inherits the grants of its organization and of the platform, so the same group and
    role can come from more than one scope.
    """

    role: Role
    ldap_group: str
    scope: Scope


class Authorizer:
    """Answers whether an actor holds a privilege at a scope.

    Resolve the current user and group grants once per actor in this transaction.
    """

    def __init__(self, grants: GrantReader) -> None:
        self._grants = grants
        self._owners: dict[uuid.UUID, uuid.UUID] = {}
        self._visible: dict[Actor, Visibility] = {}
        self._enclosing: dict[Scope, frozenset[Scope]] = {}
        self._roles: dict[Actor, frozenset[tuple[Scope, Role]]] = {}

    async def roles_for(self, actor: Actor) -> frozenset[tuple[Scope, Role]]:
        """Every scope and role the actor holds."""
        cached = self._roles.get(actor)
        if cached is not None:
            return cached
        groups = sorted(actor.groups) if actor.authorization_mode != "internal" else []
        user_id = actor.user_id if actor.authorization_mode != "oidc_groups" else None
        assignments = await self._grants.assignments(groups, user_id)
        assigned = set()
        for scope, role, owner in assignments:
            if actor.authorization_mode != "directory" and scope.type != role_scope(role):
                continue
            assigned.add((scope, role))
            if owner and scope.id:
                self._owners[scope.id] = owner
                self._enclosing[scope] = frozenset((scope, Scope.organization(owner), PLATFORM))
        if actor.configured_admin:
            assigned.add((PLATFORM, Role.PLATFORM_ADMIN))
        self._roles[actor] = frozenset(assigned)
        return self._roles[actor]

    async def holds(self, actor: Actor, privilege: Privilege, scope: Scope) -> bool:
        """Whether a role held at ``scope`` or an enclosing scope carries ``privilege``."""
        held = await self.roles_for(actor)
        if not held:
            return False
        scopes = await self._scopes(scope)
        return any(
            privilege in ROLE_PRIVILEGES[role] for granted, role in held if granted in scopes
        )

    async def require(self, actor: Actor, privilege: Privilege, scope: Scope) -> None:
        """Raise :class:`Forbidden` unless the actor holds ``privilege`` at ``scope``."""
        if not await self.holds(actor, privilege, scope):
            raise Forbidden(
                f"this operation needs the {privilege} privilege",
                {"privilege": str(privilege), "scope": str(scope.type)},
            )

    async def visibility(self, actor: Actor) -> Visibility:
        """The organizations and catalogs the actor may see."""
        if actor not in self._visible:
            self._visible[actor] = await self._visibility(actor)
        return self._visible[actor]

    async def _visibility(self, actor: Actor) -> Visibility:
        managed: set[uuid.UUID] = set()
        catalogs: set[uuid.UUID] = set()
        for scope, _ in await self.roles_for(actor):
            if scope.type is ScopeType.PLATFORM:
                return Visibility(True, frozenset(), frozenset())
            assert scope.id is not None
            if scope.type is ScopeType.ORGANIZATION:
                managed.add(scope.id)
            else:
                catalogs.add(scope.id)
        organizations = {self._owners[key] for key in catalogs if key in self._owners}
        return Visibility(
            False, frozenset(organizations | managed), frozenset(catalogs), frozenset(managed)
        )

    async def catalog_grants(
        self, actor: Actor, organization: uuid.UUID, privilege: Privilege
    ) -> tuple[uuid.UUID, ...]:
        """Catalog-specific grants in an organization, excluding inherited privileges."""
        held = await self.roles_for(actor)
        return tuple(
            sorted(
                {
                    scope.id
                    for scope, role in held
                    if scope.type is ScopeType.CATALOG
                    and scope.id is not None
                    and self._owners.get(scope.id) == organization
                    and privilege in ROLE_PRIVILEGES[role]
                }
            )
        )

    async def can_see_organization(self, actor: Actor, organization_id: uuid.UUID) -> bool:
        """Whether the actor holds any role at, above or below the organization."""
        visible = await self.visibility(actor)
        return visible.everything or organization_id in visible.organization_ids

    async def can_see_catalog(self, actor: Actor, catalog_id: uuid.UUID) -> bool:
        """Whether the actor holds any role at the catalog or a scope enclosing it."""
        held = {scope for scope, _ in await self.roles_for(actor)}
        if not held:
            return False
        enclosing = await self._scopes(Scope.catalog(catalog_id))
        return any(scope in held for scope in enclosing)

    async def manages_grants(self, actor: Actor, scope: Scope) -> bool:
        """Whether this actor may see the complete list of active grants at this scope."""
        if actor.authorization_mode == "directory":
            return True
        privilege = (
            Privilege.ORGANIZATION_GRANT
            if scope.type is ScopeType.PLATFORM
            else Privilege.CATALOG_GRANT_ADMIN
        )
        return await self.holds(actor, privilege, scope)

    async def effective_groups(self, scope: Scope, actor: Actor | None = None) -> EffectiveGroups:
        """Groups per role at ``scope``, including those inherited from enclosing scopes."""
        collected: dict[Role, set[str]] = {role: set() for role in Role}
        for source in await self.grant_sources(scope, actor):
            collected[source.role].add(source.ldap_group)
        return EffectiveGroups(**{role.value: tuple(sorted(collected[role])) for role in Role})

    async def grant_sources(self, scope: Scope, actor: Actor | None = None) -> list[GrantSource]:
        """Every grant that holds at ``scope``, with the scope it was made at.

        Sorted by role (Platform Admin first), then group, then scope (platform first).
        """
        found = await self._all_sources(scope)
        if actor and actor.authorization_mode != "directory":
            if actor.authorization_mode == "internal":
                return []
            manager = await self.manages_grants(actor, scope)
            found = {
                s
                for s in found
                if s.scope.type == role_scope(s.role) and (manager or s.ldap_group in actor.groups)
            }
        return sorted(found, key=_source_order)

    async def _all_sources(self, scope: Scope) -> set[GrantSource]:
        found: set[GrantSource] = set()
        for enclosing in await self._grants.enclosing(scope):
            granted = await self._grants.groups_for_scope(enclosing)
            for role, groups in granted.items():
                found.update(GrantSource(role, group, enclosing) for group in groups)
        return found

    async def _scopes(self, scope: Scope) -> frozenset[Scope]:
        # Scope ownership is immutable. Keep this lookup local to one authorization check.
        if scope not in self._enclosing:
            self._enclosing[scope] = frozenset(await self._grants.enclosing(scope))
        return self._enclosing[scope]


_ROLE_RANK = {role: rank for rank, role in enumerate(Role)}
_SCOPE_RANK = {scope_type: rank for rank, scope_type in enumerate(ScopeType)}


def _source_order(source: GrantSource) -> tuple[int, str, int]:
    return (_ROLE_RANK[source.role], source.ldap_group, _SCOPE_RANK[source.scope.type])
