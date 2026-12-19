"""Lookups every area shares: visible objects by name, version checks and paging."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from huron.core.lake.errors import VersionConflict
from huron.core.security.rbac import PLATFORM, Authorizer, Privilege, Scope
from huron.pkg.errors import NotFound
from huron.pkg.paging import CursorValue, Page, decode_cursor, encode_cursor

if TYPE_CHECKING:
    import uuid
    from collections.abc import Callable, Sequence

    from huron.core.lake.catalogs.models import Catalog
    from huron.core.lake.collections.models import Collection, CollectionView
    from huron.core.lake.namespaces.models import Namespace
    from huron.core.lake.organizations.models import Organization
    from huron.core.lake.transaction import Transaction
    from huron.core.security.rbac import Actor

__all__ = [
    "check_version",
    "collection_view",
    "cursor_value",
    "find_catalog",
    "find_collection",
    "find_namespace",
    "find_organization",
    "locked_catalog",
    "locked_namespace",
    "locked_organization",
    "page_of",
    "protect",
    "visible_organization_id",
]


async def find_organization(
    tx: Transaction, authz: Authorizer, actor: Actor, name: str
) -> Organization:
    """The organization named ``name`` if the actor may see it; otherwise :class:`NotFound`."""
    organization = await tx.organizations.get_by_name(name)
    await visible_organization_id(authz, actor, name, organization.id if organization else None)
    assert organization is not None
    return organization


async def visible_organization_id(
    authz: Authorizer, actor: Actor, name: str, organization_id: uuid.UUID | None
) -> uuid.UUID:
    """Return the ID if visible. Hide missing and inaccessible organizations alike."""
    if organization_id is None or not await authz.can_see_organization(actor, organization_id):
        raise NotFound(f"organization {name!r} not found", {"organization": name})
    return organization_id


async def find_catalog(tx: Transaction, authz: Authorizer, actor: Actor, name: str) -> Catalog:
    """The catalog named ``name`` if the actor may see it; otherwise :class:`NotFound`."""
    catalog = await tx.catalogs.get_by_name(name)
    if catalog is None or not await authz.can_see_catalog(actor, catalog.id):
        raise NotFound(f"catalog {name!r} not found", {"catalog": name})
    return catalog


async def find_namespace(tx: Transaction, catalog: Catalog, path: str) -> Namespace:
    """The namespace at ``path`` in ``catalog``; otherwise :class:`NotFound`."""
    namespace = await tx.namespaces.get_by_path(catalog.id, path)
    if namespace is None:
        raise NotFound(
            f"namespace {catalog.name}.{path} not found", {"namespace": f"{catalog.name}.{path}"}
        )
    return namespace


async def protect(
    tx: Transaction,
    organization_id: uuid.UUID | None = None,
    catalog_id: uuid.UUID | None = None,
    *,
    exclusive: bool = False,
) -> None:
    """Hold the grant scopes through commit. Only the scope being changed is exclusive."""
    assert catalog_id is None or organization_id is not None
    await tx.lock_authority(PLATFORM, exclusive=exclusive and organization_id is None)
    if organization_id is not None:
        await tx.lock_authority(
            Scope.organization(organization_id), exclusive=exclusive and catalog_id is None
        )
    if catalog_id is not None:
        await tx.lock_authority(Scope.catalog(catalog_id), exclusive=exclusive)


async def locked_organization(
    tx: Transaction, actor: Actor, name: str, *, tagged: bool = False, exclusive: bool = False
) -> tuple[Organization, Authorizer]:
    """Lock the original organization and return a fresh authorizer for its grant scopes."""
    original = await find_organization(tx, Authorizer(tx.grants), actor, name)
    await tx.lock_organization(original.id)
    await protect(tx, original.id, exclusive=exclusive)
    authz = Authorizer(tx.grants)
    current = await find_organization(tx, authz, actor, name)
    if current.id != original.id:
        if tagged:
            raise VersionConflict(current.version)
        raise NotFound(f"organization {name!r} not found", {"organization": name})
    return current, authz


async def locked_catalog(
    tx: Transaction, actor: Actor, name: str, privilege: Privilege, *, tagged: bool = False
) -> Catalog:
    """Lock the original catalog and authorize the operation against its current state."""
    original = await find_catalog(tx, Authorizer(tx.grants), actor, name)
    current, authz = await _lock_and_read(tx, actor, original, privilege)
    if current.id != original.id or current.organization_id != original.organization_id:
        if tagged:
            raise VersionConflict(current.version)
        raise NotFound(f"catalog {name!r} not found", {"catalog": name})
    await authz.require(actor, privilege, Scope.catalog(current.id))
    return current


async def locked_namespace(
    tx: Transaction,
    actor: Actor,
    name: str,
    path: str,
    privilege: Privilege,
    *,
    tagged: bool = False,
) -> tuple[Catalog, Namespace]:
    """Keep the original namespace and parent IDs across the catalog lock."""
    authz = Authorizer(tx.grants)
    original = await find_catalog(tx, authz, actor, name)
    await authz.require(actor, privilege, Scope.catalog(original.id))
    before = await find_namespace(tx, original, path)
    catalog, fresh = await _lock_and_read(tx, actor, original, privilege)
    current = await find_namespace(tx, catalog, path)
    if (
        catalog.id != original.id
        or catalog.organization_id != original.organization_id
        or current.id != before.id
        or current.parent_id != before.parent_id
    ):
        if tagged:
            raise VersionConflict(current.version)
        raise NotFound(f"namespace {name}.{path} not found", {"namespace": f"{name}.{path}"})
    await fresh.require(actor, privilege, Scope.catalog(catalog.id))
    return catalog, current


async def find_collection(
    tx: Transaction,
    authz: Authorizer,
    actor: Actor,
    *,
    collection_id: uuid.UUID | None = None,
    identifier: str | None = None,
    lock: bool = False,
) -> tuple[Collection, Catalog]:
    """A collection the actor may see, by id or identifier; drafts need ``COLLECTION_CREATE``."""
    found = await _load_collection(tx, collection_id, identifier, lock)
    missing = NotFound("collection not found", {"collection": str(collection_id or identifier)})
    if found is None:
        raise missing
    catalog = await tx.catalogs.get(found.catalog_id)
    if catalog is None or not await authz.can_see_catalog(actor, catalog.id):
        raise missing
    if not found.settled and not await authz.holds(
        actor, Privilege.COLLECTION_CREATE, Scope.catalog(catalog.id)
    ):
        raise missing
    return found, catalog


async def collection_view(
    tx: Transaction,
    collection: Collection,
    catalog: Catalog,
    problems: Sequence[dict[str, str]] = (),
) -> CollectionView:
    """Assemble the API view of a collection."""
    view = (await tx.collections.views(catalog, [collection]))[0]
    return replace(view, problems=list(problems)) if problems else view


def check_version(current: int, expected: int) -> None:
    """Raise :class:`VersionConflict` unless ``expected`` is ``current``."""
    if current != expected:
        raise VersionConflict(current)


def cursor_value(cursor: str | None) -> CursorValue:
    """The single sort-key value carried by ``cursor``, or ``None`` without one."""
    if cursor is None:
        return None
    values = decode_cursor(cursor)
    return values[0] if values else None


def page_of[T](rows: Sequence[T], limit: int, key: Callable[[T], CursorValue]) -> Page[T]:
    """Turn ``limit + 1`` fetched rows into a page and its next cursor."""
    if len(rows) <= limit:
        return Page(tuple(rows), None)
    items = tuple(rows[:limit])
    return Page(items, encode_cursor([key(items[-1])]))


async def _lock_and_read(
    tx: Transaction, actor: Actor, original: Catalog, privilege: Privilege
) -> tuple[Catalog, Authorizer]:
    grant = privilege in {Privilege.CATALOG_GRANT_ADMIN, Privilege.CATALOG_GRANT_MEMBER}
    if not grant:
        await tx.lock_catalog(original.id)
    await protect(
        tx,
        original.organization_id,
        original.id,
        exclusive=grant or privilege is Privilege.CATALOG_DELETE,
    )
    authz = Authorizer(tx.grants)
    return await find_catalog(tx, authz, actor, original.name), authz


async def _load_collection(
    tx: Transaction, collection_id: uuid.UUID | None, identifier: str | None, lock: bool
) -> Collection | None:
    if collection_id is None:
        found = await tx.collections.get_by_identifier(str(identifier))
        if found is None or not lock:
            return found
        collection_id = found.id
    return await (tx.collections.lock if lock else tx.collections.get)(collection_id)
