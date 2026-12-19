"""The store contract: every adapter of the lake's ports must pass these.

Each test takes a ``uow`` fixture (a :class:`UnitOfWork` over an empty store); the modules that
import this suite provide it for the in-memory store and for PostgreSQL.
"""

import uuid
from collections.abc import Sequence
from dataclasses import replace
from datetime import timedelta

import pytest

from huron.core.lake.audit.models import Action, AuditEntry, ObjectType
from huron.core.lake.collections.models import Search, State
from huron.core.lake.discovery import Discovery, Query
from huron.core.lake.errors import NameTaken
from huron.core.lake.listing import Listed, ListOrder, Position, SortDirection, SortField
from huron.core.lake.organizations.configuration import AuthorizationConfig
from huron.core.lake.schemas.models import SchemaIdentity, SchemaUsage
from huron.core.lake.storage.models import Backends, Directory, Profile
from huron.core.lake.storage.operations import check_unreserved, reserve
from huron.core.lake.transaction import UnitOfWork
from huron.core.security.broker.keys import generate_key
from huron.core.security.rbac import PLATFORM, Actor, Role, Scope, Visibility
from huron.pkg.canonical import canonical_bytes
from huron.pkg.errors import Conflict, Invalid, NotFound
from huron.pkg.identifiers import new_id
from huron.pkg.paging import InvalidCursor
from tests.support.catalog import catalog, collection, namespace, organization, schema, tree
from tests.support.clock import START, frozen

SHA = "f" * 64


async def test_ordered_views_include_exact_pins_counts_and_storage(uow: UnitOfWork) -> None:
    """Both adapters use the same order, schema references and draft policy."""
    org, cat, ns = await tree(uow)
    other = catalog(org, cat.schema_id, "hidden")
    pin = schema(org.id, "pin")
    child = namespace(cat, f"{ns.path}.child", ns)
    draft = collection(cat, ns, "draft", state=State.DRAFT)
    huge = 2**100 + 1
    first = replace(
        collection(cat, ns, "a", metadata={"amount": huge}),
        schema_id=pin.id,
        schema_override={"amount": huge},
    )
    second = collection(cat, child, "b")
    visible = Visibility(False, frozenset({org.id}), frozenset({cat.id}))
    async with uow.transaction() as tx:
        await tx.catalogs.insert(other)
        await tx.schemas.insert(pin)
        await tx.namespaces.insert(child)
        for row in [draft, first, second]:
            await tx.collections.insert(row)
        for uid, kind in [(cat.id, "catalog"), (ns.id, "namespace"), (first.id, "collection")]:
            await tx.directories.insert(Directory(uid, org.id, cat.id, kind, "main", "sig", kind))
        assert not await tx.grants.assignments([], None)
        for granted in (cat, other):
            await tx.grants.replace(Scope.catalog(granted.id), Role.READER, ["vis"], "seed")
        assert set(await tx.grants.assignments(["vis"], new_id())) == {
            (Scope.catalog(granted.id), Role.READER, org.id) for granted in (cat, other)
        }
        assert await tx.organizations.visible_catalog_counts([], visible) == {}
        assert await tx.organizations.visible_catalog_counts([org.id], visible) == {org.id: 1}
        full = replace(visible, managed_organization_ids=frozenset({org.id}))
        assert await tx.organizations.visible_catalog_counts([org.id], full) == {org.id: 2}
        assert await tx.organizations.visible_page(visible, None, 1) == [(org, 1)]
        assert await tx.organizations.visible_page(full, None, 1) == [(org, 2)]
        assert not await tx.organizations.visible_page(full, org.name, 1)
        assert not await tx.organizations.visible_page(
            replace(visible, organization_ids=frozenset()), None, 1
        )
        assert not await tx.catalogs.views([])
        assert not await tx.namespaces.views(cat, [], False)
        assert not await tx.collections.views(cat, [])
        catalogs = await tx.catalogs.views([other, replace(cat, schema_id=pin.id)])
        assert [v.namespace_count for v in catalogs] == [0, 2]
        assert [v.storage for v in catalogs] == [False, True]
        assert catalogs[1].schema == pin.ref
        rows = await tx.namespaces.views(cat, [child, ns], False)
        assert [(r.collection_count, r.namespace_count, r.storage) for r in rows] == [
            (1, 0, False),
            (1, 1, True),
        ]
        assert (await tx.namespaces.views(cat, [ns], True))[0].collection_count == 2
        assert await tx.collections.names(ns.id, {State.ACTIVE}, None, 1) == ["a"]
        assert await tx.collections.names(ns.id, set(State), "a", 1) == ["draft"]
        assert await tx.collections.names(ns.id, set(), None, 10) == []
        collections = await tx.collections.views(cat, [second, first])
        assert [v.namespace_path for v in collections] == [child.path, ns.path]
        assert [v.schema.id for v in collections] == [cat.schema_id, pin.id]
        assert [v.storage for v in collections] == [None, "pending"]
        assert collections[1].collection == first


async def test_direct_grants_are_idempotent_and_independent_of_groups(uow: UnitOfWork) -> None:
    org, cat, _ = await tree(uow)
    user = new_id()
    scopes = (
        (PLATFORM, Role.PLATFORM_ADMIN),
        (Scope.organization(org.id), Role.READER),
        (Scope.catalog(cat.id), Role.CONTRIBUTOR),
    )
    async with uow.transaction() as tx:
        assert not await tx.grants.user_exists(user)
        for _ in range(2):
            await tx.grants.remember_user(user, "https://issuer.test", "person-42")
        assert await tx.grants.user_exists(user)
        for scope, role in scopes:
            assert await tx.grants.change_user_role(scope, role, user, True)
            assert not await tx.grants.change_user_role(scope, role, user, True)
            await tx.grants.replace(scope, role, ["new-group"], "admin")
            assert await tx.grants.users_at(scope) == [(role, user)]
        assert set(await tx.grants.roles_for_user(user)) == set(scopes)
        for scope, role in scopes:
            assert await tx.grants.change_user_role(scope, role, user, False)
            assert not await tx.grants.change_user_role(scope, role, user, False)
        assert not await tx.grants.roles_for_user(user)
        assert set(await tx.grants.roles_for_groups(["new-group"])) == set(scopes)


async def test_platform_group_creator_tracks_only_the_original_platform_grant(
    uow: UnitOfWork,
) -> None:
    """An independent group grant keeps its creator when bootstrap adds another group."""
    org, _, _ = await tree(uow)
    async with uow.transaction() as tx:
        grants = tx.grants
        await grants.replace(Scope.organization(org.id), Role.ORG_ADMIN, ["ops"], "owner")
        assert await grants.platform_group_creator("ops") is None
        await grants.replace(PLATFORM, Role.PLATFORM_ADMIN, ["ops"], "admin")
        await grants.replace(PLATFORM, Role.PLATFORM_ADMIN, ["ops", "root"], "bootstrap")
        assert await grants.platform_group_creator("ops") == "admin"
        assert await grants.platform_group_creator("root") == "bootstrap"
        await grants.replace(PLATFORM, Role.PLATFORM_ADMIN, ["root"], "bootstrap")
        assert await grants.platform_group_creator("ops") is None


async def test_only_matching_policies_and_current_accounts_grant_authority(uow: UnitOfWork) -> None:
    """A configured account and a direct grant have independent lifetimes."""
    user = new_id()
    admin = (PLATFORM, Role.PLATFORM_ADMIN, None)
    initial = AuthorizationConfig(1, SHA, "", user, "accounts", ("org",), False)
    async with uow.transaction() as tx:
        grants = tx.grants
        assert await grants.configuration() is None
        await grants.save_configuration(initial)
        assert await grants.configuration() == initial
        assert not await grants.assignments([], None, policy="accounts")
        assert not await grants.assignments([], user)
        assert await grants.assignments([], user, policy="accounts") == [admin]
        assert await grants.users_at(PLATFORM) == []
        await grants.remember_user(user, "idp", "u")
        await grants.change_user_role(PLATFORM, Role.PLATFORM_ADMIN, user, True)
        assert await grants.assignments([], user, policy="accounts") == [admin]
        current = AuthorizationConfig(2, SHA, "ops", None, None, (), True)
        await grants.save_configuration(current)
        await grants.replace(PLATFORM, Role.PLATFORM_ADMIN, ["ops"], "bootstrap")
        assert not await grants.assignments(["ops"], user, policy="accounts")
        assert await grants.assignments([], user) == [admin]
        assert await grants.assignments(["ops"], None) == [admin]
    for stale in (initial, current):
        with pytest.raises(Conflict):
            async with uow.transaction() as tx:
                await tx.grants.save_configuration(stale)
    async with uow.transaction() as tx:
        assert await tx.grants.configuration() == current


async def test_a_failed_transaction_leaves_nothing_behind(uow: UnitOfWork) -> None:
    org = organization()
    with pytest.raises(RuntimeError):
        async with uow.transaction() as tx:
            await tx.organizations.insert(org)
            raise RuntimeError("boom")
    async with uow.transaction() as tx:
        assert await tx.organizations.get(org.id) is None


async def test_organizations(uow: UnitOfWork) -> None:
    a, b = organization("alpha"), organization("beta")
    async with uow.transaction() as tx:
        await tx.organizations.insert(b)
        await tx.organizations.insert(a)
    async with uow.transaction() as tx:
        assert await tx.organizations.get(a.id) == a
        assert await tx.organizations.get_by_name("beta") == b
        assert await tx.organizations.get_by_name("gamma") is None
        assert [o.name for o in await tx.organizations.list(None, None, 10)] == ["alpha", "beta"]
        assert [o.name for o in await tx.organizations.list(None, "alpha", 10)] == ["beta"]
        assert [o.name for o in await tx.organizations.list({b.id}, None, 10)] == ["beta"]
        assert await tx.organizations.list(set(), None, 10) == []
        assert [o.name for o in await tx.organizations.list(None, None, 1)] == ["alpha"]
        assert await tx.organizations.catalog_count(a.id) == 0
    with pytest.raises(NameTaken):
        async with uow.transaction() as tx:
            await tx.organizations.insert(organization("alpha"))
    changed = replace(a, name="ignored", display_name="Alpha!", description="new", version=2)
    async with uow.transaction() as tx:
        await tx.organizations.update(changed)
        with pytest.raises(NotFound):
            await tx.organizations.update(organization("ghost"))
    async with uow.transaction() as tx:
        assert await tx.organizations.get(a.id) == replace(
            a, display_name="Alpha!", description="new", version=2
        )
        assert await tx.organizations.get_by_name("ghost") is None
    async with uow.transaction() as tx:
        await tx.organizations.delete(a.id)
        assert await tx.organizations.get(a.id) is None


async def test_the_bootstrap_lock_can_be_taken_twice_in_one_transaction(uow: UnitOfWork) -> None:
    async with uow.transaction() as tx:
        await tx.lock_bootstrap()
        await tx.lock_bootstrap()


async def test_authority_and_organization_locks_are_reentrant(uow: UnitOfWork) -> None:
    """One transaction can revisit a protected scope without blocking itself."""
    owner = new_id()
    async with uow.transaction() as tx:
        for _ in range(2):
            await tx.lock_authority(PLATFORM)
            await tx.lock_authority(Scope.organization(owner), exclusive=True)
            await tx.lock_organization(owner)


async def test_catalogs(uow: UnitOfWork) -> None:
    org, cat, _ = await tree(uow)
    other_org = organization("geo")
    async with uow.transaction() as tx:
        await tx.organizations.insert(other_org)
        base = await tx.schemas.latest(None, "huron-base")
        assert base is not None
        geo = catalog(other_org, base.id, "geophysics")
        await tx.catalogs.insert(geo)
    async with uow.transaction() as tx:
        assert await tx.catalogs.get(cat.id) == cat
        assert await tx.catalogs.get_by_name("geophysics") == geo
        names = lambda rows: [c.name for c in rows]  # noqa: E731
        assert names(await tx.catalogs.list(None, None, None, 10)) == ["geophysics", "heliophysics"]
        assert names(await tx.catalogs.list(org.id, None, None, 10)) == ["heliophysics"]
        assert names(await tx.catalogs.list(None, ({other_org.id}, set()), None, 10)) == [
            "geophysics"
        ]
        assert names(await tx.catalogs.list(None, (set(), {cat.id}), None, 10)) == ["heliophysics"]
        assert names(await tx.catalogs.list(org.id, (set(), {geo.id}), None, 10)) == []
        assert names(await tx.catalogs.list(None, None, "geophysics", 10)) == ["heliophysics"]
        assert await tx.catalogs.namespace_count(cat.id) == 1
        assert await tx.organizations.catalog_count(org.id) == 1
        await tx.catalogs.update(replace(geo, version=2, description="d"))
        assert (await tx.catalogs.get(geo.id)).version == 2  # type: ignore[union-attr]
    with pytest.raises(NameTaken):
        async with uow.transaction() as tx:
            await tx.catalogs.insert(catalog(other_org, cat.schema_id, "heliophysics"))
    async with uow.transaction() as tx:
        await tx.catalogs.delete(geo.id)
        assert await tx.catalogs.get(geo.id) is None


async def test_insert_cannot_reuse_an_id_under_a_different_name(uow: UnitOfWork) -> None:
    """The primary key protects a record even if the new name is free."""
    org, cat, ns = await tree(uow)
    record = collection(cat, ns, "run")
    async with uow.transaction() as tx:
        await tx.collections.insert(record)
    with pytest.raises(NameTaken):
        async with uow.transaction() as tx:
            await tx.organizations.insert(replace(organization("other"), id=org.id))
    with pytest.raises(NameTaken):
        async with uow.transaction() as tx:
            await tx.catalogs.insert(replace(catalog(org, cat.schema_id, "other"), id=cat.id))
    with pytest.raises(NameTaken):
        async with uow.transaction() as tx:
            await tx.namespaces.insert(replace(namespace(cat, "other"), id=ns.id))
    with pytest.raises(NameTaken):
        async with uow.transaction() as tx:
            await tx.collections.insert(replace(collection(cat, ns, "other"), id=record.id))


async def test_mutations_require_the_original_record(uow: UnitOfWork) -> None:
    """Neither edits nor deletes may succeed after another record takes the name."""
    org, cat, ns = await tree(uow)
    record = collection(cat, ns, "run")
    async with uow.transaction() as tx:
        await tx.collections.insert(record)
        await tx.collections.delete(record.id)
        await tx.namespaces.delete(ns.id)
        await tx.catalogs.delete(cat.id)
        await tx.organizations.delete(org.id)
        owner = organization(org.name)
        other = catalog(owner, cat.schema_id)
        parent = namespace(other, ns.path)
        replacement = collection(other, parent, record.name)
        await tx.organizations.insert(owner)
        await tx.catalogs.insert(other)
        await tx.namespaces.insert(parent)
        await tx.collections.insert(replacement)
    async with uow.transaction() as tx:
        with pytest.raises(NotFound):
            await tx.organizations.update(replace(org, version=2))
        with pytest.raises(NotFound):
            await tx.organizations.delete(org.id)
        with pytest.raises(NotFound):
            await tx.catalogs.update(replace(cat, version=2))
        with pytest.raises(NotFound):
            await tx.catalogs.delete(cat.id)
        with pytest.raises(NotFound):
            await tx.namespaces.update(replace(ns, version=2))
        with pytest.raises(NotFound):
            await tx.namespaces.delete(ns.id)
        with pytest.raises(NotFound):
            await tx.collections.update(replace(record, version=2))
        with pytest.raises(NotFound):
            await tx.collections.delete(record.id)
    async with uow.transaction() as tx:
        assert await tx.organizations.get(org.id) is None
        assert await tx.catalogs.get(cat.id) is None
        assert await tx.namespaces.get(ns.id) is None
        assert await tx.collections.get(record.id) is None
        assert await tx.organizations.get_by_name(org.name) == owner
        assert await tx.catalogs.get_by_name(cat.name) == other
        assert await tx.namespaces.get_by_path(other.id, ns.path) == parent
        assert await tx.collections.get_by_identifier(record.identifier) == replacement


async def test_namespaces(uow: UnitOfWork) -> None:
    _, cat, ns = await tree(uow)
    b = namespace(cat, "solar-wind.b", ns)
    a = namespace(cat, "solar-wind.a", ns)
    async with uow.transaction() as tx:
        await tx.namespaces.insert(b)
        await tx.namespaces.insert(a)
        await tx.collections.insert(collection(cat, ns, "run7"))
    async with uow.transaction() as tx:
        assert await tx.namespaces.get(a.id) == a
        assert await tx.namespaces.get_by_path(cat.id, "solar-wind.b") == b
        assert await tx.namespaces.get_by_path(cat.id, "nope") is None
        assert [n.name for n in await tx.namespaces.children(cat.id, ns.id, None, 10)] == ["a", "b"]
        assert [n.name for n in await tx.namespaces.children(cat.id, ns.id, "a", 10)] == ["b"]
        assert [n.name for n in await tx.namespaces.children(cat.id, None, None, 10)] == [
            "solar-wind"
        ]
        assert await tx.namespaces.child_counts(ns.id) == (2, 1)
        assert await tx.namespaces.draft_count(ns.id) == 0
        await tx.namespaces.update(replace(a, collections_allowed=False, version=2))
        assert (await tx.namespaces.get(a.id)).version == 2  # type: ignore[union-attr]
    for clash in (namespace(cat, "solar-wind.a", ns), namespace(cat, "solar-wind.run7", ns)):
        with pytest.raises(NameTaken):
            async with uow.transaction() as tx:
                await tx.namespaces.insert(clash)
    async with uow.transaction() as tx:
        await tx.namespaces.delete(b.id)
        assert await tx.namespaces.get(b.id) is None


async def test_collections(uow: UnitOfWork) -> None:
    _, cat, ns = await tree(uow)
    child = namespace(cat, "solar-wind.child", ns)
    labels = {"title": "Alpha", "description": "first", "labels": {"site": "a"}}
    alpha = collection(cat, ns, "alpha", metadata=labels)
    beta = collection(cat, ns, "beta", metadata={"title": "Beta", "nested": {"x": [1, 2]}})
    draft = collection(cat, ns, "draft", state=State.DRAFT)
    async with uow.transaction() as tx:
        await tx.namespaces.insert(child)
        for row in (beta, alpha, draft):
            await tx.collections.insert(row)
    async with uow.transaction() as tx:
        assert await tx.collections.get(beta.id) == beta
        assert await tx.collections.get_by_identifier(alpha.identifier) == alpha
        assert await tx.collections.get_by_identifier("x.y.z") is None
        locked = await tx.collections.lock(alpha.id)
        assert locked == alpha
        settled = {State.ACTIVE, State.INCOMPLETE}
        names = lambda rows: [c.name for c in rows]  # noqa: E731
        assert names(await tx.collections.list_in_namespace(ns.id, settled, None, 10)) == [
            "alpha",
            "beta",
        ]
        assert names(await tx.collections.list_in_namespace(ns.id, set(State), "alpha", 10)) == [
            "beta",
            "draft",
        ]
        assert names(await tx.collections.list_in_catalog(cat.id, {State.DRAFT})) == ["draft"]
        assert await tx.namespaces.draft_count(ns.id) == 1
        assert names(await tx.collections.search(cat.id, Search(q="ALP"), None, 10)) == ["alpha"]
        assert names(await tx.collections.search(cat.id, Search(q="first"), None, 10)) == ["alpha"]
        assert names(
            await tx.collections.search(cat.id, Search(labels=(("site", "a"),)), None, 10)
        ) == ["alpha"]
        assert (
            names(await tx.collections.search(cat.id, Search(labels=(("site", "b"),)), None, 10))
            == []
        )
        assert names(await tx.collections.search(cat.id, Search(), alpha.identifier, 10)) == [
            "beta"
        ]
        assert names(
            await tx.collections.search(cat.id, Search(states=frozenset({State.DRAFT})), None, 10)
        ) == ["draft"]
        updated = replace(
            beta,
            metadata={"title": "B"},
            schema_override={"type": "object"},
            state=State.INCOMPLETE,
            version=2,
            activated_at=START + timedelta(minutes=1),
        )
        await tx.collections.update(updated)
        assert await tx.collections.get(beta.id) == updated
    for clash in (collection(cat, ns, "alpha"), collection(cat, ns, "child")):
        with pytest.raises(NameTaken):
            async with uow.transaction() as tx:
                await tx.collections.insert(clash)
    async with uow.transaction() as tx:
        await tx.collections.delete(draft.id)
        assert await tx.collections.get(draft.id) is None


async def test_collections_keep_integers_of_any_size(uow: UnitOfWork) -> None:
    _, cat, ns = await tree(uow)
    huge = {"title": "Huge", "epoch": 2**63, "fill": -(10**31), "values": [2**53 + 1]}
    override = {"type": "object", "properties": {"epoch": {"type": "integer", "maximum": 2**64}}}
    exact = replace(collection(cat, ns, "exact", metadata=huge), schema_override=override)
    floating = collection(cat, ns, "floating", metadata={"title": "Float", "fill": -1e31})
    async with uow.transaction() as tx:
        await tx.collections.insert(exact)
        await tx.collections.insert(floating)
    async with uow.transaction() as tx:
        assert await tx.collections.get(exact.id) == exact
        found = await tx.collections.get(floating.id)
    assert found is not None
    # PostgreSQL's jsonb answers -1e31 as the integer -10000000000000000000000000000000.
    assert canonical_bytes(found.metadata) in (
        b'{"fill":-1e+31,"title":"Float"}',
        b'{"fill":-10000000000000000000000000000000,"title":"Float"}',
    )


async def test_cross_catalog_parents_are_rejected(uow: UnitOfWork) -> None:
    org, cat, ns = await tree(uow)
    other = catalog(org, cat.schema_id, "other")
    async with uow.transaction() as tx:
        await tx.catalogs.insert(other)
    with pytest.raises(Invalid):
        async with uow.transaction() as tx:
            await tx.namespaces.insert(namespace(other, "solar-wind.child", ns))
    with pytest.raises(Invalid):
        async with uow.transaction() as tx:
            await tx.collections.insert(collection(other, ns, "file"))


async def test_schemas(uow: UnitOfWork) -> None:
    org, _, _ = await tree(uow)
    async with uow.transaction() as tx:
        base = await tx.schemas.latest(None, "huron-base")
        assert base is not None
        entries = [
            schema(org.id, "b", 1, base.id),
            schema(org.id, "b", 2, base.id),
            schema(org.id, "a", 1, base.id),
        ]
        for entry in entries:
            await tx.schemas.insert(entry)
    async with uow.transaction() as tx:
        assert await tx.schemas.get(entries[0].id) == entries[0]
        assert await tx.schemas.identity(entries[1].id) == SchemaIdentity(entries[1].id, org.id, 2)
        assert await tx.schemas.identity(base.id) == SchemaIdentity(base.id, None, base.version)
        assert await tx.schemas.identity(new_id()) is None
        latest = await tx.schemas.latest(org.id, "b")
        assert latest is not None and latest.version == 2
        assert await tx.schemas.latest(org.id, "zzz") is None
        listed = [(e.name, e.version) for e in await tx.schemas.list(org.id, None, 10)]
        assert listed == [("a", 1), ("b", 2), ("b", 1)]
        assert await tx.schemas.list(org.id, None, 10, "b", True) == [entries[1]]
        assert not await tx.schemas.list(org.id, ("b", 2), 10, latest=True)
        assert await tx.schemas.list(org.id, ("b", 2), 10, "b") == [entries[0]]
        after = [(e.name, e.version) for e in await tx.schemas.list(org.id, ("b", 2), 10)]
        assert after == [("b", 1)]
        assert [e.name for e in await tx.schemas.list(None, None, 10)] == ["huron-base"]
    with pytest.raises(NameTaken):
        async with uow.transaction() as tx:
            await tx.schemas.insert(schema(org.id, "a", 1, entries[0].id))


async def test_schema_usage_counts_direct_references_only(uow: UnitOfWork) -> None:
    org, cat, ns = await tree(uow)
    child = schema(org.id, "observations", 1, cat.schema_id)
    async with uow.transaction() as tx:
        await tx.schemas.insert(child)
        await tx.schemas.insert(schema(org.id, "observations", 2, child.id))
        draft = collection(cat, ns, "draft", state=State.DRAFT)
        await tx.collections.insert(replace(draft, schema_id=child.id))
        await tx.collections.insert(collection(cat, ns, "indirect"))
        assert await tx.schemas.usage(cat.schema_id) == SchemaUsage(1, 0, 1)
        assert await tx.schemas.usage(child.id) == SchemaUsage(0, 1, 1)
        assert await tx.schemas.usage(new_id()) == SchemaUsage(0, 0, 0)


async def test_grants(uow: UnitOfWork) -> None:
    org, cat, _ = await tree(uow)
    org_scope, cat_scope = Scope.organization(org.id), Scope.catalog(cat.id)
    async with uow.transaction() as tx:
        added, removed = await tx.grants.replace(cat_scope, Role.READER, ["r1", "r2"], "t")
        assert (added, removed) == (["r1", "r2"], [])
        added, removed = await tx.grants.replace(cat_scope, Role.READER, ["r2", "r3"], "t")
        assert (added, removed) == (["r3"], ["r1"])
        await tx.grants.replace(org_scope, Role.ORG_ADMIN, ["admins"], "t")
        await tx.grants.replace(PLATFORM, Role.PLATFORM_ADMIN, ["platform"], "t")
    async with uow.transaction() as tx:
        roles = set(await tx.grants.roles_for_groups(["r2", "admins", "unknown"]))
        assert roles == {(cat_scope, Role.READER), (org_scope, Role.ORG_ADMIN)}
        assert await tx.grants.roles_for_groups([]) == []
        assert dict(await tx.grants.groups_for_scope(cat_scope)) == {Role.READER: ["r2", "r3"]}
        assert await tx.grants.enclosing(cat_scope) == [cat_scope, org_scope, PLATFORM]
        assert await tx.grants.enclosing(org_scope) == [org_scope, PLATFORM]
        assert await tx.grants.enclosing(PLATFORM) == [PLATFORM]
        stray = Scope.catalog(uuid.uuid4())
        assert await tx.grants.enclosing(stray) == [stray, PLATFORM]
        await tx.grants.delete_scope(cat_scope)
        assert dict(await tx.grants.groups_for_scope(cat_scope)) == {}


async def test_catalog_roles_are_granted_at_organization_scope(uow: UnitOfWork) -> None:
    org, cat, _ = await tree(uow)
    org_scope, cat_scope = Scope.organization(org.id), Scope.catalog(cat.id)
    async with uow.transaction() as tx:
        await tx.grants.replace(org_scope, Role.ORG_ADMIN, ["admins"], "t")
        for role in (Role.CATALOG_ADMIN, Role.CONTRIBUTOR, Role.READER):
            added, _ = await tx.grants.replace(org_scope, role, [f"org-{role}", "shared"], "t")
            assert added == sorted([f"org-{role}", "shared"])
        await tx.grants.replace(cat_scope, Role.READER, ["shared"], "t")
    async with uow.transaction() as tx:
        assert dict(await tx.grants.groups_for_scope(org_scope)) == {
            Role.ORG_ADMIN: ["admins"],
            Role.CATALOG_ADMIN: ["org-catalog_admin", "shared"],
            Role.CONTRIBUTOR: ["org-contributor", "shared"],
            Role.READER: ["org-reader", "shared"],
        }
        assert set(await tx.grants.roles_for_groups(["shared"])) == {
            (org_scope, Role.CATALOG_ADMIN),
            (org_scope, Role.CONTRIBUTOR),
            (org_scope, Role.READER),
            (cat_scope, Role.READER),
        }
        added, removed = await tx.grants.replace(org_scope, Role.READER, [], "t")
        assert (added, removed) == ([], ["org-reader", "shared"])
        assert dict(await tx.grants.groups_for_scope(cat_scope)) == {Role.READER: ["shared"]}
        await tx.grants.delete_scope(org_scope)
        assert dict(await tx.grants.groups_for_scope(org_scope)) == {}


async def test_audit(uow: UnitOfWork) -> None:
    org, cat, _ = await tree(uow)
    target = uuid.uuid4()

    def entry(
        action: Action, object_id: uuid.UUID | None, catalog_id: uuid.UUID | None
    ) -> AuditEntry:
        return AuditEntry(
            START, "t", action, ObjectType.COLLECTION, object_id, catalog_id, org.id, {"n": 1}
        )

    async with uow.transaction() as tx:
        first = await tx.audit.write(entry(Action.COLLECTION_CREATE, target, cat.id))
        second = await tx.audit.write(entry(Action.COLLECTION_ACTIVATE, target, cat.id))
        await tx.audit.write(entry(Action.SIGNING_KEY_ROTATE, None, None))
        assert first.id is not None and second.id is not None and second.id > first.id
    async with uow.transaction() as tx:
        rows = await tx.audit.for_object(target, None, 10)
        assert [r.action for r in rows] == [Action.COLLECTION_ACTIVATE, Action.COLLECTION_CREATE]
        assert rows[0].detail == {"n": 1}
        assert [r.id for r in await tx.audit.for_object(target, second.id, 10)] == [first.id]
        assert len(await tx.audit.for_catalog(cat.id, None, 10)) == 2
        assert len(await tx.audit.for_catalog(cat.id, None, 1)) == 1


async def test_keys(uow: UnitOfWork) -> None:
    clock = frozen()
    old = generate_key(clock)
    clock.advance(timedelta(minutes=1))
    new = generate_key(clock)
    async with uow.transaction() as tx:
        await tx.keys.insert_key(old)
        await tx.keys.insert_key(new)
        await tx.keys.retire_key(old.kid, clock.now())
        await tx.keys.retire_key("missing", clock.now())
    async with uow.transaction() as tx:
        keys = await tx.keys.list_keys()
        assert [k.kid for k in keys] == [new.kid, old.kid]
        assert keys[1].retired_at == clock.now()
        assert keys[0].public_jwk == new.public_jwk


@pytest.mark.parametrize("field", list(SortField))
@pytest.mark.parametrize("direction", list(SortDirection))
async def test_browse_orders_all_visible_rows_before_cursor_pagination(
    uow: UnitOfWork, field: SortField, direction: SortDirection
) -> None:
    org, cat, ns = await tree(uow)
    parent = namespace(cat, "children")
    other_org = organization("other")
    names = ["alpha", "bravo", "charlie", "delta"]
    creators = ["zoe", "alice", "alice", "éclair"]
    days = [3, 1, 1, 2]
    catalogs = [
        replace(
            catalog(org, cat.schema_id, name),
            created_by=creator,
            created_at=START + timedelta(days=day),
        )
        for name, creator, day in zip(names, creators, days, strict=True)
    ]
    namespaces = [
        replace(
            namespace(cat, f"children.{name}", parent),
            created_by=creator,
            created_at=START + timedelta(days=day),
        )
        for name, creator, day in zip(names, creators, days, strict=True)
    ]
    collections = [
        replace(
            collection(cat, ns, name), created_by=creator, created_at=START + timedelta(days=day)
        )
        for name, creator, day in zip(names, creators, days, strict=True)
    ]
    foreign = catalog(other_org, cat.schema_id, "foreign")
    async with uow.transaction() as tx:
        await tx.organizations.insert(other_org)
        await tx.catalogs.insert(foreign)
        await tx.namespaces.insert(parent)
        for c, n, item in zip(catalogs, namespaces, collections, strict=True):
            await tx.catalogs.insert(c)
            await tx.namespaces.insert(n)
            await tx.collections.insert(item)
        await tx.collections.insert(collection(cat, ns, "hidden", state=State.DRAFT))
        await tx.collections.insert(collection(cat, parent, "elsewhere"))
    expected = {
        SortField.NAME: ["alpha", "bravo", "charlie", "delta"],
        SortField.CREATED_BY: ["bravo", "charlie", "alpha", "delta"],
        SortField.CREATED_AT: ["bravo", "charlie", "delta", "alpha"],
    }[field]
    if direction is SortDirection.DESC:
        expected.reverse()
    ordering = ListOrder(field, direction)
    # One row per page forces equal primary values to cross page boundaries.
    for family in ("catalogs", "namespaces", "collections"):
        seen: list[str] = []
        rows: Sequence[Listed]
        after: Position = None
        async with uow.transaction() as tx:
            for _ in range(5):
                if family == "catalogs":
                    rows = await tx.catalogs.list(
                        org.id, ([], [c.id for c in [*catalogs, foreign]]), after, 1, ordering
                    )
                elif family == "namespaces":
                    rows = await tx.namespaces.children(cat.id, parent.id, after, 1, ordering)
                else:
                    rows = await tx.collections.list_in_namespace(
                        ns.id, {State.ACTIVE}, after, 1, ordering
                    )
                if not rows:
                    break
                seen.extend(row.name for row in rows)
                after = ordering.key(rows[-1])
        assert seen == expected, family
    async with uow.transaction() as tx:
        assert await tx.catalogs.list(org.id, ([], []), None, 20, ordering) == []
        assert await tx.namespaces.children(cat.id, namespaces[0].id, None, 20, ordering) == []
        assert await tx.collections.list_in_namespace(ns.id, set(), None, 20, ordering) == []


async def test_discovery_projects_only_visible_sources_and_invalidates_stale_cursors(
    uow: UnitOfWork,
) -> None:
    org, cat, ns = await tree(uow)
    reader = Actor("reader", "Reader", frozenset({"team"}))
    writer = Actor("writer", "Writer", frozenset({"writers"}))
    visible = collection(
        cat,
        ns,
        "ace",
        metadata={
            "title": "Solar fields",
            "description": "Wind speed",
            "labels": {"team": "A"},
            "keywords": ["plasma"],
        },
    )
    draft = replace(
        collection(cat, ns, "secret", state=State.DRAFT, metadata={"title": "Unpublished"}),
        schema_id=cat.schema_id,
    )
    async with uow.transaction() as tx:
        await tx.grants.replace(Scope.organization(org.id), Role.READER, ["team"], "admin")
        await tx.grants.replace(Scope.catalog(cat.id), Role.CONTRIBUTOR, ["writers"], "admin")
        await tx.collections.insert(visible)
        await tx.collections.insert(draft)
    search = Discovery(uow)
    used = Query(org.name, drafts=True, schema_id=cat.schema_id)
    assert {hit.id for hit in (await search.search(reader, used)).items} == {cat.id}
    assert {hit.id for hit in (await search.search(writer, used)).items} == {cat.id, draft.id}
    page = await search.search(reader, Query(org.name, drafts=True))
    assert {hit.kind for hit in page.items} == {"catalog", "namespace", "collection", "schema"}
    assert not page.drafts_allowed
    assert all(hit.id != draft.id for hit in page.items)
    ranked = await search.search(writer, Query(org.name, draft.identifier, drafts=True))
    assert ranked.items[0].id == draft.id and ranked.items[0].reason == "Exact path"
    assert not (await search.search(writer, Query(org.name, "unpublished"))).items
    assert not (
        await search.search(reader, Query(org.name, "unpublisheed", drafts=True))
    ).suggestion
    for text in ["wind solar", "solar wind", "plasma"]:
        assert (await search.search(reader, Query(org.name, text, kind="collection"))).items[
            0
        ].id == visible.id
    assert (await search.search(reader, Query(org.name, "solra"))).suggestion == "solar"
    assert [
        h.id for h in (await search.search(reader, Query(org.name, labels=(("team", "A"),)))).items
    ] == [visible.id]
    assert not (await search.search(reader, Query(org.name, labels=(("team", "a"),)))).items
    query = Query(org.name)
    first = await search.search(reader, query, limit=2)
    assert first.next_cursor
    second = await search.search(reader, query, first.next_cursor, 2)
    assert first.items + second.items == page.items
    with pytest.raises(InvalidCursor):
        await search.search(reader, Query(org.name, "ace"), first.next_cursor, 2)
    async with uow.transaction() as tx:
        await tx.grants.replace(Scope.catalog(cat.id), Role.CONTRIBUTOR, ["team"], "admin")
    with pytest.raises(InvalidCursor):
        await search.search(reader, query, first.next_cursor, 2)


async def test_directories_are_durable_exclusive_and_transactional(uow: UnitOfWork) -> None:
    org, cat, _ = await tree(uow)
    profile = Profile("helio-nfs", "signature", "writers")
    backends = Backends((profile,))
    root = Directory(
        org.id, org.id, None, "organization", profile.name, profile.signature, org.name
    )
    async with uow.transaction() as tx:
        await tx.directories.insert(root)
    with pytest.raises(Conflict):
        async with uow.transaction() as tx:
            await reserve(tx, org.id, cat.id, "catalog", cat.name, backends=backends)
    with pytest.raises(NameTaken):
        async with uow.transaction() as tx:
            await tx.directories.insert(replace(root, id=new_id(), path="another"))
    with pytest.raises(NameTaken):
        async with uow.transaction() as tx:
            await tx.directories.insert(replace(root, id=new_id(), path="new", profile="alias"))
    async with uow.transaction() as tx:
        assert await tx.directories.bindings() == (root,)
        assert await tx.directories.pending(profile) == root
        assert await tx.directories.pending(replace(profile, signature="wrong")) is None
        await tx.directories.update(replace(root, state="ready", inode=2**63 + 7))
    with pytest.raises(Conflict):
        async with uow.transaction() as tx:
            await reserve(tx, org.id, cat.id, "catalog", cat.name, backends=backends)
            await check_unreserved(tx, cat.id)
    async with uow.transaction() as tx:
        assert await tx.directories.get(cat.id) is None
        await reserve(tx, org.id, cat.id, "catalog", cat.name, backends=backends)
    async with uow.transaction() as tx:
        row = await tx.directories.get(cat.id, lock=True)
        assert row and row.path == "helio/heliophysics" and row.parents == (2**63 + 7,)
        assert row == await tx.directories.pending(profile)


async def test_discovery_isolates_names_titles_drafts_and_cursors(uow: UnitOfWork) -> None:
    """Both adapters normalize words, restrict spelling and protect each page."""
    org, cat, ns = await tree(uow)
    reader = Actor("reader", "Reader", frozenset({"team"}))
    other = catalog(org, cat.schema_id, "private")
    hidden = namespace(other, "secret")
    first = collection(cat, ns, "a", metadata={"title": "Café α-ray", "description": "Infrared"})
    second = collection(cat, ns, "b", metadata={"title": "Café β-ray", "keywords": ["Nadir"]})
    draft = collection(cat, ns, "c", state=State.DRAFT, metadata={"title": "Café γ-ray"})
    async with uow.transaction() as tx:
        await tx.catalogs.insert(other)
        await tx.namespaces.insert(hidden)
        await tx.grants.replace(Scope.catalog(cat.id), Role.READER, ["team"], "admin")
        for record in [first, second, draft, collection(other, hidden, "quarantine")]:
            await tx.collections.insert(record)
    search = Discovery(uow)
    for term in ["café", "CAFE\u0301", "ray café"]:
        results = await search.suggest(reader, org.name, term)
        assert [item.id for item in results.items] == [first.id, second.id]
        assert all(not item.excerpt for item in results.items)
        assert results.next_cursor is results.suggestion is None
    for term in ["infrare", "nadir", "quarant", "cafeet", "γ"]:
        assert not (await search.suggest(reader, org.name, term)).items
    partial_path = await search.suggest(reader, org.name, f"{cat.name}.solar-")
    assert [(hit.id, hit.reason) for hit in partial_path.items] == [
        (ns.id, "Name"),
        (first.id, "Name"),
        (second.id, "Name"),
    ]
    assert not (await search.search(reader, Query(org.name, "quarantien"))).suggestion
    for term in ["infrared", "nadir", "α", "β"]:
        assert len((await search.search(reader, Query(org.name, term))).items) == 1
    query = Query(org.name, "café")
    page = await search.search(reader, query, limit=1)
    assert page.next_cursor
    async with uow.transaction() as tx:
        await tx.collections.update(replace(draft, version=2, metadata={"title": "Distant"}))
    more = await search.search(reader, query, page.next_cursor, 1)
    assert more.items[0].id == second.id and more.next_cursor is None
    async with uow.transaction() as tx:
        await tx.collections.update(replace(first, version=2, metadata={"title": "Distant"}))
    with pytest.raises(InvalidCursor):
        await search.search(reader, query, page.next_cursor, 1)
    assert (await search.suggest(reader, org.name, "dis")).items[0].id == first.id
    async with uow.transaction() as tx:
        await tx.collections.delete(first.id)
    assert not (await search.suggest(reader, org.name, "dis")).items
