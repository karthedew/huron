"""Live, permission-filtered native metadata. No credential vending."""

from typing import Annotated

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel, ConfigDict

from huron.applications.api.authorization import ActorDep
from huron.applications.api.dependencies import RuntimeDep
from huron.applications.api.routes.v1.schema.common import Page
from huron.core.lake.native import BrowseKind

__all__ = ["Detail", "Listing", "NativeDetailOut", "NativeName", "detail", "listing", "router"]

router = APIRouter(prefix="/catalogs/{catalog}/native", tags=["native metadata"])


class NativeName(BaseModel):
    """One visible direct child."""

    name: str


class NativeDetailOut(NativeName):
    """Reviewed native fields. Long integer identifiers use decimal strings."""

    model_config = ConfigDict(from_attributes=True)
    table_uuid: str | None = None
    format_version: int | None = None
    current_schema_id: int | None = None
    last_updated_ms: str | None = None
    current_snapshot_id: str | None = None


class Listing(BaseModel):
    """Native children in ascending name order. Repeat the same parameters to continue."""

    model_config = ConfigDict(extra="forbid")
    kind: BrowseKind
    path: str | None = None
    limit: int = 20
    cursor: str | None = None


class Detail(BaseModel):
    """An exact native name, separate from the dotted local path."""

    model_config = ConfigDict(extra="forbid")
    kind: BrowseKind
    name: str
    path: str | None = None


@router.get("")
async def listing(
    catalog: str,
    query: Annotated[Listing, Query()],
    actor: ActorDep,
    runtime: RuntimeDep,
    response: Response,
) -> Page[NativeName]:
    """List approved namespace children, Iceberg tables or Icechunk repositories."""
    page = await runtime.native.listing(
        actor, catalog, query.path, query.kind, query.limit, query.cursor
    )
    response.headers["Cache-Control"] = "private, no-store"
    return Page(items=[NativeName(name=name) for name in page.items], next_cursor=page.next_cursor)


@router.get("/detail", response_model_exclude_none=True)
async def detail(
    catalog: str,
    query: Annotated[Detail, Query()],
    actor: ActorDep,
    runtime: RuntimeDep,
    response: Response,
) -> NativeDetailOut:
    """Read metadata for one listed child under the current link and grants."""
    row = await runtime.native.detail(actor, catalog, query.path, query.kind, query.name)
    response.headers["Cache-Control"] = "private, no-store"
    return NativeDetailOut.model_validate(row)
