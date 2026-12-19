"""In-memory grants with the catalog → organization hierarchy."""

from __future__ import annotations

from typing import TYPE_CHECKING

from huron.core.security.rbac import PLATFORM, Role, Scope, ScopeType
from huron.pkg.errors import Conflict

if TYPE_CHECKING:
    import uuid
    from collections.abc import Iterable, Mapping, Sequence

    from huron.core.lake.organizations.configuration import AuthorizationConfig
    from huron.core.metastore.memory import MemoryState

__all__ = ["MemoryGrants"]


class MemoryGrants:
    """Grants in a :class:`MemoryState`."""

    def __init__(self, state: MemoryState) -> None:
        self._state = state

    async def roles_for_groups(self, groups: Iterable[str]) -> Sequence[tuple[Scope, Role]]:
        """Every ``(scope, role)`` granted to any of ``groups``."""
        wanted = set(groups)
        return sorted(
            {(scope, role) for scope, role, group in self._state.grants if group in wanted}
        )

    async def groups_for_scope(self, scope: Scope) -> Mapping[Role, Sequence[str]]:
        """Groups per role at exactly ``scope``."""
        found: dict[Role, list[str]] = {}
        for granted, role, group in sorted(self._state.grants):
            if granted == scope:
                found.setdefault(role, []).append(group)
        return found

    async def configuration(self) -> AuthorizationConfig | None:
        """Read the active authorization configuration, if bootstrap has run."""
        return self._state.authorization_config

    async def save_configuration(self, config: AuthorizationConfig) -> None:
        """Install a strictly newer authorization revision."""
        current = self._state.authorization_config
        if current and current.revision >= config.revision:
            raise Conflict("the authorization revision must increase")
        self._state.authorization_config = config

    async def platform_group_creator(self, group: str) -> str | None:
        """Return the actor who granted the platform role to this group."""
        return self._state.grants.get((PLATFORM, Role.PLATFORM_ADMIN, group))

    async def assignments(
        self, groups: Iterable[str], user_id: uuid.UUID | None, *, policy: str | None = None
    ) -> Sequence[tuple[Scope, Role, uuid.UUID | None]]:
        """Read direct and group roles with the owning organization of each catalog."""
        active = self._state.authorization_config
        if active and active.policy != policy:
            return []
        roles = set(await self.roles_for_groups(groups))
        if user_id:
            roles.update(await self.roles_for_user(user_id))
            if active and user_id == active.platform_admin_user_id:
                roles.add((PLATFORM, Role.PLATFORM_ADMIN))
        return [
            (
                scope,
                role,
                self._state.catalogs[scope.id].organization_id
                if scope.type is ScopeType.CATALOG
                and scope.id is not None
                and scope.id in self._state.catalogs
                else None,
            )
            for scope, role in sorted(roles)
        ]

    async def enclosing(self, scope: Scope) -> Sequence[Scope]:
        """``scope`` and its enclosing scopes, innermost first."""
        if scope.type is ScopeType.PLATFORM:
            return [PLATFORM]
        if scope.type is ScopeType.ORGANIZATION:
            return [scope, PLATFORM]
        assert scope.id is not None
        catalog = self._state.catalogs.get(scope.id)
        if catalog is None:
            return [scope, PLATFORM]
        return [scope, Scope.organization(catalog.organization_id), PLATFORM]

    async def replace(
        self, scope: Scope, role: Role, groups: Iterable[str], created_by: str
    ) -> tuple[list[str], list[str]]:
        """Make ``groups`` the exact set granted ``role`` at ``scope``."""
        wanted = set(groups)
        current = {g for s, r, g in self._state.grants if s == scope and r == role}
        for group in current - wanted:
            del self._state.grants[(scope, role, group)]
        for group in wanted - current:
            self._state.grants[(scope, role, group)] = created_by
        return sorted(wanted - current), sorted(current - wanted)

    async def delete_scope(self, scope: Scope) -> None:
        """Remove every grant at ``scope``."""
        for key in [key for key in self._state.grants if key[0] == scope]:
            del self._state.grants[key]
        self._state.user_grants = {key for key in self._state.user_grants if key[0] != scope}

    async def remember_user(self, user_id: uuid.UUID, issuer: str, subject: str) -> None:
        """Record a verified OIDC account."""
        self._state.users[user_id] = (issuer, subject)

    async def user_exists(self, user_id: uuid.UUID) -> bool:
        """Whether this user has signed in."""
        return user_id in self._state.users

    async def roles_for_user(self, user_id: uuid.UUID) -> list[tuple[Scope, Role]]:
        """Return direct assignments for an account."""
        return sorted((s, r) for s, r, u in self._state.user_grants if u == user_id)

    async def users_at(self, scope: Scope) -> list[tuple[Role, uuid.UUID]]:
        """Return direct assignments at one scope."""
        return sorted((r, u) for s, r, u in self._state.user_grants if s == scope)

    async def change_user_role(
        self, scope: Scope, role: Role, user_id: uuid.UUID, grant: bool
    ) -> bool:
        """Set or remove a single user grant."""
        key = (scope, role, user_id)
        existed = key in self._state.user_grants
        if grant:
            self._state.user_grants.add(key)
        else:
            self._state.user_grants.discard(key)
        return existed != grant
