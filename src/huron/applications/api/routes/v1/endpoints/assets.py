"""Local asset descriptions, field mappings and relationship assertions."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel

from huron.applications.api.authorization import ActorDep
from huron.applications.api.dependencies import LakeDep
from huron.applications.api.routes.pagination import Cursor, HierarchyLimit
from huron.applications.api.routes.v1.schema.assets import (
    AssetOut,
    CollectionAssetIn,
    MappingIn,
    MappingOut,
    NativeAssetIn,
    RelationshipIn,
    RelationshipOut,
)
from huron.applications.api.routes.v1.schema.common import Page

__all__ = ["router"]


async def prevent_caching(response: Response) -> None:
    """Require a fresh visibility check on each read."""
    response.headers["Cache-Control"] = "private, no-store"


router = APIRouter(tags=["assets"], dependencies=[Depends(prevent_caching)])


class AssetLocationOut(BaseModel):
    """Current local address of the original parent."""

    catalog: str
    path: str


@router.get("/assets/{asset_id}/location")
async def asset_location(asset_id: UUID, actor: ActorDep, lake: LakeDep) -> AssetLocationOut:
    """Resolve an asset link without exposing hidden parents."""
    catalog, path = await lake.assets.location(actor, asset_id)
    return AssetLocationOut(catalog=catalog, path=path)


@router.get("/assets/{asset_id}/relationships")
async def list_relationships(
    asset_id: UUID,
    actor: ActorDep,
    lake: LakeDep,
    limit: HierarchyLimit = 20,
    cursor: Cursor = None,
) -> Page[RelationshipOut]:
    """List incoming and outgoing assertions visible at both ends."""
    page = await lake.assets.relationships(actor, asset_id, limit, cursor)
    return Page(
        items=[RelationshipOut.model_validate(row.as_dict()) for row in page.items],
        next_cursor=page.next_cursor,
    )


@router.get("/schemas/{schema_id}/mappings")
async def list_mappings(
    schema_id: UUID,
    actor: ActorDep,
    lake: LakeDep,
    limit: HierarchyLimit = 20,
    cursor: Cursor = None,
) -> Page[MappingOut]:
    """List the mappings for this schema version, latest first."""
    page = await lake.schemas.mappings(actor, schema_id, limit, cursor)
    return Page(
        items=[MappingOut.model_validate(row.as_dict()) for row in page.items],
        next_cursor=page.next_cursor,
    )


@router.get("/catalogs/{catalog}/namespaces/{path}/assets")
async def list_assets(
    catalog: str,
    path: str,
    actor: ActorDep,
    lake: LakeDep,
    limit: HierarchyLimit = 20,
    cursor: Cursor = None,
) -> Page[AssetOut]:
    """List visible local descriptions in this namespace."""
    page = await lake.assets.listing(actor, catalog, path, limit, cursor)
    return Page(
        items=[AssetOut.model_validate(row.as_dict()) for row in page.items],
        next_cursor=page.next_cursor,
    )


@router.post("/schemas/{schema_id}/mappings", status_code=status.HTTP_201_CREATED)
async def publish_mapping(
    schema_id: UUID, body: MappingIn, actor: ActorDep, lake: LakeDep
) -> MappingOut:
    """Publish a field mapping for one version of a descriptive schema."""
    mapping = await lake.schemas.publish_mapping(
        actor, schema_id, body.fields, expected_version=body.expected_version
    )
    return MappingOut.model_validate(mapping.as_dict())


@router.get("/mappings/{mapping_id}")
async def get_mapping(mapping_id: UUID, actor: ActorDep, lake: LakeDep) -> MappingOut:
    """Read the exact field mapping by ID."""
    mapping = await lake.schemas.mapping(actor, mapping_id)
    return MappingOut.model_validate(mapping.as_dict())


@router.post("/collections/{collection_id}/assets", status_code=status.HTTP_201_CREATED)
async def describe_collection(
    collection_id: UUID, body: CollectionAssetIn, actor: ActorDep, lake: LakeDep
) -> AssetOut:
    """Capture the metadata of a settled collection at the specified version."""
    asset = await lake.assets.describe_collection(
        actor, collection_id, body.expected_version, body.mapping_id, body.level
    )
    return AssetOut.model_validate(asset.as_dict())


@router.post("/catalogs/{catalog}/namespaces/{path}/assets", status_code=status.HTTP_201_CREATED)
async def describe_native(
    catalog: str, path: str, body: NativeAssetIn, actor: ActorDep, lake: LakeDep
) -> AssetOut:
    """Record an Icechunk or Iceberg description without contacting Polaris."""
    asset = await lake.assets.describe_native(
        actor,
        catalog,
        path,
        namespace_id=body.namespace_id,
        revision=body.revision,
        kind=body.kind,
        reference=body.reference,
        mapping_id=body.mapping_id,
        level=body.level,
        metadata=body.metadata,
    )
    return AssetOut.model_validate(asset.as_dict())


@router.get("/assets/{asset_id}")
async def get_asset(asset_id: UUID, actor: ActorDep, lake: LakeDep) -> AssetOut:
    """Read one local description if its source remains visible."""
    asset = await lake.assets.get(actor, asset_id)
    return AssetOut.model_validate(asset.as_dict())


@router.post("/relationships", status_code=status.HTTP_201_CREATED)
async def assert_relationship(
    body: RelationshipIn, actor: ActorDep, lake: LakeDep
) -> RelationshipOut:
    """Record evidence for a relationship between two visible assets."""
    view = await lake.assets.relate(
        actor, body.source_id, body.target_id, body.relation, body.evidence
    )
    return RelationshipOut.model_validate(view.as_dict())


@router.get("/relationships/{relationship_id}")
async def get_relationship(
    relationship_id: UUID, actor: ActorDep, lake: LakeDep
) -> RelationshipOut:
    """Read an assertion only if both assets remain visible."""
    view = await lake.assets.relationship(actor, relationship_id)
    return RelationshipOut.model_validate(view.as_dict())
