"""A second row on a browse page must not cause a second set of queries."""

from collections.abc import Awaitable
from typing import Any

import pytest

from huron.core.lake.bootstrap import build_lake
from huron.core.lake.collections.models import Search
from huron.core.metastore.postgres import PostgresStore
from huron.core.security.rbac import Role, Scope
from huron.pkg.paging import Page
from tests.contract.suite import catalog, collection, namespace, organization, tree
from tests.support.api import service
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


async def test_context_and_explorer_use_one_connection_per_read(uow: PostgresStore) -> None:
    """Bound the database work of each authenticated read after the signing keys are warm."""
    org, cat, ns = await tree(uow)
    async with uow.transaction() as tx:
        await tx.connection.fetchval("select $1::uuid[]", [])
        await tx.grants.replace(Scope.catalog(cat.id), Role.READER, READER.groups, "admin")
        await tx.catalogs.insert(catalog(org, cat.schema_id, "hidden"))
        for i in range(3):
            extra = organization(f"org{i}")
            other = catalog(extra, cat.schema_id, f"catalog{i}")
            await tx.organizations.insert(extra)
            await tx.catalogs.insert(other)
            await tx.grants.replace(Scope.catalog(other.id), Role.READER, READER.groups, "admin")
            await tx.namespaces.insert(namespace(cat, f"{ns.path}.child{i}", ns))
            await tx.collections.insert(collection(cat, ns, f"record{i}"))

    recorder = RecordedStore(uow)
    async with service(store=recorder) as api:
        headers = await api.headers(READER.subject)

        async def read(path: str, budget: int) -> dict[str, Any]:
            start = recorder.acquisitions
            recorder.statements.clear()
            response = await api.client.get(f"/api/v1/{path}", headers=headers)
            response.raise_for_status()
            assert recorder.acquisitions == start + 1
            assert 0 < len(recorder.statements) <= budget, [s.query for s in recorder.statements]
            body: dict[str, Any] = response.json()
            return body

        context = await read("context", 3)
        assert len(context["whoami"]["roles"]) == 4
        assert [item["catalog_count"] for item in context["organizations"]["items"]] == [1] * 4
        path = f"catalogs/{cat.name}/explorer"
        root = await read(path, 6)
        assert [c["name"] for c in root["choices"]] == [cat.name]
        assert root["root"]["namespaces"] == [{"name": ns.name, "path": ns.path, "empty": False}]
        level = await read(f"{path}/{ns.path}?limit=2", 6)
        assert [n["name"] for n in level["namespaces"]] == ["child0", "child1", "child2"]
        assert level["collections"] == ["record0", "record1"]
        assert level["collections_next"]
