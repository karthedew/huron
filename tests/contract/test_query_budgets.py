"""A second row on a browse page must not cause a second set of queries."""

from collections.abc import Awaitable

import pytest

from huron.core.lake.bootstrap import build_lake
from huron.core.lake.collections.models import Search
from huron.core.metastore.postgres import PostgresStore
from huron.core.security.rbac import Role, Scope
from huron.pkg.paging import Page
from tests.contract.suite import catalog, collection, namespace, organization, tree
from tests.support.clock import frozen
from tests.support.lake import READER, SETTINGS
from tests.support.queries import RecordedStore

pytestmark = pytest.mark.contract


async def test_browse_budgets_include_individual_catalog_grants(uow: PostgresStore) -> None:
    """Check complete pages and a lookahead row at each level of the tree."""
    _, cat, ns = await tree(uow)
    async with uow.transaction() as tx:
        # Warm the driver's UUID array codec before counting application statements.
        await tx.connection.fetchval("select $1::uuid[]", [])
        await tx.grants.replace(Scope.catalog(cat.id), Role.READER, READER.groups, "admin")
        for i in range(26):
            name = f"record{i:02}"
            extra = organization(name)
            other = catalog(extra, cat.schema_id, name)
            await tx.organizations.insert(extra)
            await tx.catalogs.insert(other)
            await tx.grants.replace(Scope.catalog(other.id), Role.READER, READER.groups, "admin")
            await tx.namespaces.insert(namespace(cat, name))
            await tx.collections.insert(collection(cat, ns, name))

    recorder = RecordedStore(uow)
    lake = build_lake(recorder, frozen(), SETTINGS)

    async def check[T](action: Awaitable[Page[T]], budget: int) -> None:
        recorder.statements.clear()
        page = await action
        assert len(page.items) == 25 and page.next_cursor
        assert 0 < len(recorder.statements) <= budget, [s.query[:72] for s in recorder.statements]

    await check(lake.collections.list(READER, cat.name, ns.path, limit=25), 7)
    await check(lake.collections.names(READER, cat.name, ns.path, 25), 6)
    await check(lake.collections.search(READER, cat.name, Search(), limit=25), 6)
    await check(lake.catalogs.list(READER, limit=25), 5)
    await check(lake.organizations.list(READER, limit=25), 5)
    await check(lake.namespaces.children(READER, cat.name, limit=25), 6)
    recorder.statements.clear()
    found = await lake.collections.get(READER, identifier=f"{cat.name}.{ns.path}.record00")
    assert found.collection.name == "record00"
    assert 0 < len(recorder.statements) <= 6
