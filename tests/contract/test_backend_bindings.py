"""Run the same Polaris binding operations on each transaction adapter."""

import asyncio
from dataclasses import replace

import pytest

from huron.core.lake.bindings.models import Binding, NativeTarget
from huron.core.lake.bootstrap import Lake, bootstrap, build_lake
from huron.core.lake.errors import VersionConflict
from huron.core.lake.transaction import UnitOfWork
from huron.pkg.errors import Conflict, Invalid
from tests.support.clock import frozen
from tests.support.lake import PLATFORM_ADMIN as ADMIN
from tests.support.lake import SETTINGS

pytestmark = pytest.mark.contract


@pytest.fixture
async def lake(binding_store: UnitOfWork) -> Lake:
    """An enabled deployment with an empty organization."""
    settings = replace(SETTINGS, polaris_enabled=True)
    clock = frozen()
    await bootstrap(binding_store, clock, settings)
    lake = build_lake(binding_store, clock, settings)
    await lake.organizations.create(ADMIN, "earth", "Earth", "")
    return lake


async def test_new_catalogs_start_independently_unlinked(lake: Lake) -> None:
    for name in ("north", "south"):
        catalog = await lake.catalogs.create(ADMIN, "earth", name)
        binding = await lake.bindings.get(ADMIN, name)
        assert binding.catalog_id == catalog.catalog.id
        assert binding.revision == 0 and binding.state == "unlinked"


NATIVE = NativeTarget("local", "one", "mission", (), "9100000000000000001")
NAMESPACE = replace(NATIVE, namespace=("a.b",), identity="child")


async def test_reverse_lookup_requires_the_exact_current_native_address(
    lake: Lake, binding_store: UnitOfWork
) -> None:
    await lake.catalogs.create(ADMIN, "earth", "north")
    before = await lake.bindings.get(ADMIN, "north")
    root = await lake.bindings.link(ADMIN, "north", before.fingerprint(), NATIVE)
    await lake.namespaces.create(ADMIN, "north", "", "wind", True)
    before = await lake.bindings.get(ADMIN, "north", "wind")
    child = await lake.bindings.link(ADMIN, "north", before.fingerprint(), NAMESPACE, "wind")
    async with binding_store.transaction(snapshot=True) as tx:
        resolve = tx.bindings.resolve
        assert await resolve("local", "one", "mission", ()) == root
        assert await resolve("local", "one", "mission", ("a.b",)) == replace(
            child, parent_revision=None
        )
        assert await resolve("local", "one", "mission", ("a", "b")) is None
        assert await resolve("other", "one", "mission", ("a.b",)) is None
        assert await resolve("local", "two", "mission", ("a.b",)) is None
        assert await resolve("local", "one", "Mission", ("a.b",)) is None
    await lake.bindings.unlink(ADMIN, "north", child.fingerprint(), "wind")
    async with binding_store.transaction(snapshot=True) as tx:
        assert await tx.bindings.resolve("local", "one", "mission", ("a.b",)) is None


async def test_two_claims_give_one_link_and_one_audit(lake: Lake) -> None:
    async def claim(name: str) -> Binding:
        current = await lake.bindings.get(ADMIN, name)
        return await lake.bindings.link(ADMIN, name, current.fingerprint(), NATIVE)

    await lake.organizations.create(ADMIN, "sky")
    await lake.catalogs.create(ADMIN, "earth", "north")
    await lake.catalogs.create(ADMIN, "sky", "south")
    results = await asyncio.gather(claim("north"), claim("south"), return_exceptions=True)
    assert sum(isinstance(item, Conflict) for item in results) == 1
    assert sum(isinstance(item, Binding) for item in results) == 1
    events = []
    for name in ("north", "south"):
        binding = await lake.bindings.get(ADMIN, name)
        assert binding.revision == int(binding.target is not None)
        page = await lake.audit.for_catalog(ADMIN, name)
        events.extend(entry for entry in page.items if entry.action == "binding.link")
    assert len(events) == 1
    assert events[0].detail == {"revision": 1, "actor_user_id": str(ADMIN.user_id)}


async def test_only_an_explicit_unlink_can_release_a_claim(
    lake: Lake, binding_store: UnitOfWork
) -> None:
    await lake.catalogs.create(ADMIN, "earth", "north")
    await lake.catalogs.create(ADMIN, "earth", "south")
    first = await lake.bindings.get(ADMIN, "north")
    other = await lake.bindings.get(ADMIN, "south")
    with pytest.raises(Conflict):
        await lake.bindings.unlink(ADMIN, "north", first.fingerprint())
    with pytest.raises(Invalid):
        await lake.bindings.link(ADMIN, "north", first.fingerprint(), NAMESPACE)
    linked = await lake.bindings.link(ADMIN, "north", first.fingerprint(), NATIVE)
    assert linked.state == "unverified" and linked.revision == 1
    assert linked.target == NATIVE
    with pytest.raises(Conflict):
        await lake.catalogs.delete(ADMIN, "north")
    with pytest.raises(Conflict):
        await lake.bindings.link(ADMIN, "north", linked.fingerprint(), replace(NATIVE, realm="two"))
    for target in (replace(NATIVE, identity="other"), replace(NATIVE, catalog="alias")):
        with pytest.raises(Conflict):
            await lake.bindings.link(ADMIN, "south", other.fingerprint(), target)
    disabled = build_lake(binding_store, frozen(), SETTINGS)
    assert await disabled.bindings.get(ADMIN, "north") == linked
    with pytest.raises(Conflict):
        await disabled.bindings.unlink(ADMIN, "north", linked.fingerprint())
    released = await lake.bindings.unlink(ADMIN, "north", linked.fingerprint())
    assert released.revision == 2 and released.target is None
    with pytest.raises(VersionConflict):
        await lake.bindings.link(ADMIN, "north", first.fingerprint(), NATIVE)
    again = await lake.bindings.link(ADMIN, "north", released.fingerprint(), NATIVE)
    assert again.revision == 3 and again.fingerprint() != linked.fingerprint()
    with pytest.raises(VersionConflict):
        await lake.bindings.unlink(ADMIN, "north", linked.fingerprint())
    await lake.bindings.unlink(ADMIN, "north", again.fingerprint())
    await lake.bindings.link(ADMIN, "south", other.fingerprint(), NATIVE)
    await lake.catalogs.delete(ADMIN, "north")
    await lake.catalogs.create(ADMIN, "earth", "north")
    with pytest.raises(VersionConflict):
        await lake.bindings.link(ADMIN, "north", first.fingerprint(), NATIVE)


async def test_parent_scope_and_revision_survive_local_and_native_name_differences(
    lake: Lake,
) -> None:
    await lake.organizations.create(ADMIN, "sky")
    await lake.catalogs.create(ADMIN, "earth", "north")
    await lake.catalogs.create(ADMIN, "sky", "south")
    await lake.namespaces.create(ADMIN, "north", "", "wind", True)
    before = await lake.bindings.get(ADMIN, "north", "wind")
    with pytest.raises(Conflict):
        await lake.bindings.link(ADMIN, "north", before.fingerprint(), NAMESPACE, "wind")
    foreign = replace(NATIVE, realm="other")
    for name, target in [("north", NATIVE), ("south", foreign)]:
        root = await lake.bindings.get(ADMIN, name)
        await lake.bindings.link(ADMIN, name, root.fingerprint(), target)
    parent = await lake.bindings.get(ADMIN, "north")
    current = await lake.bindings.get(ADMIN, "north", "wind")
    assert current.parent_revision == 1
    with pytest.raises(VersionConflict):
        await lake.bindings.link(ADMIN, "north", before.fingerprint(), NAMESPACE, "wind")
    for invalid in (
        NATIVE,
        replace(NAMESPACE, realm="other"),
        replace(NAMESPACE, catalog="unknown"),
        replace(NAMESPACE, deployment="other"),
        replace(NAMESPACE, namespace=("a", "b")),
    ):
        with pytest.raises(Conflict):
            await lake.bindings.link(ADMIN, "north", current.fingerprint(), invalid, "wind")
    child = await lake.bindings.link(ADMIN, "north", current.fingerprint(), NAMESPACE, "wind")
    assert child == await lake.bindings.get(ADMIN, "north", "wind")
    with pytest.raises(Conflict):
        await lake.namespaces.delete(ADMIN, "north", "wind")
    with pytest.raises(Conflict):
        await lake.bindings.unlink(ADMIN, "north", parent.fingerprint())
    await lake.namespaces.create(ADMIN, "north", "wind", "sun", True)
    nested = await lake.bindings.get(ADMIN, "north", "wind.sun")
    leaf = replace(NAMESPACE, namespace=("a.b", "c/d"), identity="leaf")
    link = await lake.bindings.link(ADMIN, "north", nested.fingerprint(), leaf, "wind.sun")
    assert (await lake.bindings.get(ADMIN, "north", "wind.sun")).target == leaf
    with pytest.raises(Conflict):
        await lake.bindings.unlink(ADMIN, "north", child.fingerprint(), "wind")
    await lake.bindings.unlink(ADMIN, "north", link.fingerprint(), "wind.sun")
    await lake.namespaces.delete(ADMIN, "north", "wind.sun")
    await lake.bindings.unlink(ADMIN, "north", child.fingerprint(), "wind")
    await lake.namespaces.delete(ADMIN, "north", "wind")
    await lake.bindings.unlink(ADMIN, "north", parent.fingerprint())


@pytest.mark.parametrize(
    "value",
    [
        ("", "a", "b", (), "c"),
        ("a", "b" * 65, "c", (), "d"),
        ("a", "b", "c", (), ""),
        ("a", "b", "c", (), "d" * 129),
        ("a", "b", " ", (), "c"),
        ("a", "b", "c", ("a\x1fb",), "d"),
        ("a", "b", "c", ("part",) * 17, "d"),
        ("a", "b", "c", ("é" * 512,), "d"),
    ],
)
def test_native_identity_and_address_have_explicit_bounds(
    value: tuple[str, str, str, tuple[str, ...], str],
) -> None:
    with pytest.raises(Invalid):
        NativeTarget(*value)


def test_exact_limits_preserve_native_names_and_large_identifiers() -> None:
    parts = ("é" * 504, *("a" for _ in range(15)))
    target = NativeTarget("a" * 64, "b" * 64, "c", parts, "9" * 128)
    assert target.as_dict()["namespace"] == list(parts)
    assert target.as_dict()["identity"] == "9" * 128
