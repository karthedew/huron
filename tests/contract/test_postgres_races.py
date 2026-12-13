"""Races that only a real database can show; each must resolve the same way every time."""

import asyncio
import uuid
from collections.abc import AsyncIterator

import pytest

from huron.core.lake.bootstrap import Lake, bootstrap, build_lake
from huron.core.lake.collections.models import State, Update
from huron.core.lake.errors import NameTaken, VersionConflict
from huron.core.lake.namespaces.errors import NamespaceNotEmpty
from huron.core.lake.organizations.errors import OrganizationNotEmpty
from huron.core.lake.schemas.models import BASE_SCHEMA_NAME, SchemaEntry
from huron.core.metastore.collections.postgres import PostgresCollections
from huron.core.metastore.postgres import PostgresStore
from huron.pkg.errors import NotFound
from huron.schema.validator import Validator
from tests.support.clock import frozen
from tests.support.lake import (
    CATALOG_ADMIN,
    CONTRIBUTOR,
    ORG_ADMIN,
    PLATFORM_ADMIN,
    READER,
    SETTINGS,
    VALID_METADATA,
    World,
    seed,
)

pytestmark = pytest.mark.contract


@pytest.fixture
async def lake(uow: PostgresStore) -> AsyncIterator[Lake]:
    clock = frozen()
    await bootstrap(uow, clock, SETTINGS)
    built = build_lake(uow, clock, SETTINGS)
    await seed(World(built, uow, clock))  # type: ignore[arg-type]
    yield built


async def active_collection(lake: Lake, name: str = "run7") -> uuid.UUID:
    draft = await lake.collections.create(
        CONTRIBUTOR, "heliophysics", "solar-wind", name, dict(VALID_METADATA)
    )
    return (await lake.collections.activate(CONTRIBUTOR, draft.collection.id, 1)).collection.id


async def test_namespace_and_collection_racing_for_one_name(lake: Lake) -> None:
    results = await asyncio.gather(
        lake.namespaces.create(CATALOG_ADMIN, "heliophysics", "solar-wind", "twin"),
        lake.collections.create(CONTRIBUTOR, "heliophysics", "solar-wind", "twin"),
        return_exceptions=True,
    )
    assert sum(isinstance(r, NameTaken) for r in results) == 1
    assert sum(not isinstance(r, Exception) for r in results) == 1


@pytest.mark.parametrize("expected", [0, 1])
async def test_only_one_publisher_can_use_a_reviewed_version(lake: Lake, expected: int) -> None:
    if expected:
        await lake.schemas.publish(ORG_ADMIN, "helio", "wind", None, {"type": "object"})
    results = await asyncio.gather(
        *(
            lake.schemas.publish(
                ORG_ADMIN,
                "helio",
                "wind",
                None,
                {"type": "object", "title": title},
                expected_version=expected,
            )
            for title in ["Data", "Observations"]
        ),
        return_exceptions=True,
    )
    assert sum(isinstance(value, VersionConflict) for value in results) == 1
    winner = next(value for value in results if isinstance(value, SchemaEntry))
    assert winner.version == expected + 1
    history = await lake.schemas.list(READER, "helio", None, None, name="wind")
    assert history.items[0] == winner and len(history.items) == expected + 1


async def test_first_publication_racing_organization_deletion_is_atomic(lake: Lake) -> None:
    await lake.organizations.create(PLATFORM_ADMIN, "temporary")
    published, deleted = await asyncio.gather(
        lake.schemas.publish(PLATFORM_ADMIN, "temporary", "wind", None, {"type": "object"}),
        lake.organizations.delete(PLATFORM_ADMIN, "temporary"),
        return_exceptions=True,
    )
    if deleted is None:
        assert isinstance(published, NotFound)
    else:
        assert isinstance(deleted, OrganizationNotEmpty)
        assert isinstance(published, SchemaEntry)
        assert await lake.schemas.get(PLATFORM_ADMIN, published.id) == published


async def test_schema_assignment_racing_a_metadata_update_stays_consistent(lake: Lake) -> None:
    cid = await active_collection(lake)
    base = (await lake.schemas.list(READER, None, None, None)).items[0].id
    strict = await lake.schemas.publish(
        ORG_ADMIN,
        "helio",
        "strict",
        base,
        {"type": "object", "properties": {"mission": {"type": "string"}}, "required": ["mission"]},
    )
    await asyncio.gather(
        lake.catalogs.assign_schema(CATALOG_ADMIN, "heliophysics", strict.id),
        lake.collections.update(CONTRIBUTOR, cid, 2, Update(metadata_patch={"note": "x"})),
        return_exceptions=True,
    )
    view = await lake.collections.get(READER, cid)
    schema = await lake.collections.resolved_schema(READER, cid)
    valid = not Validator(schema).validate(view.collection.metadata)
    assert (view.collection.state is State.ACTIVE) == valid


async def test_pin_and_metadata_writers_cannot_both_commit_the_same_version(lake: Lake) -> None:
    cid = await active_collection(lake)
    base = (await lake.schemas.list(READER, None, None, None)).items[0].id
    pin = await lake.schemas.publish(ORG_ADMIN, "helio", "observations", base, {"type": "object"})
    results = await asyncio.gather(
        lake.collections.update(CONTRIBUTOR, cid, 2, Update(schema_id=pin.id)),
        lake.collections.update(CONTRIBUTOR, cid, 2, Update(metadata_patch={"note": "reviewed"})),
        return_exceptions=True,
    )
    assert sum(isinstance(result, VersionConflict) for result in results) == 1
    record = (await lake.collections.get(READER, cid)).collection
    assert record.version == 3
    assert (record.schema_id == pin.id) != (record.metadata.get("note") == "reviewed")


async def test_namespace_deletion_racing_collection_creation_leaves_no_orphan(lake: Lake) -> None:
    await lake.namespaces.create(CATALOG_ADMIN, "heliophysics", "", "doomed", True)
    results = await asyncio.gather(
        lake.namespaces.delete(CATALOG_ADMIN, "heliophysics", "doomed"),
        lake.collections.create(CONTRIBUTOR, "heliophysics", "doomed", "late"),
        return_exceptions=True,
    )
    namespace_gone = results[0] is None
    if namespace_gone:
        assert isinstance(results[1], NotFound)
    else:
        assert isinstance(results[0], NamespaceNotEmpty)
        assert not isinstance(results[1], Exception)


async def test_a_pin_and_metadata_edit_between_listing_and_recompute_is_not_overwritten(
    lake: Lake, monkeypatch: pytest.MonkeyPatch
) -> None:
    cid = await active_collection(lake)
    page = await lake.schemas.list(ORG_ADMIN, None, None, None)
    base = next(entry.id for entry in page.items if entry.name == BASE_SCHEMA_NAME)
    strict = {
        "type": "object",
        "properties": {"mission": {"type": "string"}},
        "required": ["mission"],
    }
    entry = await lake.schemas.publish(ORG_ADMIN, "helio", "strict", base, strict)
    pin = await lake.schemas.publish(
        ORG_ADMIN,
        "helio",
        "tagged",
        base,
        {"type": "object", "properties": {"tag": {"type": "string"}}, "required": ["tag"]},
    )
    original = PostgresCollections.list_in_catalog
    committed: list[int] = []

    async def list_then_commit(self, *args, **kwargs):  # type: ignore[no-untyped-def]
        rows = await original(self, *args, **kwargs)
        if not committed:
            updated = await lake.collections.update(
                CONTRIBUTOR, cid, 2, Update(metadata_patch={"tag": "Late"}, schema_id=pin.id)
            )
            committed.append(updated.collection.version)
        return rows

    monkeypatch.setattr(PostgresCollections, "list_in_catalog", list_then_commit)
    await lake.catalogs.assign_schema(ORG_ADMIN, "heliophysics", entry.id)
    view = await lake.collections.get(CONTRIBUTOR, cid)
    assert committed == [3]
    assert view.collection.version == 4 and view.collection.metadata["tag"] == "Late"
    assert view.collection.schema_id == pin.id and view.schema.id == pin.id
    assert view.collection.state is State.INCOMPLETE
    effective = await lake.collections.resolved_schema(CONTRIBUTOR, cid)
    assert {"tag", "mission"} <= set(effective["required"])


async def test_a_collection_deleted_between_listing_and_recompute_is_skipped(
    lake: Lake, monkeypatch: pytest.MonkeyPatch
) -> None:
    cid = await active_collection(lake)
    kept = await active_collection(lake, "run8")
    page = await lake.schemas.list(ORG_ADMIN, None, None, None)
    base = next(entry.id for entry in page.items if entry.name == BASE_SCHEMA_NAME)
    strict = {
        "type": "object",
        "properties": {"mission": {"type": "string"}},
        "required": ["mission"],
    }
    entry = await lake.schemas.publish(ORG_ADMIN, "helio", "strict", base, strict)
    original = PostgresCollections.list_in_catalog
    deleted: list[bool] = []

    async def list_then_delete(self, *args, **kwargs):  # type: ignore[no-untyped-def]
        rows = await original(self, *args, **kwargs)
        if not deleted:
            await lake.collections.delete(CONTRIBUTOR, cid, 2)
            deleted.append(True)
        return rows

    monkeypatch.setattr(PostgresCollections, "list_in_catalog", list_then_delete)
    await lake.catalogs.assign_schema(ORG_ADMIN, "heliophysics", entry.id)
    assert deleted == [True]
    view = await lake.collections.get(CONTRIBUTOR, kept)
    assert view.collection.state is State.INCOMPLETE
    with pytest.raises(NotFound):
        await lake.collections.get(CONTRIBUTOR, cid)


async def test_catalog_edit_uses_one_revision_only_once(lake: Lake) -> None:
    before = await lake.catalogs.get(CATALOG_ADMIN, "heliophysics")
    results = await asyncio.gather(
        *(
            lake.catalogs.update(actor, "heliophysics", before.fingerprint(), None, description)
            for actor, description in [(CATALOG_ADMIN, "Fields"), (ORG_ADMIN, "Particles")]
        ),
        return_exceptions=True,
    )
    assert sum(isinstance(value, VersionConflict) for value in results) == 1
    after = await lake.catalogs.get(CATALOG_ADMIN, "heliophysics")
    assert after.catalog.description in {"Fields", "Particles"}
    assert after.catalog.version == before.catalog.version + 1
    assert after.catalog.id == before.catalog.id


async def test_reused_name_cannot_receive_a_previous_catalog_edit(lake: Lake) -> None:
    old = await lake.catalogs.create(ORG_ADMIN, "helio", "temporary")
    await lake.catalogs.delete(ORG_ADMIN, "temporary")
    new = await lake.catalogs.create(ORG_ADMIN, "helio", "temporary")
    assert new.catalog.version == old.catalog.version
    with pytest.raises(VersionConflict):
        await lake.catalogs.update(ORG_ADMIN, "temporary", old.fingerprint(), "Obsolete", None)
    assert (await lake.catalogs.get(ORG_ADMIN, "temporary")) == new
