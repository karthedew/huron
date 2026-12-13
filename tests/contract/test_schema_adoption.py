"""Rehearse organization schema adoption against PostgreSQL."""

import pytest
from scripts.migrate_org_schemas import _apply, _inventory

from huron.core.lake.bootstrap import bootstrap, build_lake
from huron.core.lake.schemas.errors import SchemaScope
from huron.core.metastore.postgres import PostgresStore
from tests.support.clock import frozen
from tests.support.lake import PLATFORM_ADMIN, SETTINGS

pytestmark = pytest.mark.contract


async def test_schema_adoption_copies_parents_and_preserves_direct_pins(uow: PostgresStore) -> None:
    clock = frozen()
    await bootstrap(uow, clock, SETTINGS)
    lake = build_lake(uow, clock, SETTINGS)
    actor = PLATFORM_ADMIN
    assert actor.user_id is not None
    async with uow.transaction() as tx:
        await tx.grants.remember_user(actor.user_id, "https://issuer.test", actor.subject)
    await lake.organizations.create(actor, "solar")
    catalog = await lake.catalogs.create(actor, "solar", "observations")
    org = catalog.catalog.organization_id
    child = await lake.schemas.publish(
        actor, "solar", "wind", catalog.schema.id, {"type": "object"}
    )
    await lake.namespaces.create(actor, "observations", "", "wind", True)
    await lake.collections.create(actor, "observations", "wind", "draft", schema_id=child.id)
    async with uow.transaction() as tx:
        report = await _inventory(tx.connection, org)
        assert report == await _inventory(tx.connection, org)
        await _apply(tx.connection, report)
        with pytest.raises(ValueError, match="already present"):
            await _inventory(tx.connection, org)
        pin = await tx.connection.fetchval("select schema_id from huron.collections")
    local = await lake.schemas.get(actor, pin)
    assert local.version == 2
    assert local.extends_id == (await lake.catalogs.get(actor, "observations")).schema.id
    assert local.extends_id != catalog.schema.id
    assert (await lake.schemas.get(actor, child.id)).extends_id == catalog.schema.id
    with pytest.raises(SchemaScope):
        await lake.collections.create(actor, "observations", "wind", "other", schema_id=child.id)
