"""Shared synthetic records for contract tests and isolated retrieval trials."""

import uuid
from typing import Any

from huron.core.lake.catalogs.models import Catalog
from huron.core.lake.collections.models import Collection, State
from huron.core.lake.namespaces.models import Namespace
from huron.core.lake.organizations.models import Organization
from huron.core.lake.schemas.models import SchemaEntry
from huron.core.lake.transaction import UnitOfWork
from huron.pkg.identifiers import new_id
from tests.support.clock import START


def organization(name: str = "helio") -> Organization:
    """Build one organization."""
    return Organization(new_id(), name, name.title(), "", 1, START, "test")


def schema(
    org: uuid.UUID | None = None,
    name: str = "huron-base",
    version: int = 1,
    extends: uuid.UUID | None = None,
) -> SchemaEntry:
    """Build an immutable schema version."""
    return SchemaEntry(new_id(), org, name, version, extends, {"type": "object"}, START, "test")


def catalog(org: Organization, schema_id: uuid.UUID, name: str = "heliophysics") -> Catalog:
    """Select the catalog's initial schema."""
    return Catalog(new_id(), org.id, name, name, "", schema_id, 1, START, "test")


def namespace(
    cat: Catalog, path: str, parent: Namespace | None = None, allowed: bool = True
) -> Namespace:
    """Build one namespace in a catalog."""
    return Namespace(
        new_id(),
        cat.id,
        None if parent is None else parent.id,
        path.rsplit(".", 1)[-1],
        path,
        allowed,
        1,
        START,
        "test",
    )


def collection(
    cat: Catalog,
    ns: Namespace,
    name: str,
    *,
    state: State = State.ACTIVE,
    metadata: dict[str, Any] | None = None,
) -> Collection:
    """Build a collection at the given state and revision one."""
    return Collection(
        id=new_id(),
        catalog_id=cat.id,
        namespace_id=ns.id,
        name=name,
        identifier=f"{cat.name}.{ns.path}.{name}",
        state=state,
        version=1,
        metadata=metadata or {"title": name},
        schema_override=None,
        created_at=START,
        created_by="test",
        updated_at=START,
    )


async def tree(uow: UnitOfWork) -> tuple[Organization, Catalog, Namespace]:
    """Seed an organization, a base schema, a catalog and one namespace."""
    org = organization()
    base = schema()
    cat = catalog(org, base.id)
    ns = namespace(cat, "solar-wind")
    async with uow.transaction() as tx:
        await tx.schemas.insert(base)
        await tx.organizations.insert(org)
        await tx.catalogs.insert(cat)
        await tx.namespaces.insert(ns)
    return org, cat, ns
