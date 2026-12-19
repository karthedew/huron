"""Review and publish schema versions without changing existing assignments."""

import pytest

from huron.core.lake.collections.errors import MetadataInvalid
from huron.core.lake.collections.models import Search, State, Update
from huron.core.lake.discovery import Query
from huron.core.lake.errors import VersionConflict
from huron.core.lake.schemas.errors import SchemaScope
from huron.pkg.errors import Forbidden, NotFound
from tests.support.lake import (
    CATALOG_ADMIN,
    CONTRIBUTOR,
    ORG_ADMIN,
    PLATFORM_ADMIN,
    READER,
    VALID_METADATA,
    World,
)

MINIMAL = {"type": "object"}
STRICT = {
    "type": "object",
    "properties": {"sensor": {"type": "string"}},
    "required": ["sensor"],
}


async def test_assignment_rejects_a_broken_local_schema_chain(seeded: World) -> None:
    lake = seeded.lake
    await lake.schemas.publish(ORG_ADMIN, "helio", "huron-base", None, MINIMAL)
    parent = await lake.schemas.publish(ORG_ADMIN, "helio", "observations", None, MINIMAL)
    child = await lake.schemas.publish(ORG_ADMIN, "helio", "runs", parent.id, STRICT)
    del seeded.store.state.schemas[parent.id]
    with pytest.raises(NotFound) as missing:
        await lake.catalogs.assign_schema(ORG_ADMIN, "heliophysics", child.id)
    assert missing.value.context == {"schema": str(parent.id)}


async def test_independent_base_supports_empty_metadata_and_explicit_adoption(
    seeded: World,
) -> None:
    lake = seeded.lake
    default = await lake.schemas.publish(ORG_ADMIN, "helio", "huron-base", None, STRICT)
    first = await lake.schemas.publish(ORG_ADMIN, "helio", "minimal", None, MINIMAL)
    assert (await lake.catalogs.create(ORG_ADMIN, "helio", "new")).schema.id == default.id
    await lake.catalogs.assign_schema(CATALOG_ADMIN, "heliophysics", first.id)
    draft = await lake.collections.create(CONTRIBUTOR, "heliophysics", "solar-wind", "quiet")
    cid = draft.collection.id
    assert draft.problems == []
    active = await lake.collections.activate(CONTRIBUTOR, cid, 1)
    assert active.collection.state == State.ACTIVE
    assert active.collection.metadata == {}
    result = await lake.discovery.search(READER, Query("helio", "quiet", kind="collection"))
    assert [(hit.id, hit.title, hit.excerpt) for hit in result.items] == [(cid, "quiet", "")]
    records = await lake.collections.search(READER, "heliophysics", Search(q="quiet"))
    assert [row.collection.id for row in records.items] == [cid]

    second = await lake.schemas.publish(
        ORG_ADMIN, "helio", "minimal", None, STRICT, expected_version=1
    )
    assert second.extends_id is None
    assert (await lake.catalogs.get(READER, "heliophysics")).schema.id == first.id
    _, forecast = await lake.catalogs.assign_schema(
        CATALOG_ADMIN, "heliophysics", second.id, preview=True
    )
    assert forecast.changed == forecast.incomplete == 1
    assert await lake.collections.get(READER, cid) == active
    _, result_counts = await lake.catalogs.assign_schema(CATALOG_ADMIN, "heliophysics", second.id)
    assert result_counts == forecast
    assert (await lake.collections.get(READER, cid)).collection.state == State.INCOMPLETE
    next_draft = await lake.collections.create(CONTRIBUTOR, "heliophysics", "solar-wind", "late")
    with pytest.raises(MetadataInvalid):
        await lake.collections.activate(CONTRIBUTOR, next_draft.collection.id, 1)


async def test_preview_counts_direct_uses_and_compares_resolved_history(seeded: World) -> None:
    lake = seeded.lake
    parent = await lake.schemas.publish(ORG_ADMIN, "helio", "observations", None, STRICT)
    first = await lake.schemas.publish(ORG_ADMIN, "helio", "runs", parent.id, MINIMAL)
    await lake.catalogs.assign_schema(CATALOG_ADMIN, "heliophysics", first.id)
    child = await lake.schemas.publish(ORG_ADMIN, "helio", "solar", first.id, MINIMAL)
    pinned = await lake.collections.create(
        CONTRIBUTOR, "heliophysics", "solar-wind", "direct", schema_id=first.id
    )
    await lake.collections.create(CONTRIBUTOR, "heliophysics", "solar-wind", "inherited")
    new_parent = await lake.schemas.publish(
        ORG_ADMIN, "helio", "observations", None, MINIMAL, expected_version=1
    )
    current = await lake.schemas.resolved(READER, first.id)
    assert current["required"] == ["sensor"]
    proposal = await lake.schemas.preview(
        ORG_ADMIN, "helio", "runs", new_parent.id, MINIMAL, expected_version=1
    )
    assert proposal.latest_id == str(first.id)
    assert (proposal.catalogs, proposal.pins, proposal.children) == (1, 1, 1)
    assert (proposal.comparison.previous, proposal.comparison.current) == (1, 2)
    assert [(item.path, item.action) for item in proposal.comparison.items] == [
        ("/properties/sensor", "Removed"),
        ("/required/sensor", "Removed"),
    ]
    second = await lake.schemas.publish(
        ORG_ADMIN, "helio", "runs", new_parent.id, MINIMAL, expected_version=1
    )
    assert second.extends_id == new_parent.id
    assert proposal.comparison == await lake.schemas.changes(READER, second.id)
    assert proposal.resolved == await lake.schemas.resolved(READER, second.id)
    assert await lake.schemas.get(READER, first.id) == first
    assert await lake.schemas.resolved(READER, child.id) == current
    assert await lake.collections.get(CONTRIBUTOR, pinned.collection.id) == pinned
    assert (await lake.catalogs.get(READER, "heliophysics")).schema.id == first.id
    again = await lake.schemas.preview(
        ORG_ADMIN, "helio", "runs", None, MINIMAL, expected_version=2
    )
    assert (again.catalogs, again.pins, again.children) == (0, 0, 0)


async def test_review_and_publication_enforce_scope_and_latest_version(seeded: World) -> None:
    lake = seeded.lake
    await lake.organizations.create(PLATFORM_ADMIN, "geo")
    other = await lake.schemas.publish(PLATFORM_ADMIN, "geo", "runs", None, MINIMAL)
    await lake.schemas.publish(ORG_ADMIN, "helio", "runs", None, MINIMAL)
    for operation in (lake.schemas.preview, lake.schemas.publish):
        with pytest.raises(VersionConflict) as stale:
            await operation(ORG_ADMIN, "helio", "runs", None, MINIMAL)
        assert stale.value.current_version == 1
        with pytest.raises(VersionConflict):
            await operation(ORG_ADMIN, "helio", "new", None, MINIMAL, expected_version=1)
        with pytest.raises(SchemaScope):
            await operation(PLATFORM_ADMIN, "helio", "new", other.id, MINIMAL)
        with pytest.raises(Forbidden):
            await operation(CATALOG_ADMIN, "helio", "new", None, MINIMAL)


async def test_mutating_an_authored_copy_cannot_replace_a_publication(seeded: World) -> None:
    schemas = seeded.lake.schemas
    draft = {"type": "object", "properties": {"x": {"type": "string"}}}
    entry = await schemas.publish(ORG_ADMIN, "helio", "runs", None, draft)
    entry.document["properties"]["x"]["type"] = "integer"
    copy = await schemas.get(READER, entry.id)
    assert copy.document["properties"]["x"]["type"] == "string"
    copy.document.clear()
    listing = await schemas.list(READER, "helio", None, None)
    listing.items[0].document.clear()
    assert (await schemas.get(READER, entry.id)).document["type"] == "object"


async def test_reading_and_editing_resolved_copies_cannot_change_validation(seeded: World) -> None:
    lake = seeded.lake
    draft = await lake.collections.create(CONTRIBUTOR, "heliophysics", "solar-wind", "wind")
    cid = draft.collection.id
    for document in (
        await lake.schemas.resolved(READER, draft.schema.id),
        await lake.catalogs.resolved_schema(READER, "heliophysics"),
        await lake.collections.resolved_schema(CONTRIBUTOR, cid),
    ):
        document["required"].clear()
    with pytest.raises(MetadataInvalid):
        await lake.collections.activate(CONTRIBUTOR, cid, 1)


async def test_only_future_catalogs_take_the_new_default_version(seeded: World) -> None:
    lake = seeded.lake
    first = await lake.schemas.publish(ORG_ADMIN, "helio", "huron-base", None, MINIMAL)
    await lake.catalogs.create(ORG_ADMIN, "helio", "early")
    second = await lake.schemas.publish(
        ORG_ADMIN, "helio", "huron-base", None, STRICT, expected_version=1
    )
    assert (await lake.catalogs.get(ORG_ADMIN, "early")).schema.id == first.id
    assert (await lake.catalogs.create(ORG_ADMIN, "helio", "late")).schema.id == second.id


async def test_existing_pin_keeps_working_when_a_local_root_is_published(seeded: World) -> None:
    lake = seeded.lake
    catalog = await lake.catalogs.get(READER, "heliophysics")
    legacy = await lake.schemas.publish(ORG_ADMIN, "helio", "legacy", catalog.schema.id, MINIMAL)
    draft = await lake.collections.create(
        CONTRIBUTOR, "heliophysics", "solar-wind", "quiet", dict(VALID_METADATA), legacy.id
    )
    cid = draft.collection.id
    await lake.schemas.publish(ORG_ADMIN, "helio", "huron-base", None, MINIMAL)
    edited = await lake.collections.update(CONTRIBUTOR, cid, 1, Update(schema_override=STRICT))
    assert edited.collection.schema_id == legacy.id
    assert [problem["rule"] for problem in edited.problems] == ["required"]
    await lake.collections.update(
        CONTRIBUTOR, cid, 2, Update(metadata_patch={"sensor": "x"}, schema_id=legacy.id)
    )
    active = await lake.collections.activate(CONTRIBUTOR, cid, 3)
    assert active.collection.schema_id == legacy.id
    await lake.collections.update(CONTRIBUTOR, cid, 4, Update(schema_id=None))
    with pytest.raises(SchemaScope):
        await lake.collections.update(CONTRIBUTOR, cid, 5, Update(schema_id=legacy.id))
