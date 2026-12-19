"""Record descriptions and verify both sides of every relationship."""

from __future__ import annotations

import re
from copy import deepcopy
from typing import TYPE_CHECKING, Any
from uuid import UUID

from huron.core.lake.assets.models import Asset, Relationship, RelationshipView
from huron.core.lake.audit import Action, AuditWriter, ObjectType
from huron.core.lake.collections.errors import MetadataInvalid
from huron.core.lake.collections.metadata import check_metadata
from huron.core.lake.errors import VersionConflict
from huron.core.lake.lookups import (
    check_version,
    find_catalog,
    find_collection,
    find_namespace,
    locked_catalog,
    locked_namespace,
)
from huron.core.lake.pages import visible_page
from huron.core.lake.provision.records import current_binding
from huron.core.lake.schemas.registry import visible_mapping
from huron.core.security.rbac import PLATFORM, Authorizer, Privilege, Scope
from huron.pkg.errors import Conflict, Invalid, NotFound
from huron.pkg.identifiers import new_id
from huron.schema.naming import check_segment, namespace_identifier
from huron.schema.validator import Validator, problems_context

if TYPE_CHECKING:
    from huron.core.lake.assets.models import NativeKind, Relation
    from huron.core.lake.catalogs.models import Catalog
    from huron.core.lake.schemas.registry import SchemaResolver
    from huron.core.lake.transaction import Transaction, UnitOfWork
    from huron.core.security.rbac import Actor
    from huron.pkg.clock import Clock
    from huron.pkg.paging import Page

__all__ = ["Assets"]

_MISSING = "asset or relationship not found"


class Assets:
    """Preserve immutable evidence without reading, modifying or authorizing native data."""

    def __init__(self, uow: UnitOfWork, clock: Clock, resolver: SchemaResolver) -> None:
        self._uow = uow
        self._clock = clock
        self._resolver = resolver

    async def location(self, actor: Actor, asset_id: UUID) -> tuple[str, str]:
        """Resolve the original namespace for a visible description."""
        async with self._uow.transaction(snapshot=True) as tx:
            row = await _visible(tx, Authorizer(tx.grants), actor, asset_id)
            catalog = await tx.catalogs.get(row.catalog_id)
            ns = await tx.namespaces.get(row.namespace_id)
            assert catalog is not None and ns is not None
            return catalog.name, ns.path

    async def listing(
        self, actor: Actor, catalog: str, path: str, limit: int | None, cursor: str | None
    ) -> Page[Asset]:
        """List current local descriptions without contacting a native service."""
        check_segment(catalog)
        namespace_identifier(f"{catalog}.{path}")
        async with self._uow.transaction(snapshot=True) as tx:
            owner = await find_catalog(tx, Authorizer(tx.grants), actor, catalog)
            ns = await find_namespace(tx, owner, path)
            link = await current_binding(tx, ns)

            async def visible(row: Asset) -> Asset:
                if row.catalog_id != owner.id or not await _current(tx, row):
                    raise NotFound(_MISSING)
                return row

            return await visible_page(
                "assets:" + link.fingerprint(),
                limit,
                cursor,
                lambda before, size: tx.assets.descriptions(ns.id, before, size),
                visible,
            )

    async def relationships(
        self, actor: Actor, asset_id: UUID, limit: int | None, cursor: str | None
    ) -> Page[RelationshipView]:
        """List assertions whose two endpoints and original mappings remain visible."""
        async with self._uow.transaction(snapshot=True) as tx:
            await _visible(tx, Authorizer(tx.grants), actor, asset_id)

            async def visible(edge: Relationship) -> RelationshipView:
                return await _view(tx, actor, edge, writing=False)

            return await visible_page(
                "edges:" + str(asset_id),
                limit,
                cursor,
                lambda before, size: tx.assets.edges(asset_id, before, size),
                visible,
            )

    async def describe_collection(
        self,
        actor: Actor,
        collection_id: UUID,
        expected_version: int,
        mapping_id: UUID,
        level: str,
    ) -> Asset:
        """Capture a settled version with its descriptive schema and metadata."""
        async with self._uow.transaction() as tx:
            _, original = await find_collection(
                tx, Authorizer(tx.grants), actor, collection_id=collection_id
            )
            catalog = await locked_catalog(tx, actor, original.name, Privilege.CATALOG_UPDATE)
            item, _ = await find_collection(
                tx, Authorizer(tx.grants), actor, collection_id=collection_id, lock=True
            )
            check_version(item.version, expected_version)
            if not item.settled:
                raise Conflict("activate the collection before describing it")
            mapping = await visible_mapping(tx, actor, mapping_id)
            if mapping.schema_id != (item.schema_id or catalog.schema_id):
                raise Invalid("select a mapping for the collection's schema")
            record = Asset(
                new_id(),
                catalog.id,
                item.namespace_id,
                "collection",
                level,
                str(item.id),
                item.version,
                mapping.id,
                deepcopy(item.metadata),
                self._clock.now(),
                actor.subject,
            )
            return await self._insert(tx, actor, catalog, record)

    async def describe_native(
        self,
        actor: Actor,
        catalog: str,
        path: str,
        *,
        namespace_id: UUID,
        revision: int,
        kind: NativeKind,
        reference: str,
        mapping_id: UUID,
        level: str,
        metadata: dict[str, Any],
    ) -> Asset:
        """Record a local description under an exact namespace claim."""
        async with self._uow.transaction() as tx:
            owner, namespace = await locked_namespace(
                tx, actor, catalog, path, Privilege.CATALOG_UPDATE, tagged=True
            )
            binding = await tx.bindings.get(owner.id, namespace.id)
            if namespace.id != namespace_id or binding.revision != revision:
                raise VersionConflict(binding.revision)
            if binding.target is None:
                raise Conflict("link the namespace before describing a native asset")
            if kind not in ("icechunk", "iceberg") or not re.fullmatch(
                r"[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,255}", reference
            ):
                raise Invalid(
                    "supply a native kind and an opaque reference of at most 256 characters"
                )
            mapping = await visible_mapping(tx, actor, mapping_id)
            await self._resolver.for_assignment(
                tx.schemas, owner.organization_id, mapping.schema_id
            )
            schema = await self._resolver.resolve(tx.schemas, mapping.schema_id)
            document = deepcopy(check_metadata(metadata))
            if problems := Validator(schema).validate(document):
                raise MetadataInvalid(
                    "metadata does not satisfy the schema", problems_context(problems)
                )
            record = Asset(
                new_id(),
                owner.id,
                namespace.id,
                kind,
                level,
                reference,
                binding.revision,
                mapping.id,
                document,
                self._clock.now(),
                actor.subject,
            )
            return await self._insert(tx, actor, owner, record)

    async def get(self, actor: Actor, asset_id: UUID) -> Asset:
        """Show a local description if the original source remains visible."""
        async with self._uow.transaction(snapshot=True) as tx:
            return await _visible(tx, Authorizer(tx.grants), actor, asset_id)

    async def relate(
        self, actor: Actor, source_id: UUID, target_id: UUID, relation: Relation, evidence: str
    ) -> RelationshipView:
        """Assert a relationship under current authority over both catalogs."""
        if source_id == target_id or relation not in ("derived_from", "equivalent", "related"):
            raise Invalid("select a valid relationship between two different assets")
        if not evidence.strip() or len(evidence) > 4096 or not evidence.isprintable():
            raise Invalid("supply evidence of at most 4096 printable characters")
        async with self._uow.transaction() as tx:
            await _lock_endpoints(tx, actor, source_id, target_id)
            edge = Relationship(
                new_id(), source_id, target_id, relation, evidence, self._clock.now(), actor.subject
            )
            view = await _view(tx, actor, edge, writing=True)
            await tx.assets.insert_relationship(edge)
            # A catalog log alone cannot authorize disclosure of a cross-catalog relationship.
            await AuditWriter(tx.audit, self._clock).record(
                actor, Action.RELATIONSHIP_ASSERT, ObjectType.RELATIONSHIP, edge.id
            )
            return view

    async def relationship(self, actor: Actor, relationship_id: UUID) -> RelationshipView:
        """Hide the assertion and evidence together if either endpoint is unavailable."""
        async with self._uow.transaction(snapshot=True) as tx:
            edge = await tx.assets.get_relationship(relationship_id)
            if edge is None:
                raise NotFound(_MISSING)
            return await _view(tx, actor, edge, writing=False)

    async def _insert(self, tx: Transaction, actor: Actor, catalog: Catalog, asset: Asset) -> Asset:
        if not asset.level.strip() or not asset.level.isprintable() or len(asset.level) > 128:
            raise Invalid("supply a processing level of at most 128 printable characters")
        await tx.assets.insert_asset(asset)
        await AuditWriter(tx.audit, self._clock).record(
            actor,
            Action.ASSET_DESCRIBE,
            ObjectType.ASSET,
            asset.id,
            catalog_id=catalog.id,
            organization_id=catalog.organization_id,
        )
        return asset


async def _current(tx: Transaction, asset: Asset) -> bool:
    if asset.kind == "collection":
        item = await tx.collections.get(UUID(asset.reference))
        return (
            item is not None
            and item.settled
            and item.catalog_id == asset.catalog_id
            and item.namespace_id == asset.namespace_id
        )
    binding = await tx.bindings.get(asset.catalog_id, asset.namespace_id)
    return binding.target is not None and binding.revision == asset.revision


async def _visible(tx: Transaction, authz: Authorizer, actor: Actor, asset_id: UUID) -> Asset:
    asset = await tx.assets.get_asset(asset_id)
    if asset is None or not await authz.can_see_catalog(actor, asset.catalog_id):
        raise NotFound(_MISSING)
    if not await _current(tx, asset):
        raise NotFound(_MISSING)
    return asset


async def _lock_endpoints(tx: Transaction, actor: Actor, source_id: UUID, target_id: UUID) -> None:
    """Lock catalogs by ID, then platform, organizations by ID and catalogs by ID."""
    authz = Authorizer(tx.grants)
    source = await _visible(tx, authz, actor, source_id)
    target = await _visible(tx, authz, actor, target_id)
    ids = sorted({source.catalog_id, target.catalog_id})
    organizations = set()
    for catalog_id in ids:
        await tx.lock_catalog(catalog_id)
        catalog = await tx.catalogs.get(catalog_id)
        if catalog is None:
            raise NotFound(_MISSING)
        organizations.add(catalog.organization_id)
    await tx.lock_authority(PLATFORM)
    for organization_id in sorted(organizations):
        await tx.lock_authority(Scope.organization(organization_id))
    for catalog_id in ids:
        await tx.lock_authority(Scope.catalog(catalog_id))


async def _view(
    tx: Transaction, actor: Actor, edge: Relationship, *, writing: bool
) -> RelationshipView:
    authz = Authorizer(tx.grants)
    source = await _visible(tx, authz, actor, edge.source_id)
    target = await _visible(tx, authz, actor, edge.target_id)
    if writing:
        for catalog_id in {source.catalog_id, target.catalog_id}:
            await authz.require(actor, Privilege.CATALOG_UPDATE, Scope.catalog(catalog_id))
    return RelationshipView(
        edge,
        await visible_mapping(tx, actor, source.mapping_id),
        await visible_mapping(tx, actor, target.mapping_id),
    )
