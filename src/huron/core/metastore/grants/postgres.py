"""PostgreSQL grants with the catalog → organization hierarchy."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING

from huron.core.lake.organizations.configuration import AuthorizationConfig
from huron.core.security.rbac import PLATFORM, Role, Scope, ScopeType
from huron.pkg.errors import Conflict

if TYPE_CHECKING:
    import uuid
    from collections.abc import Iterable, Mapping, Sequence

    from huron.core.metastore.rows import Db

__all__ = ["PostgresGrants"]


class PostgresGrants:
    """Grants in table ``huron.grants``."""

    def __init__(self, connection: Db) -> None:
        self._db = connection

    async def roles_for_groups(self, groups: Iterable[str]) -> Sequence[tuple[Scope, Role]]:
        """Every ``(scope, role)`` granted to any of ``groups``."""
        rows = await self._db.fetch(
            "select distinct scope_type, scope_id, role from huron.grants"
            " where ldap_group = any($1) order by scope_type, scope_id, role",
            list(groups),
        )
        return [(_scope(row["scope_type"], row["scope_id"]), Role(row["role"])) for row in rows]

    async def groups_for_scope(self, scope: Scope) -> Mapping[Role, Sequence[str]]:
        """Groups per role at exactly ``scope``."""
        rows = await self._db.fetch(
            "select role, ldap_group from huron.grants where scope_type = $1"
            " and scope_id is not distinct from $2 order by role, ldap_group",
            str(scope.type),
            scope.id,
        )
        found: dict[Role, list[str]] = {}
        for row in rows:
            found.setdefault(Role(row["role"]), []).append(row["ldap_group"])
        return found

    async def configuration(self) -> AuthorizationConfig | None:
        """Read the active authorization configuration, if bootstrap has run."""
        row = await self._db.fetchrow("select * from huron.authorization_config")
        if row is None:
            return None
        names = row["declared_names"]
        return AuthorizationConfig(
            revision=row["revision"],
            fingerprint=row["fingerprint"],
            platform_admin_group=row["platform_admin_group"],
            platform_admin_user_id=row["platform_admin_user_id"],
            policy=row["policy"],
            declared_names=None if names is None else tuple(names),
            owns_group=row["owns_group"],
        )

    async def save_configuration(self, config: AuthorizationConfig) -> None:
        """Install a strictly newer authorization revision."""
        saved = await self._db.fetchval(
            """insert into huron.authorization_config as active
               (singleton, revision, fingerprint, platform_admin_group, platform_admin_user_id,
                policy, declared_names, owns_group)
               values (true, $1, $2, $3, $4, $5, $6, $7)
               on conflict (singleton) do update set
                 revision = excluded.revision, fingerprint = excluded.fingerprint,
                 platform_admin_group = excluded.platform_admin_group,
                 platform_admin_user_id = excluded.platform_admin_user_id,
                 policy = excluded.policy, declared_names = excluded.declared_names,
                 owns_group = excluded.owns_group
               where active.revision < excluded.revision returning revision""",
            config.revision,
            config.fingerprint,
            config.platform_admin_group,
            config.platform_admin_user_id,
            config.policy,
            config.declared_names,
            config.owns_group,
        )
        if saved is None:
            raise Conflict("the authorization revision must increase")

    async def platform_group_creator(self, group: str) -> str | None:
        """Return the actor who granted the platform role to this group."""
        creator: str | None = await self._db.fetchval(
            "select created_by from huron.grants where scope_type = 'platform'"
            " and role = 'platform_admin' and ldap_group = $1",
            group,
        )
        return creator

    async def assignments(
        self, groups: Iterable[str], user_id: uuid.UUID | None, *, policy: str | None = None
    ) -> Sequence[tuple[Scope, Role, uuid.UUID | None]]:
        """Read direct and group roles with the owning organization of each catalog."""
        rows = await self._db.fetch(
            """with assignments as (
                select scope_type,scope_id,role from huron.grants where ldap_group=any($1)
                union
                select case when organization_id is not null then 'organization'
                            when catalog_id is not null then 'catalog' else 'platform' end,
                       coalesce(organization_id,catalog_id),role
                from huron.user_grants where user_id=$2
                union
                select 'platform', null, 'platform_admin' from huron.authorization_config
                where platform_admin_user_id=$2)
            select a.*, c.organization_id from assignments a
            left join huron.catalogs c on a.scope_type='catalog' and c.id=a.scope_id
            where not exists (select 1 from huron.authorization_config
                              where policy is distinct from $3::text)""",
            list(groups),
            user_id,
            policy,
        )
        return [
            (_scope(row["scope_type"], row["scope_id"]), Role(row["role"]), row["organization_id"])
            for row in rows
        ]

    async def enclosing(self, scope: Scope) -> Sequence[Scope]:
        """``scope`` and its enclosing scopes, innermost first."""
        if scope.type is ScopeType.PLATFORM:
            return [PLATFORM]
        if scope.type is ScopeType.ORGANIZATION:
            return [scope, PLATFORM]
        organization = await self._db.fetchval(
            "select organization_id from huron.catalogs where id = $1", scope.id
        )
        if organization is None:
            return [scope, PLATFORM]
        return [scope, Scope.organization(organization), PLATFORM]

    async def replace(
        self, scope: Scope, role: Role, groups: Iterable[str], created_by: str
    ) -> tuple[list[str], list[str]]:
        """Make ``groups`` the exact set granted ``role`` at ``scope``."""
        wanted = sorted(set(groups))
        removed = await self._db.fetch(
            "delete from huron.grants where scope_type = $1 and scope_id is not distinct from $2"
            " and role = $3 and not (ldap_group = any($4)) returning ldap_group",
            str(scope.type),
            scope.id,
            str(role),
            wanted,
        )
        added = await self._db.fetch(
            "insert into huron.grants (id, scope_type, scope_id, role, ldap_group, created_at,"
            " created_by) select gen_random_uuid(), $1, $2, $3, g, $5, $6 from unnest($4::text[]) g"
            " on conflict do nothing returning ldap_group",
            str(scope.type),
            scope.id,
            str(role),
            wanted,
            datetime.now(UTC),
            created_by,
        )
        return sorted(r["ldap_group"] for r in added), sorted(r["ldap_group"] for r in removed)

    async def delete_scope(self, scope: Scope) -> None:
        """Remove every grant at ``scope``."""
        await self._db.execute(
            "delete from huron.grants where scope_type = $1 and scope_id is not distinct from $2",
            str(scope.type),
            scope.id,
        )
        await self._db.execute(
            "delete from huron.user_grants where " + _USER_SCOPE, *_target_ids(scope)
        )

    async def remember_user(self, user_id: uuid.UUID, issuer: str, subject: str) -> None:
        """Record a verified OIDC account."""
        await self._db.execute(
            "insert into huron.users (id, issuer, subject) values ($1,$2,$3)"
            " on conflict (issuer,subject) do nothing",
            user_id,
            issuer,
            subject,
        )

    async def user_exists(self, user_id: uuid.UUID) -> bool:
        """Whether this user has signed in."""
        return bool(await self._db.fetchval("select 1 from huron.users where id=$1", user_id))

    async def roles_for_user(self, user_id: uuid.UUID) -> list[tuple[Scope, Role]]:
        """Return direct assignments for an account."""
        rows = await self._db.fetch(
            "select organization_id, catalog_id, role from huron.user_grants where user_id=$1",
            user_id,
        )
        return [
            (_user_scope(row["organization_id"], row["catalog_id"]), Role(row["role"]))
            for row in rows
        ]

    async def users_at(self, scope: Scope) -> list[tuple[Role, uuid.UUID]]:
        """Return direct assignments at one scope."""
        rows = await self._db.fetch(
            "select role,user_id from huron.user_grants where "
            + _USER_SCOPE
            + " order by role,user_id",
            *_target_ids(scope),
        )
        return [(Role(row["role"]), row["user_id"]) for row in rows]

    async def change_user_role(
        self, scope: Scope, role: Role, user_id: uuid.UUID, grant: bool
    ) -> bool:
        """Set or remove a single user grant."""
        sql = (
            "insert into huron.user_grants (organization_id,catalog_id,role,user_id)"
            " values ($1,$2,$3,$4)"
            " on conflict do nothing returning 1"
            if grant
            else "delete from huron.user_grants where "
            + _USER_SCOPE
            + " and role=$3 and user_id=$4 returning 1"
        )
        return bool(await self._db.fetchval(sql, *_target_ids(scope), str(role), user_id))


_USER_SCOPE = "organization_id is not distinct from $1 and catalog_id is not distinct from $2"


def _target_ids(scope: Scope) -> tuple[uuid.UUID | None, uuid.UUID | None]:
    return (
        scope.id if scope.type is ScopeType.ORGANIZATION else None,
        scope.id if scope.type is ScopeType.CATALOG else None,
    )


def _user_scope(organization_id: uuid.UUID | None, catalog_id: uuid.UUID | None) -> Scope:
    if organization_id is not None:
        return Scope.organization(organization_id)
    return Scope.catalog(catalog_id) if catalog_id is not None else PLATFORM


def _scope(scope_type: str, scope_id: uuid.UUID | None) -> Scope:
    return Scope(ScopeType(scope_type), scope_id)
