"""Authenticated management of local Polaris bindings."""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel

from huron.applications.api.authorization import ActorDep
from huron.applications.api.dependencies import LakeDep, RuntimeDep
from huron.applications.api.routes.preconditions import IfMatch, expected_tag
from huron.applications.api.routes.v1.schema.bindings import BindingOut, PolarisTarget

if TYPE_CHECKING:
    from huron.core.lake.bindings.models import Binding

__all__ = ["router"]

router = APIRouter(prefix="/catalogs/{catalog}", tags=["bindings"])


async def binding_tag(request: Request, if_match: IfMatch = None) -> str:
    """Reject repeated header fields as well as lists of tags in one field."""
    return expected_tag(if_match if len(request.headers.getlist("if-match")) == 1 else None)


BindingTag = Annotated[str, Depends(binding_tag)]


class HierarchyOut(BaseModel):
    """Deployment features and caller privileges for the selected local scope."""

    linked: bool
    native_enabled: bool
    provision_enabled: bool
    can_manage: bool
    can_link: bool
    can_provision: bool


@router.get("/hierarchy")
async def hierarchy(
    catalog: str, actor: ActorDep, runtime: RuntimeDep, response: Response, path: str | None = None
) -> HierarchyOut:
    """Read link presence, enabled services and permissions independently."""
    linked, manage = await runtime.lake.bindings.hierarchy(actor, catalog, path)
    response.headers["Cache-Control"] = "private, no-store"
    return HierarchyOut(
        linked=linked,
        native_enabled=runtime.polaris_http is not None,
        provision_enabled=runtime.settings.polaris_enabled,
        can_manage=manage,
        can_link=manage,
        can_provision=manage and path is not None,
    )


@router.get("/binding")
async def get_catalog_binding(
    catalog: str, actor: ActorDep, lake: LakeDep, response: Response
) -> BindingOut:
    """Read the local catalog binding and its ETag."""
    return _render(response, await lake.bindings.get(actor, catalog))


@router.put("/binding")
async def link_catalog(
    catalog: str,
    body: PolarisTarget,
    actor: ActorDep,
    lake: LakeDep,
    response: Response,
    expected: BindingTag,
) -> BindingOut:
    """Link a Polaris catalog. Send the current binding ETag in If-Match."""
    binding = await lake.bindings.link(actor, catalog, expected, body.native())
    return _render(response, binding)


@router.delete("/binding")
async def unlink_catalog(
    catalog: str, actor: ActorDep, lake: LakeDep, response: Response, expected: BindingTag
) -> BindingOut:
    """Remove only the local link. Send the current binding ETag in If-Match."""
    return _render(response, await lake.bindings.unlink(actor, catalog, expected))


@router.get("/namespaces/{path}/binding")
async def get_namespace_binding(
    catalog: str, path: str, actor: ActorDep, lake: LakeDep, response: Response
) -> BindingOut:
    """Read the local namespace binding and its ETag."""
    return _render(response, await lake.bindings.get(actor, catalog, path))


@router.put("/namespaces/{path}/binding")
async def link_namespace(
    catalog: str,
    path: str,
    body: PolarisTarget,
    actor: ActorDep,
    lake: LakeDep,
    response: Response,
    expected: BindingTag,
) -> BindingOut:
    """Link a direct child of the native parent. Send the current binding ETag in If-Match."""
    binding = await lake.bindings.link(actor, catalog, expected, body.native(), path)
    return _render(response, binding)


@router.delete("/namespaces/{path}/binding")
async def unlink_namespace(
    catalog: str,
    path: str,
    actor: ActorDep,
    lake: LakeDep,
    response: Response,
    expected: BindingTag,
) -> BindingOut:
    """Remove only the local link. Send the current binding ETag in If-Match."""
    return _render(response, await lake.bindings.unlink(actor, catalog, expected, path))


def _render(response: Response, binding: Binding) -> BindingOut:
    response.headers["ETag"] = f'"{binding.fingerprint()}"'
    response.headers["Cache-Control"] = "private, no-store"
    return BindingOut.model_validate(binding.as_dict())
