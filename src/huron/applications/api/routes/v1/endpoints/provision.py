"""Separate hierarchy requests from metadata reads and data operations."""

from typing import TYPE_CHECKING
from uuid import UUID

from fastapi import APIRouter, Response
from pydantic import BaseModel, ConfigDict

from huron.applications.api.authorization import ActorDep
from huron.applications.api.dependencies import LakeDep
from huron.applications.api.routes.pagination import Cursor, HierarchyLimit
from huron.applications.api.routes.v1.endpoints.bindings import BindingTag
from huron.applications.api.routes.v1.schema.common import Page
from huron.core.lake.provision import ProvisionKind, ProvisionObservation, ProvisionState

if TYPE_CHECKING:
    from huron.core.lake.provision import Intent

__all__ = [
    "ProvisionIn",
    "ProvisionOut",
    "cancel",
    "list_requests",
    "request_child",
    "retry",
    "router",
    "status",
]

router = APIRouter(prefix="/catalogs/{catalog}/namespaces/{path}/provision", tags=["provisioning"])


class ProvisionIn(BaseModel):
    """Request one direct child. Only the operator can specify a storage location."""

    model_config = ConfigDict(extra="forbid")
    kind: ProvisionKind
    name: str


class ProvisionOut(ProvisionIn):
    """Registration status. An engine must initialize an Icechunk repository."""

    id: UUID
    revision: int
    state: ProvisionState
    observed: ProvisionObservation


@router.get("")
async def list_requests(
    catalog: str,
    path: str,
    actor: ActorDep,
    lake: LakeDep,
    response: Response,
    limit: HierarchyLimit = 20,
    cursor: Cursor = None,
) -> Page[ProvisionOut]:
    """Inspect the request history of the current namespace link."""
    response.headers["Cache-Control"] = "private, no-store"
    page = await lake.provision.listing(actor, catalog, path, limit, cursor)
    return Page(items=[_result(row) for row in page.items], next_cursor=page.next_cursor)


@router.post("", status_code=202)
async def request_child(
    catalog: str,
    path: str,
    body: ProvisionIn,
    expected: BindingTag,
    actor: ActorDep,
    lake: LakeDep,
    response: Response,
) -> ProvisionOut:
    """Request a namespace or Icechunk registration with the current binding ETag."""
    row = await lake.provision.request(actor, catalog, path, expected, body.kind, body.name)
    return _render(response, row)


@router.get("/{request_id}")
async def status(
    catalog: str, path: str, request_id: UUID, actor: ActorDep, lake: LakeDep, response: Response
) -> ProvisionOut:
    """Inspect a hierarchy request while the original namespace link remains current."""
    return _render(response, await lake.provision.status(actor, catalog, path, request_id))


@router.post("/{request_id}/retry", status_code=202)
async def retry(
    catalog: str,
    path: str,
    request_id: UUID,
    expected: BindingTag,
    actor: ActorDep,
    lake: LakeDep,
    response: Response,
) -> ProvisionOut:
    """Request another inspection. This cannot issue another create operation."""
    return _render(response, await lake.provision.retry(actor, catalog, path, expected, request_id))


@router.delete("/{request_id}")
async def cancel(
    catalog: str,
    path: str,
    request_id: UUID,
    expected: BindingTag,
    actor: ActorDep,
    lake: LakeDep,
    response: Response,
) -> ProvisionOut:
    """Cancel a pending request before dispatch. Native data stays in place."""
    return _render(
        response, await lake.provision.cancel(actor, catalog, path, expected, request_id)
    )


def _render(response: Response, row: "Intent") -> ProvisionOut:
    response.headers["Cache-Control"] = "private, no-store"
    return _result(row)


def _result(row: "Intent") -> ProvisionOut:
    return ProvisionOut(
        id=row.id,
        kind=row.kind,
        name=row.name,
        revision=row.binding.revision,
        state=row.state,
        observed=row.observed,
    )
