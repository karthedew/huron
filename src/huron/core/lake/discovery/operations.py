"""Search the current authorized projections in one transaction."""

from __future__ import annotations

from typing import TYPE_CHECKING

from huron.core.lake.discovery.models import Query, Results, SearchScope
from huron.core.lake.discovery.provider import SearchOptions, SearchPage
from huron.core.lake.lookups import find_catalog, visible_organization_id
from huron.core.security.rbac import Authorizer, Privilege, Scope
from huron.pkg.errors import Invalid

if TYPE_CHECKING:
    from huron.core.lake.transaction import Transaction, UnitOfWork
    from huron.core.security.rbac import Actor


class Discovery:
    """Search all authorized catalogs in a single transaction."""

    def __init__(self, uow: UnitOfWork, options: SearchOptions | None = None) -> None:
        self._uow = uow
        self._options = options or SearchOptions()

    async def search(
        self, actor: Actor, query: Query, cursor: str | None = None, limit: int = 25
    ) -> Results:
        """Find a page. Recheck visibility and the previous page's fingerprint."""
        _validate(query, limit)
        vector = None
        if self._options.needs_vector(query):
            # Authorize before sending text to the provider or reading its cache.
            # Release the connection during inference. Grants may change while we wait.
            async with self._uow.transaction(snapshot=True) as tx:
                await _scope(tx, actor, query)
            vector = await self._options.vector(query)
        async with self._uow.transaction(snapshot=True) as tx:
            scope = await _scope(tx, actor, query)
            page = SearchPage.full(actor, scope, query, limit, cursor, self._options, vector)
            return await tx.discovery.search(scope, query, page)

    async def suggest(self, actor: Actor, organization: str, text: str, limit: int = 5) -> Results:
        """Complete visible paths, names and titles. Always exclude drafts."""
        query = Query(organization, text)
        _validate(query, limit)
        if not text.strip() or limit > 5:
            raise Invalid("enter a search term and request at most five suggestions")
        async with self._uow.transaction(snapshot=True) as tx:
            scope = await _scope(tx, actor, query)
            page = SearchPage(limit, self._options, suggestions=True)
            return await tx.discovery.search(scope, query, page)


def _validate(query: Query, limit: int) -> None:
    if not 1 <= limit <= 25 or len(query.text) > 200 or len(query.labels) > 10:
        raise Invalid("check the search length and page size")
    if any("\0" in t for t in (query.organization, query.text, query.catalog or "")):
        raise Invalid("remove null characters from the search")
    _validate_labels(query)
    if query.kind not in {None, "catalog", "namespace", "collection", "schema", "asset"}:
        raise Invalid("choose catalog, namespace, collection, schema or asset")


def _validate_labels(query: Query) -> None:
    for key, value in query.labels:
        if not key or len(key) > 100 or len(value) > 100 or "\0" in key + value:
            raise Invalid("use a label key and value of at most 100 characters each")


async def _scope(tx: Transaction, actor: Actor, query: Query) -> SearchScope:
    authz = Authorizer(tx.grants)
    requested = await tx.discovery.organization_id(query.organization)
    org_id = await visible_organization_id(authz, actor, query.organization, requested)
    visible = await authz.visibility(actor)
    catalogs = (
        None
        if visible.everything or org_id in visible.managed_organization_ids
        else await authz.catalog_grants(actor, org_id, Privilege.CATALOG_READ)
    )
    selected = None
    if query.catalog:
        selected = await find_catalog(tx, authz, actor, query.catalog)
        if selected.organization_id != org_id:
            raise Invalid("choose a catalog in this organization")
        catalogs = (selected.id,)
    scope = Scope.catalog(selected.id) if selected else Scope.organization(org_id)
    drafts = None
    if not await authz.holds(actor, Privilege.COLLECTION_CREATE, scope):
        drafts = (
            ()
            if selected
            else await authz.catalog_grants(actor, org_id, Privilege.COLLECTION_CREATE)
        )
    return SearchScope(org_id, catalogs, drafts, not query.catalog and not query.labels)
