"""Small projections for catalog navigation."""

from pydantic import BaseModel

from huron.applications.api.routes.v1.schema.catalogs import CatalogOut

__all__ = ["CatalogChoice", "CatalogExplorer", "ExplorerFolder", "ExplorerLevel"]


class CatalogChoice(BaseModel):
    """A catalog link within the selected organization."""

    name: str
    display_name: str


class ExplorerFolder(BaseModel):
    """A namespace and whether it has visible children."""

    name: str
    path: str
    empty: bool


class ExplorerLevel(BaseModel):
    """One folder's children, with continuation cursors for ordinary browsing."""

    namespaces: list[ExplorerFolder]
    namespaces_next: str | None
    collections: list[str]
    collections_next: str | None


class CatalogExplorer(BaseModel):
    """The selected catalog, sibling choices and root folders."""

    catalog: CatalogOut
    choices: list[CatalogChoice]
    more_catalogs: bool
    root: ExplorerLevel
