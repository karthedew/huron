"""Search the current authorized projections in one transaction."""

from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING

from huron.core.lake.discovery.models import Query, Results, SearchScope
from huron.core.lake.discovery.ranking import Ranking, RankKey
from huron.core.lake.lookups import find_catalog, find_organization
from huron.core.security.rbac import ROLE_PRIVILEGES, Authorizer, Privilege, Scope, ScopeType
from huron.pkg.errors import Invalid
from huron.pkg.paging import InvalidCursor, decode_cursor

if TYPE_CHECKING:
    import uuid

    from huron.core.lake.transaction import Transaction, UnitOfWork
    from huron.core.security.rbac import Actor


class Discovery:
    """Search all authorized catalogs in a single transaction."""

    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    async def search(
        self, actor: Actor, query: Query, cursor: str | None = None, limit: int = 25
    ) -> Results:
        """Find a page. Recheck visibility and the previous page's fingerprint."""
        _validate(query, limit)
        async with self._uow.transaction() as tx:
            scope = await _scope(tx, actor, query)
            stamp, after = _cursor(cursor)
            page = Ranking(query, limit, after)
            digest = hashlib.sha256(
                repr(
                    (actor.user_id, actor.subject, actor.authorization_mode, scope, query)
                ).encode()
            )
            async for item in tx.discovery.candidates(scope, query):
                digest.update(item.id.bytes)
                digest.update(item.version.to_bytes(8, "big"))
                page.consider(item)
            fingerprint = digest.hexdigest()
            if stamp is not None and fingerprint != stamp:
                raise InvalidCursor("the search or its visible records changed")
            return page.results(fingerprint, scope.drafts != ())


def _validate(query: Query, limit: int) -> None:
    if not 1 <= limit <= 25 or len(query.text) > 200 or len(query.labels) > 10:
        raise Invalid("check the search length and page size")
    for key, value in query.labels:
        if not key or len(key) > 100 or len(value) > 100:
            raise Invalid("use a label key and value of at most 100 characters each")
    if query.kind not in {None, "catalog", "namespace", "collection", "schema"}:
        raise Invalid("choose catalog, namespace, collection or schema")


async def _scope(tx: Transaction, actor: Actor, query: Query) -> SearchScope:
    authz = Authorizer(tx.grants)
    org = await find_organization(tx, authz, actor, query.organization)
    visible = await authz.visibility(actor)
    catalogs = (
        None
        if visible.everything or org.id in visible.managed_organization_ids
        else tuple(sorted(visible.catalog_ids))
    )
    selected = None
    if query.catalog:
        selected = await find_catalog(tx, authz, actor, query.catalog)
        if selected.organization_id != org.id:
            raise Invalid("choose a catalog in this organization")
        catalogs = (selected.id,)
    scope = Scope.catalog(selected.id) if selected else Scope.organization(org.id)
    drafts = None
    if not await authz.holds(actor, Privilege.COLLECTION_CREATE, scope):
        drafts = () if selected else await _writable_catalogs(tx, authz, actor, org.id)
    return SearchScope(org.id, catalogs, drafts, not query.catalog and not query.labels)


async def _writable_catalogs(
    tx: Transaction, authz: Authorizer, actor: Actor, org: uuid.UUID
) -> tuple[uuid.UUID, ...]:
    ids = {
        s.id
        for s, r in await authz.roles_for(actor)
        if s.type is ScopeType.CATALOG
        and s.id
        and Privilege.COLLECTION_CREATE in ROLE_PRIVILEGES[r]
    }
    if not ids:
        return ()
    return tuple(c.id for c in await tx.catalogs.list(org, ((), ids), None, len(ids)))


def _cursor(cursor: str | None) -> tuple[str | None, RankKey | None]:
    if cursor is None:
        return None, None
    match decode_cursor(cursor):
        case (str(stamp), int(score), str(path), str(kind), str(identifier)):
            return stamp, (score, path, kind, identifier)
        case _:
            raise InvalidCursor("the search cursor is invalid")
