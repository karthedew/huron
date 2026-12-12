"""The ``/api/v1`` router."""

from __future__ import annotations

from fastapi import APIRouter

from huron.applications.api.authorization import ActorDep
from huron.applications.api.dependencies import RuntimeDep
from huron.applications.api.routes.v1.endpoints import (
    admin,
    auth,
    catalogs,
    collections,
    discovery,
    grants,
    namespaces,
    organizations,
    schemas,
    storage,
)
from huron.applications.api.routes.v1.schema.auth import CapabilitiesOut

__all__ = ["router"]

router = APIRouter(prefix="/api/v1")
for module in (
    auth,
    organizations,
    discovery,
    grants,
    schemas,
    storage,
    catalogs,
    namespaces,
    collections,
    admin,
):
    router.include_router(module.router)


@router.get("/capabilities", tags=["deployment"])
async def capabilities(actor: ActorDep, runtime: RuntimeDep) -> CapabilitiesOut:
    """Report enabled modules, assignment sources and optional file support."""
    settings = runtime.settings
    mode = actor.authorization_mode
    return CapabilitiesOut(
        modules=["raw"],
        authorization_mode=mode,
        organizations_managed=runtime.declarations.managed,
        group_assignments=mode != "internal",
        user_assignments=mode != "oidc_groups",
        collection_files=bool(settings.raw_profiles),
    )
