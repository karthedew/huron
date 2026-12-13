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
from huron.core.lake.namespaces.models import NamespaceView
from huron.pkg.paging import Page

__all__ = ["router"]

router = APIRouter(prefix="/catalogs/{catalog}/explorer", tags=["catalogs"])


@router.get("")
async def catalog_explorer(catalog: str, actor: ActorDep, lake: LakeDep) -> CatalogExplorer:
    """The selected catalog, up to 100 visible choices and the first 50 root folders."""
    selected, siblings, folders = await lake.explorer.root(actor, catalog)
    return CatalogExplorer(
        catalog=CatalogOut.model_validate(selected.as_dict()),
        choices=[CatalogChoice(name=c.name, display_name=c.display_name) for c in siblings.items],
        more_catalogs=siblings.next_cursor is not None,
        root=_level(folders, Page()),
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
    folders, leaves = await lake.explorer.level(actor, catalog, parent, limit)
    return _level(folders, leaves)


def _level(folders: Page[NamespaceView], leaves: Page[str]) -> ExplorerLevel:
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
        collections=list(leaves.items),
        collections_next=leaves.next_cursor,
    )
