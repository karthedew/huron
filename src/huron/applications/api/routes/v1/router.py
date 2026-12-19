"""The ``/api/v1`` router."""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from huron.applications.api.authorization import ActorDep
from huron.applications.api.dependencies import RuntimeDep
from huron.applications.api.routes.v1.endpoints import (
    admin,
    assets,
    auth,
    bindings,
    catalogs,
    collections,
    discovery,
    explorer,
    grants,
    namespaces,
    native,
    organizations,
    provision,
    schemas,
    storage,
)
from huron.applications.api.routes.v1.schema.auth import CapabilitiesOut, WhoAmI
from huron.applications.api.routes.v1.schema.common import Page, page_of
from huron.applications.api.routes.v1.schema.organizations import OrganizationOut
from huron.core.lake.organizations.configuration import current_declarations

__all__ = ["router"]

router = APIRouter(prefix="/api/v1")
for module in (
    auth,
    organizations,
    provision,
    discovery,
    explorer,
    grants,
    schemas,
    storage,
    bindings,
    assets,
    catalogs,
    namespaces,
    native,
    collections,
    admin,
):
    router.include_router(module.router)


@router.get("/capabilities", tags=["deployment"])
async def capabilities(actor: ActorDep, runtime: RuntimeDep) -> CapabilitiesOut:
    """Report enabled modules, assignment sources and optional file support."""
    settings = runtime.settings
    mode = actor.authorization_mode
    async with runtime.store.transaction(snapshot=True) as tx:
        declarations = await current_declarations(tx, runtime.declarations)
    return CapabilitiesOut(
        modules=["raw", "polaris"] if settings.polaris_enabled else ["raw"],
        authorization_mode=mode,
        organizations_managed=declarations.managed,
        group_assignments=mode != "internal",
        user_assignments=mode != "oidc_groups",
        collection_files=bool(settings.active_raw_profiles),
    )


class ApplicationContext(BaseModel):
    """The authenticated shell and the first page of visible organizations."""

    whoami: WhoAmI
    organizations: Page[OrganizationOut]


@router.get("/context", tags=["deployment"])
async def application_context(actor: ActorDep, runtime: RuntimeDep) -> ApplicationContext:
    """Read the caller's current roles and visible organizations together."""
    roles, page, managed = await runtime.lake.organizations.context(actor, limit=500)
    return ApplicationContext(
        whoami=auth.whoami_view(actor, runtime.settings, roles, managed=managed),
        organizations=page_of(OrganizationOut, [v.as_dict() for v in page.items], page.next_cursor),
    )
