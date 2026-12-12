"""The ``/api/v1`` router."""

from __future__ import annotations

from fastapi import APIRouter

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
)

__all__ = ["router"]

router = APIRouter(prefix="/api/v1")
for module in (
    auth,
    organizations,
    discovery,
    grants,
    schemas,
    catalogs,
    namespaces,
    collections,
    admin,
):
    router.include_router(module.router)
