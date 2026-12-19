"""Preserve local descriptions and verify both ends of each assertion."""

import asyncio
from dataclasses import replace
from uuid import UUID, uuid4

import pytest

from huron.core.lake.assets.models import Asset, NativeKind
from huron.core.lake.bindings.models import NativeTarget
from huron.core.lake.bootstrap import Lake, bootstrap, build_lake
from huron.core.lake.collections.errors import MetadataInvalid
from huron.core.lake.collections.models import Update
from huron.core.lake.errors import VersionConflict
from huron.core.lake.schemas.errors import SchemaScope
from huron.core.lake.transaction import UnitOfWork
from huron.core.metastore.postgres import PostgresStore
from huron.core.security.rbac import Role
from huron.pkg.errors import Conflict, Forbidden, Invalid, NotFound
from huron.pkg.paging import InvalidCursor, decode_cursor, encode_cursor
from tests.support.clock import frozen
from tests.support.lake import PLATFORM_ADMIN as ADMIN
from tests.support.lake import SETTINGS, STRANGER, VALID_METADATA, actor

pytestmark = pytest.mark.contract


@pytest.fixture
async def lake(binding_store: UnitOfWork) -> Lake:
    """Two independently authorized catalogs with local descriptions."""
    settings = replace(SETTINGS, polaris_enabled=True)
    clock = frozen()
    await bootstrap(binding_store, clock, settings)
    assert ADMIN.user_id is not None
    async with binding_store.transaction() as tx:
        await tx.grants.remember_user(ADMIN.user_id, "https://issuer.test", ADMIN.subject)
    lake = build_lake(binding_store, clock, settings)
    await lake.organizations.create(ADMIN, "earth")
    for catalog in ("north", "south"):
        await lake.catalogs.create(ADMIN, "earth", catalog)
        await lake.namespaces.create(ADMIN, catalog, "", "lab", True)
    return lake


async def test_renaming_a_field_preserves_the_old_concept_and_profile(lake: Lake) -> None:
    old = await lake.schemas.publish(
        ADMIN,
        "earth",
        "radiance",
        None,
        {"type": "object", "properties": {"band": {"type": "string"}}},
    )
    before = await lake.schemas.publish_mapping(ADMIN, old.id, {"band": "urn:science:band"})
    newer = await lake.schemas.publish(
        ADMIN,
        "earth",
        "radiance",
        None,
        {"type": "object", "properties": {"channel": {"type": "string"}}},
        expected_version=1,
    )
    after = await lake.schemas.publish_mapping(ADMIN, newer.id, {"channel": "urn:science:band"})
    assert before.fields["band"] == after.fields["channel"]
    assert before.schema_id == old.id and after.schema_id == newer.id
    assert before != after and before.id != after.id
    assert await lake.schemas.mapping(ADMIN, before.id) == before


async def test_representations_retain_the_original_schema_evidence_and_both_permissions(
    lake: Lake,
) -> None:
    for name in ("north", "south"):
        await link(lake, name)
        await lake.grants.set_catalog_role(ADMIN, name, Role.READER, [name])
    profile = await lake.schemas.publish(
        ADMIN,
        "earth",
        "radiance",
        None,
        {"type": "object", "properties": {"band": {"type": "string"}}, "required": ["band"]},
    )
    mapping = await lake.schemas.publish_mapping(ADMIN, profile.id, {"band": "urn:science:band"})
    file = await lake.collections.create(
        ADMIN, "north", "lab", "flight", {"band": "red", **VALID_METADATA}, schema_id=profile.id
    )
    source = (await lake.collections.activate(ADMIN, file.collection.id, 1)).collection
    original = await lake.assets.describe_collection(
        ADMIN, source.id, source.version, mapping.id, "original"
    )
    assert original.reference == str(source.id)
    assert original.metadata == source.metadata
    assert original.kind == "collection" and original.revision == source.version
    array = await native(lake, "north", mapping.id, "icechunk", "original")
    calibrated = await native(lake, "north", mapping.id, "icechunk", "calibrated")
    summary = await native(lake, "south", mapping.id, "iceberg", "summary")
    assert (array.level, calibrated.level, summary.level) == ("original", "calibrated", "summary")
    same = await lake.assets.relate(ADMIN, array.id, original.id, "equivalent", "Manifest 3")
    derived = await lake.assets.relate(
        ADMIN, calibrated.id, array.id, "derived_from", "Pipeline 17"
    )
    related = await lake.assets.relate(ADMIN, summary.id, calibrated.id, "related", "Report 8")
    renamed = await lake.schemas.publish(
        ADMIN,
        "earth",
        "radiance",
        None,
        {"type": "object", "properties": {"channel": {"type": "string"}}},
        expected_version=1,
    )
    await lake.schemas.publish_mapping(ADMIN, renamed.id, {"channel": "urn:science:band"})
    await lake.schemas.publish_mapping(
        ADMIN, profile.id, {"band": "urn:science:new"}, expected_version=1
    )
    both = actor("user", "north", "south")
    assert await lake.assets.location(both, summary.id) == ("south", "lab")
    first = await lake.assets.listing(both, "north", "lab", 2, None)
    assert list(first.items) == [calibrated, array] and first.next_cursor
    scope, _ = decode_cursor(first.next_cursor)
    with pytest.raises(InvalidCursor):
        await lake.assets.listing(both, "north", "lab", 2, encode_cursor([scope, "invalid"]))
    second = await lake.assets.listing(both, "north", "lab", 2, first.next_cursor)
    assert list(second.items) == [original] and second.next_cursor is None
    latest = await lake.schemas.mappings(both, profile.id, 1, None)
    assert latest.items[0].version == 2 and latest.next_cursor
    previous = await lake.schemas.mappings(both, profile.id, 1, latest.next_cursor)
    assert list(previous.items) == [mapping]
    edges = await lake.assets.relationships(both, calibrated.id, 1, None)
    assert list(edges.items) == [related] and edges.next_cursor
    assert list(
        (await lake.assets.relationships(both, calibrated.id, 1, edges.next_cursor)).items
    ) == [derived]
    for assertion in (same, derived, related):
        record = await lake.assets.relationship(both, assertion.relationship.id)
        assert record == assertion
        assert record.source_mapping == mapping == record.target_mapping
        assert record.relationship.created_by == ADMIN.subject
    assert (await lake.assets.get(both, array.id)).mapping_id == mapping.id
    assert (await lake.schemas.mapping(both, mapping.id)).fields == {"band": "urn:science:band"}
    for group, visible, hidden in (("south", summary, calibrated), ("north", calibrated, summary)):
        reader = actor("viewer", group)
        assert await lake.assets.get(reader, visible.id) == visible
        with pytest.raises(NotFound):
            await lake.assets.get(reader, hidden.id)
        with pytest.raises(NotFound):
            await lake.assets.relationship(reader, related.relationship.id)
        with pytest.raises(NotFound):
            await lake.assets.relate(reader, summary.id, calibrated.id, "related", "Report 8")
    with pytest.raises(Forbidden):
        await lake.assets.relate(both, array.id, original.id, "equivalent", "Claim")
    for catalog in ("north", "south"):
        await lake.grants.set_catalog_role(ADMIN, catalog, Role.READER, [])
        with pytest.raises(NotFound):
            await lake.assets.relationship(both, related.relationship.id)
        await lake.grants.set_catalog_role(ADMIN, catalog, Role.READER, [catalog])
    await lake.assets.relate(ADMIN, summary.id, calibrated.id, "related", "Report 9")
    remaining = await lake.assets.relationships(actor("viewer", "north"), calibrated.id, 1, None)
    assert list(remaining.items) == [derived] and remaining.next_cursor is None
    updated = await lake.collections.update(
        ADMIN, source.id, source.version, Update(metadata_patch={"band": "blue"})
    )
    assert (await lake.assets.get(both, original.id)).metadata["band"] == "red"
    await lake.collections.delete(ADMIN, source.id, updated.collection.version)
    with pytest.raises(NotFound):
        await lake.assets.relationship(ADMIN, same.relationship.id)
    old = await lake.bindings.get(ADMIN, "south", "lab")
    assert old.target
    empty = await lake.bindings.unlink(ADMIN, "south", old.fingerprint(), "lab")
    await lake.bindings.link(ADMIN, "south", empty.fingerprint(), old.target, "lab")
    with pytest.raises(NotFound):
        await lake.assets.relationship(ADMIN, related.relationship.id)
    assert await lake.assets.relationship(ADMIN, derived.relationship.id) == derived


async def link(lake: Lake, catalog: str) -> None:
    """Bind one catalog and namespace to explicit native identities."""
    for path, parts in [(None, ()), ("lab", ("lab",))]:
        before = await lake.bindings.get(ADMIN, catalog, path)
        target = NativeTarget("local", "test", catalog, parts, f"{catalog}-{path}")
        await lake.bindings.link(ADMIN, catalog, before.fingerprint(), target, path)


async def native(lake: Lake, catalog: str, mapping_id: UUID, kind: NativeKind, level: str) -> Asset:
    """Describe a registration by its opaque identity, without remote operations."""
    parent = await lake.bindings.get(ADMIN, catalog, "lab")
    assert parent.namespace_id
    return await lake.assets.describe_native(
        ADMIN,
        catalog,
        "lab",
        namespace_id=parent.namespace_id,
        revision=parent.revision,
        kind=kind,
        reference=f"opaque-{level}",
        mapping_id=mapping_id,
        level=level,
        metadata={"band": "red"},
    )


async def test_mappings_validate_fields_and_reviewed_version_in_the_original_scope(
    lake: Lake,
) -> None:
    schema_id = (await lake.catalogs.get(ADMIN, "north")).catalog.schema_id
    for fields in ({}, {"missing": "urn:title"}, {"title": " "}, {"title": "a" * 257}):
        with pytest.raises(Invalid):
            await lake.schemas.publish_mapping(ADMIN, schema_id, fields)
    fields = {"title": "urn:title"}
    first = await lake.schemas.publish_mapping(ADMIN, schema_id, fields)
    fields["title"] = "changed"
    assert first.version == 1 and first.fields == {"title": "urn:title"}
    with pytest.raises(VersionConflict):
        await lake.schemas.publish_mapping(ADMIN, schema_id, fields)
    second = await lake.schemas.publish_mapping(ADMIN, schema_id, fields, expected_version=1)
    assert second.version == 2 and second.id != first.id
    assert (await lake.schemas.mapping(ADMIN, first.id)).fields["title"] == "urn:title"
    with pytest.raises(NotFound):
        await lake.schemas.mapping(ADMIN, uuid4())
    org_profile = await lake.schemas.publish(
        ADMIN, "earth", "custom", schema_id, {"type": "object"}
    )
    inherited = await lake.schemas.publish_mapping(ADMIN, org_profile.id, {"title": "urn:title"})
    with pytest.raises(NotFound) as hidden:
        await lake.schemas.mapping(STRANGER, inherited.id)
    with pytest.raises(NotFound) as absent:
        await lake.schemas.mapping(STRANGER, uuid4())
    assert hidden.value.problem() == absent.value.problem()
    await lake.grants.set_catalog_role(ADMIN, "north", Role.READER, ["north"])
    with pytest.raises(Forbidden):
        await lake.schemas.publish_mapping(
            actor("reader", "north"), org_profile.id, fields, expected_version=1
        )


async def test_descriptions_refuse_drafts_stale_parents_and_unrelated_profiles(lake: Lake) -> None:
    base = (await lake.catalogs.get(ADMIN, "north")).catalog.schema_id
    mapping = await lake.schemas.publish_mapping(ADMIN, base, {"title": "urn:title"})
    draft = (await lake.collections.create(ADMIN, "north", "lab", "raw", VALID_METADATA)).collection
    with pytest.raises(Conflict):
        await lake.assets.describe_collection(
            ADMIN, draft.id, draft.version, mapping.id, "original"
        )
    item = (await lake.collections.activate(ADMIN, draft.id, draft.version)).collection
    with pytest.raises(VersionConflict):
        await lake.assets.describe_collection(ADMIN, item.id, draft.version, mapping.id, "original")
    with pytest.raises(Invalid):
        await lake.assets.describe_collection(ADMIN, item.id, item.version, mapping.id, " ")
    await lake.organizations.create(ADMIN, "other")
    schema = await lake.schemas.publish(ADMIN, "other", "custom", base, {"type": "object"})
    other = await lake.schemas.publish_mapping(ADMIN, schema.id, {"title": "urn:title"})
    with pytest.raises(Invalid):
        await lake.assets.describe_collection(ADMIN, item.id, item.version, other.id, "original")
    with pytest.raises(Conflict):
        await native(lake, "north", mapping.id, "icechunk", "original")
    await link(lake, "north")
    with pytest.raises(SchemaScope):
        await native(lake, "north", other.id, "icechunk", "original")
    with pytest.raises(MetadataInvalid):
        await native(lake, "north", mapping.id, "icechunk", "original")
    with pytest.raises(Invalid):
        await native(lake, "north", mapping.id, "icechunk", "a/b")
    with pytest.raises(NotFound):
        await native(lake, "north", uuid4(), "icechunk", "original")
    with pytest.raises(Invalid):
        await lake.assets.relate(ADMIN, item.id, item.id, "equivalent", "self")
    with pytest.raises(Invalid):
        await lake.assets.relate(ADMIN, item.id, uuid4(), "equivalent", " ")
    with pytest.raises(NotFound):
        await lake.assets.relationship(ADMIN, uuid4())
    with pytest.raises(NotFound):
        await lake.assets.get(ADMIN, uuid4())


async def test_an_assertion_cannot_follow_a_deleted_catalog(uow: PostgresStore) -> None:
    """Delete one endpoint while the assertion waits for the catalog lock."""
    settings = replace(SETTINGS, polaris_enabled=True)
    await bootstrap(uow, frozen(), settings)
    service = build_lake(uow, frozen(), settings)
    await service.organizations.create(ADMIN, "earth")
    entry = await service.schemas.publish(
        ADMIN,
        "earth",
        "local",
        None,
        {"type": "object", "properties": {"band": {"type": "string"}}},
    )
    mapping = await service.schemas.publish_mapping(ADMIN, entry.id, {"band": "urn:band"})
    for name in ("first", "second"):
        await service.catalogs.create(ADMIN, "earth", name)
        await service.namespaces.create(ADMIN, name, "", "lab", True)
        await link(service, name)
    left = await native(service, "first", mapping.id, "icechunk", "input")
    right = await native(service, "second", mapping.id, "iceberg", "output")
    async with asyncio.timeout(10), uow.transaction() as tx:
        await tx.lock_catalog(right.catalog_id)
        pending = asyncio.create_task(
            service.assets.relate(ADMIN, right.id, left.id, "derived_from", "summary 4")
        )
        while not await tx.connection.fetchval(
            "select exists(select from pg_locks where not granted "
            "and pg_backend_pid()=any(pg_blocking_pids(pid)))"
        ):
            assert not pending.done()
        await tx.namespaces.delete(right.namespace_id)
        await tx.catalogs.delete(right.catalog_id)
    with pytest.raises(NotFound):
        await pending
    async with uow.transaction() as tx:
        assert (
            await tx.connection.fetchval(
                "select count(*) from huron.audit where action='relationship.assert'"
            )
            == 0
        )
