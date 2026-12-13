"""Read the catalog tree without transferring collection metadata."""

from typing import Annotated

from fastapi import APIRouter, Query

from huron.applications.api.authorization import ActorDep
from huron.applications.api.dependencies import LakeDep
from huron.applications.api.routes.v1.schema.catalogs import CatalogOut
from huron.applications.api.routes.v1.schema.explorer import (
    CatalogChoice,
    CatalogExplorer,
    ExplorerFolder,
    ExplorerLevel,
)

__all__ = ["router"]

router = APIRouter(prefix="/catalogs/{catalog}/explorer", tags=["catalogs"])


@router.get("")
async def catalog_explorer(catalog: str, actor: ActorDep, lake: LakeDep) -> CatalogExplorer:
    """The selected catalog, up to 100 visible choices and the first 50 root folders."""
    selected = await lake.catalogs.get(actor, catalog)
    siblings = await lake.catalogs.list(actor, selected.organization, limit=100)
    return CatalogExplorer(
        catalog=CatalogOut.model_validate(selected.as_dict()),
        choices=[
            CatalogChoice(name=v.catalog.name, display_name=v.catalog.display_name)
            for v in siblings.items
        ],
        more_catalogs=siblings.next_cursor is not None,
        root=await _level(actor, lake, catalog, "", 0),
    )


@router.get("/{parent}")
async def explorer_level(
    catalog: str,
    parent: str,
    actor: ActorDep,
    lake: LakeDep,
    limit: Annotated[int, Query(ge=1, le=50)] = 50,
) -> ExplorerLevel:
    """Up to 50 child folders and the first ``limit`` visible collection names."""
    return await _level(actor, lake, catalog, parent, limit)


async def _level(
    actor: ActorDep, lake: LakeDep, catalog: str, parent: str, limit: int
) -> ExplorerLevel:
    folders = await lake.namespaces.children(actor, catalog, parent, limit=50)
    leaves = await lake.collections.names(actor, catalog, parent, limit) if parent else None
    return ExplorerLevel(
        namespaces=[
            ExplorerFolder(
                name=v.namespace.name,
                path=v.namespace.path,
                empty=v.namespace_count == v.collection_count == 0,
            )
            for v in folders.items
        ],
        namespaces_next=folders.next_cursor,
        collections=list(leaves.items) if leaves else [],
        collections_next=leaves.next_cursor if leaves else None,
    )
