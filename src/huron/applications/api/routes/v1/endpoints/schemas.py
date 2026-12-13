"""The schema registry's platform scope and entry reads."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, status

from huron.applications.api.authorization import ActorDep
from huron.applications.api.dependencies import LakeDep, RuntimeDep
from huron.applications.api.routes.pagination import Cursor, Limit
from huron.applications.api.routes.v1.schema.common import Page, page_of
from huron.applications.api.routes.v1.schema.schemas import SchemaIn, SchemaOut
from huron.core.lake.schemas.changes import Comparison, SchemaPreview

__all__ = ["router"]

router = APIRouter(tags=["schemas"])


@router.get("/platform/schemas")
async def list_platform_schemas(
    actor: ActorDep,
    lake: LakeDep,
    cursor: Cursor = None,
    limit: Limit = None,
    name: str | None = None,
    latest: bool = False,
) -> Page[SchemaOut]:
    """Platform-scoped registry entries."""
    page = await lake.schemas.list(actor, None, cursor, limit, name=name, latest=latest)
    return page_of(SchemaOut, [e.as_dict() for e in page.items], page.next_cursor)


@router.post("/platform/schemas", status_code=status.HTTP_201_CREATED)
async def publish_platform_schema(body: SchemaIn, actor: ActorDep, lake: LakeDep) -> SchemaOut:
    """Publish the next version of a platform schema."""
    entry = await lake.schemas.publish(
        actor,
        None,
        body.name,
        body.extends_id,
        body.document,
        expected_version=body.expected_version,
    )
    return SchemaOut.model_validate(entry.as_dict())


@router.post("/platform/schemas/preview")
async def preview_platform_schema(body: SchemaIn, actor: ActorDep, lake: LakeDep) -> SchemaPreview:
    """Preview a platform version and the direct uses of its predecessor."""
    return await lake.schemas.preview(
        actor,
        None,
        body.name,
        body.extends_id,
        body.document,
        expected_version=body.expected_version,
    )


@router.get("/schemas/{schema_id}")
async def get_schema(schema_id: uuid.UUID, actor: ActorDep, lake: LakeDep) -> SchemaOut:
    """One registry entry."""
    entry = await lake.schemas.get(actor, schema_id)
    return SchemaOut.model_validate(entry.as_dict())


@router.get("/schemas/{schema_id}/resolved")
async def get_resolved_schema(
    schema_id: uuid.UUID, actor: ActorDep, runtime: RuntimeDep
) -> dict[str, Any]:
    """The entry composed with everything it extends."""
    return await runtime.lake.schemas.resolved(actor, schema_id, cache=runtime.cache)


@router.post("/platform/schemas/validate")
async def validate_platform_schema(
    body: SchemaIn, actor: ActorDep, lake: LakeDep
) -> dict[str, object]:
    """Check publication rules without saving a registry version."""
    return await lake.schemas.validate(actor, None, body.name, body.extends_id, body.document)


@router.get("/schemas/{schema_id}/changes")
async def schema_changes(
    schema_id: uuid.UUID, actor: ActorDep, lake: LakeDep, previous: uuid.UUID | None = None
) -> Comparison:
    """Compare resolved fields with a previous version in the same registry."""
    return await lake.schemas.changes(actor, schema_id, previous)
