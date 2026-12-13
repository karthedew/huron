"""The five fixed roles, the scopes they are granted at and their privileges."""

from __future__ import annotations

from enum import StrEnum
from typing import TYPE_CHECKING

from huron.core.security.rbac.privileges import Privilege

if TYPE_CHECKING:
    from collections.abc import Mapping

__all__ = [
    "CATALOG_ROLES",
    "ORGANIZATION_ROLES",
    "ROLE_PRIVILEGES",
    "Role",
    "ScopeType",
    "role_scope",
    "scope_types_of",
]


class ScopeType(StrEnum):
    """Where a grant applies."""

    PLATFORM = "platform"
    ORGANIZATION = "organization"
    CATALOG = "catalog"


class Role(StrEnum):
    """A fixed bundle of privileges granted to LDAP groups."""

    PLATFORM_ADMIN = "platform_admin"
    ORG_ADMIN = "org_admin"
    CATALOG_ADMIN = "catalog_admin"
    CONTRIBUTOR = "contributor"
    READER = "reader"


CATALOG_ROLES = (Role.CATALOG_ADMIN, Role.CONTRIBUTOR, Role.READER)
"""The roles granted on one catalog; at organization scope they hold in every catalog of it."""

ORGANIZATION_ROLES = (Role.ORG_ADMIN, *CATALOG_ROLES)
"""The roles granted at organization scope."""

_P = Privilege
_READER = frozenset({_P.ORGANIZATION_READ, _P.CATALOG_READ, _P.COLLECTION_READ, _P.AUDIT_READ})
_CONTRIBUTOR = _READER | {
    _P.COLLECTION_CREATE,
    _P.COLLECTION_WRITE_METADATA,
    _P.COLLECTION_DELETE_OWN,
}
_CATALOG_ADMIN = _CONTRIBUTOR | {
    _P.CATALOG_UPDATE,
    _P.CATALOG_GRANT_MEMBER,
    _P.SCHEMA_ASSIGN,
    _P.NAMESPACE_CREATE,
    _P.NAMESPACE_DELETE,
    _P.NAMESPACE_CONFIGURE,
    _P.COLLECTION_DELETE_ANY,
}
_ORG_ADMIN = _CATALOG_ADMIN | {
    _P.ORGANIZATION_UPDATE,
    _P.CATALOG_CREATE,
    _P.CATALOG_DELETE,
    _P.CATALOG_GRANT_ADMIN,
    _P.SCHEMA_PUBLISH,
}
_PLATFORM_ADMIN = frozenset(Privilege)

ROLE_PRIVILEGES: Mapping[Role, frozenset[Privilege]] = {
    Role.PLATFORM_ADMIN: _PLATFORM_ADMIN,
    Role.ORG_ADMIN: _ORG_ADMIN,
    Role.CATALOG_ADMIN: _CATALOG_ADMIN,
    Role.CONTRIBUTOR: _CONTRIBUTOR,
    Role.READER: _READER,
}

_ORGANIZATION_OR_CATALOG = frozenset({ScopeType.ORGANIZATION, ScopeType.CATALOG})

_SCOPES: Mapping[Role, frozenset[ScopeType]] = {
    Role.PLATFORM_ADMIN: frozenset({ScopeType.PLATFORM}),
    Role.ORG_ADMIN: frozenset({ScopeType.ORGANIZATION}),
    Role.CATALOG_ADMIN: _ORGANIZATION_OR_CATALOG,
    Role.CONTRIBUTOR: _ORGANIZATION_OR_CATALOG,
    Role.READER: _ORGANIZATION_OR_CATALOG,
}


def scope_types_of(role: Role) -> frozenset[ScopeType]:
    """The scope types ``role`` may be granted at.

    The catalog roles are granted on one catalog or on an organization, where they hold in every
    catalog of the organization, existing and future.
    """
    return _SCOPES[role]


def role_scope(role: Role) -> ScopeType:
    """The single grant scope for deployments with an explicit identity source."""
    if role is Role.PLATFORM_ADMIN:
        return ScopeType.PLATFORM
    if role is Role.CATALOG_ADMIN:
        return ScopeType.CATALOG
    return ScopeType.ORGANIZATION
