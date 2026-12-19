"""Single-snapshot reads for the application shell and catalog explorer."""

import pytest

from huron.core.security.rbac import Role, Scope
from huron.pkg.errors import NotFound
from tests.support.lake import CATALOG_ADMIN, CONTRIBUTOR, ORG_ADMIN, PLATFORM_ADMIN, READER, World


async def test_context_retains_all_roles_beyond_the_first_visible_page(seeded: World) -> None:
    lake = seeded.lake
    org = await lake.organizations.create(PLATFORM_ADMIN, "geo")
    await lake.grants.set_organization_role(PLATFORM_ADMIN, "geo", Role.READER, READER.groups)
    cat = await lake.catalogs.get(READER, "heliophysics")
    roles, first, managed = await lake.organizations.context(READER, limit=1)
    assert not managed
    assert roles == {
        (Scope.organization(org.organization.id), Role.READER),
        (Scope.catalog(cat.catalog.id), Role.READER),
    }
    assert [v.organization.name for v in first.items] == ["geo"]
    assert first.next_cursor
    rest = await lake.organizations.list(READER, cursor=first.next_cursor)
    assert [v.organization.name for v in rest.items] == ["helio"]


async def test_explorer_applies_the_same_draft_access_to_counts_and_names(seeded: World) -> None:
    lake = seeded.lake
    cat, path = "heliophysics", "solar-wind"
    await lake.namespaces.create(CATALOG_ADMIN, cat, path, "child", True)
    await lake.collections.create(CONTRIBUTOR, cat, f"{path}.child", "draft")
    for actor, visible in ((READER, ()), (CONTRIBUTOR, ("draft",))):
        children, names = await lake.explorer.level(actor, cat, path, 50)
        assert children.items[0].collection_count == len(visible)
        assert not names.items
        _, leaves = await lake.explorer.level(actor, cat, f"{path}.child", 50)
        assert leaves.items == visible


async def test_explorer_rechecks_catalog_visibility_between_requests(seeded: World) -> None:
    lake = seeded.lake
    catalog = "heliophysics"
    selected, choices, folders = await lake.explorer.root(READER, catalog)
    assert choices.items == (selected.catalog,)
    assert [folder.namespace.path for folder in folders.items] == ["solar-wind"]
    await lake.grants.set_catalog_role(ORG_ADMIN, catalog, Role.READER, [])
    with pytest.raises(NotFound):
        await lake.explorer.root(READER, catalog)
    with pytest.raises(NotFound):
        await lake.explorer.level(READER, catalog, "solar-wind", 50)
