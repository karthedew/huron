"""Authorized descriptions across two catalogs for memory, PostgreSQL and HTTP checks."""

from dataclasses import dataclass
from uuid import UUID

from huron.core.lake.assets.models import Asset
from huron.core.lake.bindings.models import NativeTarget
from huron.core.lake.bootstrap import Lake
from huron.core.security.rbac import Role
from tests.support.lake import PLATFORM_ADMIN as ADMIN

GROUP = "helio-readers"


@dataclass(frozen=True)
class Survey:
    """Published and private records for the same flight."""

    original: Asset
    cube: Asset
    calibrated: Asset
    summary: Asset
    draft: UUID
    edge: UUID


async def survey(lake: Lake) -> Survey:
    """Publish a source, two arrays and a derived table under separate grants."""
    await lake.organizations.create(ADMIN, "earth")
    for catalog in ("north", "south"):
        await lake.catalogs.create(ADMIN, "earth", catalog)
        await lake.namespaces.create(ADMIN, catalog, "", "lab", True)
        await lake.grants.set_catalog_role(ADMIN, catalog, Role.READER, [GROUP])
        for path, parts in [(None, ()), ("lab", ("lab",))]:
            before = await lake.bindings.get(ADMIN, catalog, path)
            target = NativeTarget("local", "test", catalog, parts, f"{catalog}-{path}")
            await lake.bindings.link(ADMIN, catalog, before.fingerprint(), target, path)
    await lake.grants.set_catalog_role(ADMIN, "north", Role.CONTRIBUTOR, [GROUP])
    schema = await lake.schemas.publish(
        ADMIN,
        "earth",
        "radiance",
        None,
        {"type": "object", "properties": {"band": {"type": "string"}}, "required": ["band"]},
    )
    mapping = await lake.schemas.publish_mapping(ADMIN, schema.id, {"band": "urn:science:band"})
    record = await lake.collections.create(
        ADMIN,
        "north",
        "lab",
        "observations",
        {"band": "infrared", "title": "Flight observation", "description": "Morning"},
        schema_id=schema.id,
    )
    data = (await lake.collections.activate(ADMIN, record.collection.id, 1)).collection
    original = await lake.assets.describe_collection(
        ADMIN, data.id, data.version, mapping.id, "original"
    )
    native = []
    for catalog, kind, level, label in [
        ("north", "icechunk", "original", "Cube"),
        ("north", "icechunk", "calibrated", "Calibration"),
        ("south", "iceberg", "summary", "Aardvark"),
    ]:
        parent = await lake.bindings.get(ADMIN, catalog, "lab")
        assert parent.namespace_id
        row = await lake.assets.describe_native(
            ADMIN,
            catalog,
            "lab",
            namespace_id=parent.namespace_id,
            revision=parent.revision,
            kind=kind,
            reference=f"opaque-{level}",
            mapping_id=mapping.id,
            level=level,
            metadata={
                "band": "infrared",
                "title": label + " flight",
                "labels": {"site": "loft"},
                "keywords": ["survey"],
            },
        )
        native.append(row)
    cube, calibrated, summary = native
    edge = await lake.assets.relate(ADMIN, summary.id, calibrated.id, "derived_from", "Report 8")
    draft = await lake.collections.create(
        ADMIN, "north", "lab", "private", {"title": "Abacus flight"}
    )
    return Survey(original, cube, calibrated, summary, draft.collection.id, edge.relationship.id)


async def withdraw(lake: Lake) -> None:
    """Keep read access to the source, but hide drafts and the summary catalog."""
    await lake.grants.set_catalog_role(ADMIN, "north", Role.CONTRIBUTOR, [])
    await lake.grants.set_catalog_role(ADMIN, "south", Role.READER, [])
