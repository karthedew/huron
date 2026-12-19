"""The migrations build exactly the tables the code describes, and downgrade cleanly."""

import asyncio
import importlib.util
import re
import uuid
from contextlib import nullcontext
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import asyncpg
import pytest
from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy.exc import DBAPIError, IntegrityError

from huron.core.lake.audit import Action
from huron.core.lake.bootstrap import BOOTSTRAP_ACTOR, bootstrap, build_lake
from huron.core.metastore.postgres import PostgresStore
from huron.core.security.rbac import PLATFORM, Actor, Role, Scope
from huron.pkg.errors import Forbidden
from tests.support.catalog import catalog, collection, tree
from tests.support.clock import frozen
from tests.support.lake import CONTRIBUTOR, PLATFORM_ADMIN, PLATFORM_GROUP, SETTINGS
from tests.support.postgres import alembic_config, migrated_database, server_url, with_database

pytestmark = pytest.mark.contract

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_schema_map.py"


@pytest.mark.parametrize(("source", "major"), [("override", 16), ("container", 19)])
def test_server_rejects_other_majors_before_providing_a_url(
    monkeypatch: pytest.MonkeyPatch, source: str, major: int
) -> None:
    """Reject an incompatible server before callers can create a database."""
    url = f"postgresql://tester@{source}.invalid/postgres"
    if source == "override":
        monkeypatch.setenv("HURON_TEST_DATABASE_URL", url)
    else:
        monkeypatch.delenv("HURON_TEST_DATABASE_URL", raising=False)
        container = Mock()
        container.get_connection_url.return_value = url
        monkeypatch.setattr(
            "testcontainers.community.postgres.PostgresContainer",
            Mock(return_value=nullcontext(container)),
        )
    connection = AsyncMock()
    connection.fetchval.return_value = f"{major}0006"
    connect = AsyncMock(return_value=connection)
    monkeypatch.setattr(asyncpg, "connect", connect)

    diagnostic = rf"PostgreSQL 18.*PostgreSQL {major}"
    with pytest.raises(RuntimeError, match=diagnostic) as error, server_url():
        pytest.fail("The caller received an incompatible server URL.")
    assert url not in str(error.value)
    connect.assert_awaited_once_with(url)
    connection.close.assert_awaited_once()


def test_schema_map_check_passes_and_reports_postgres_and_trigram_versions(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Check a fresh migration and downgrade on the selected test server."""
    spec = importlib.util.spec_from_file_location("check_schema_map", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.main() == 0
    output = capsys.readouterr().out
    assert re.search(r"PostgreSQL 18\.\d+.*pg_trgm \d+\.\d+", output)


async def test_migrated_database_supports_trigram_search(database_url: str) -> None:
    """Exercise the extension installed by the migrations on a fresh database."""
    connection = await asyncpg.connect(database_url)
    try:
        assert await connection.fetchval("select similarity('plasma', 'plasma')") == 1
    finally:
        await connection.close()


def test_catalog_roles_at_organization_scope_arrive_with_revision_0002(database_url: str) -> None:
    organization = uuid.uuid4()
    with migrated_database(with_database(database_url, "postgres")) as url:
        asyncio.run(_grant(url, "organization", organization, "org_admin", "admins"))
        asyncio.run(_grant(url, "organization", organization, "reader", "everyone"))
        with pytest.raises(asyncpg.CheckViolationError):
            asyncio.run(_grant(url, "platform", None, "reader", "everyone"))
        command.downgrade(alembic_config(url), "0001_huron")
        assert asyncio.run(_roles(url)) == [("org_admin", "admins")]
        with pytest.raises(asyncpg.CheckViolationError):
            asyncio.run(_grant(url, "organization", organization, "reader", "everyone"))
        command.upgrade(alembic_config(url), "head")
        asyncio.run(_grant(url, "organization", organization, "contributor", "writers"))
        assert asyncio.run(_roles(url)) == [("contributor", "writers"), ("org_admin", "admins")]


def test_populated_upgrade_preserves_catalog_history_and_detaches_the_inventory(
    database_url: str,
) -> None:
    with migrated_database(
        with_database(database_url, "postgres"), "0002_organization_catalog_roles"
    ) as url:
        collection_id, schema_id = asyncio.run(_legacy_collection(url))
        command.upgrade(alembic_config(url), "head")
        asyncio.run(_read_and_delete_upgraded_collection(url, collection_id, schema_id))


def test_upgrade_refuses_to_reparent_an_inconsistent_collection(database_url: str) -> None:
    with migrated_database(with_database(database_url, "postgres"), "0003_metadata_catalog") as url:
        original = asyncio.run(_cross_catalog_record(url))
        with pytest.raises(IntegrityError, match="fk_collections_catalog_parent"):
            command.upgrade(alembic_config(url), "head")
        assert asyncio.run(_read_membership(url)) == original


@pytest.mark.parametrize("creator", [BOOTSTRAP_ACTOR, "operator"])
def test_upgrade_retires_only_the_original_seed_and_guards_the_revision(
    database_url: str, creator: str
) -> None:
    """Preserve independent grants through upgrade, rotation and a rejected downgrade."""
    with migrated_database(with_database(database_url, "postgres"), "0007_browse_indexes") as url:
        user = asyncio.run(_legacy_admins(url, creator))
        config = alembic_config(url)
        command.upgrade(config, "head")
        asyncio.run(_rotate_legacy_admin(url))
        with pytest.raises(DBAPIError, match="cannot downgrade an active authorization revision"):
            command.downgrade(config, "0007_browse_indexes")
        groups = {"independent", "replacement"}
        if creator != BOOTSTRAP_ACTOR:
            groups.add(PLATFORM_GROUP)
        asyncio.run(_check_active_admins(url, user, groups))


async def test_authorization_config_holds_one_bounded_revision(uow: PostgresStore) -> None:
    """Check the database constraints independently of API settings validation."""

    async def insert(singleton: bool, revision: int) -> None:
        async with uow.transaction() as tx:
            await tx.connection.execute(
                "insert into huron.authorization_config"
                " (singleton, revision, fingerprint, platform_admin_group, owns_group)"
                " values ($1, $2, 'settings', '', false)",
                singleton,
                revision,
            )

    for singleton, revision in ((False, 1), (True, 0), (True, 9007199254740992)):
        with pytest.raises(asyncpg.CheckViolationError):
            await insert(singleton, revision)
    await insert(True, 9007199254740991)
    with pytest.raises(asyncpg.UniqueViolationError):
        await insert(True, 1)


async def _legacy_admins(url: str, creator: str) -> uuid.UUID:
    db = await asyncpg.connect(url)
    try:
        user = uuid.uuid4()
        await db.execute(
            "insert into huron.grants (id, scope_type, role, ldap_group, created_at, created_by)"
            " values (gen_random_uuid(), 'platform', 'platform_admin', $1, now(), $2),"
            " (gen_random_uuid(), 'platform', 'platform_admin', 'independent', now(), 'operator')",
            PLATFORM_GROUP,
            creator,
        )
        await db.execute("insert into huron.users (id,issuer,subject) values ($1,'idp','a')", user)
        await db.execute(
            "insert into huron.user_grants (role,user_id) values ('platform_admin',$1)", user
        )
        return user
    finally:
        await db.close()


async def _rotate_legacy_admin(url: str) -> None:
    store = PostgresStore(url)
    await store.connect()
    try:
        async with store.transaction() as tx:
            assert await tx.grants.configuration() is None
        assert not (await bootstrap(store, frozen(), SETTINGS)).platform_grant
        new = replace(SETTINGS, platform_admin_group="replacement", authorization_revision=2)
        await bootstrap(store, frozen(), new)
    finally:
        await store.close()


async def _check_active_admins(url: str, user: uuid.UUID, groups: set[str]) -> None:
    db = await asyncpg.connect(url)
    try:
        head = ScriptDirectory.from_config(alembic_config(url)).get_current_head()
        assert await db.fetchval("select version_num from huron.alembic_version") == head
        assert await db.fetchval("select revision from huron.authorization_config") == 2
        assert await db.fetchval("select user_id from huron.user_grants") == user
        assert {r["ldap_group"] for r in await db.fetch("select ldap_group from huron.grants")} == (
            groups
        )
    finally:
        await db.close()


async def _cross_catalog_record(url: str) -> tuple[uuid.UUID, uuid.UUID]:
    store = PostgresStore(url)
    await store.connect()
    try:
        org, cat, ns = await tree(store)
        other = catalog(org, cat.schema_id, "other")
        async with store.transaction() as tx:
            await tx.catalogs.insert(other)
            await tx.collections.insert(collection(other, ns, "legacy"))
        return other.id, ns.id
    finally:
        await store.close()


async def _read_membership(url: str) -> tuple[uuid.UUID, uuid.UUID]:
    db = await asyncpg.connect(url)
    try:
        row = await db.fetchrow(
            "select catalog_id,namespace_id from huron.collections where name='legacy'"
        )
        assert row
        return row["catalog_id"], row["namespace_id"]
    finally:
        await db.close()


async def _legacy_collection(url: str) -> tuple[uuid.UUID, uuid.UUID]:
    store = PostgresStore(url)
    await store.connect()
    try:
        _, catalog, namespace = await tree(store)
        collection_id, commit_id = uuid.uuid4(), uuid.uuid4()
        async with store.transaction() as tx:
            await tx.grants.replace(PLATFORM, Role.PLATFORM_ADMIN, [PLATFORM_GROUP], "operator")
            await tx.grants.replace(
                Scope.catalog(catalog.id), Role.CONTRIBUTOR, sorted(CONTRIBUTOR.groups), "operator"
            )
            await tx.connection.execute(
                "insert into huron.collections (id,catalog_id,namespace_id,name,identifier,state,"
                "version,metadata,schema_override,file_count,created_at,created_by,updated_at,activated_at)"
                " values ($1,$2,$3,'old','heliophysics.solar-wind.old','active',3,"
                """'{"title":"Original"}','{"type":"object"}',1,now(),'dave',now(),now())""",
                collection_id,
                catalog.id,
                namespace.id,
            )
            await tx.connection.execute(
                "insert into huron.commits values ($1,$2,2,3,1,0,'host','message','dave',now())",
                commit_id,
                collection_id,
            )
            await tx.connection.execute(
                "insert into huron.files values"
                " ($1,'raw.bin','raw.bin',8,repeat('a',64),now(),'dave',$2)",
                collection_id,
                commit_id,
            )
            await tx.connection.execute(
                "insert into huron.audit"
                " (at, actor, action, object_type, object_id, catalog_id, detail)"
                """ values (now(),'dave','collection.commit','collection',$1,$2,'{"version":3}')""",
                collection_id,
                catalog.id,
            )
        return collection_id, catalog.schema_id
    finally:
        await store.close()


async def _read_and_delete_upgraded_collection(
    url: str, cid: uuid.UUID, schema_id: uuid.UUID
) -> None:
    store = PostgresStore(url)
    await store.connect()
    lake = build_lake(store, frozen(), SETTINGS)
    try:
        view = await lake.collections.get(CONTRIBUTOR, cid)
        assert (view.schema.id, view.collection.schema_id, view.collection.creator_id) == (
            schema_id,
            None,
            None,
        )
        assert view.collection.metadata == {"title": "Original"}
        assert view.collection.schema_override == {"type": "object"}
        assert view.collection.created_by == "dave" and view.collection.version == 3
        assert b'"title":"Original"' in await lake.collections.metadata_export(CONTRIBUTOR, cid)
        for actor in (CONTRIBUTOR, Actor("dave", "Dave", CONTRIBUTOR.groups)):
            with pytest.raises(Forbidden):
                await lake.collections.delete(actor, cid, 3)
        await lake.collections.delete(PLATFORM_ADMIN, cid, 3)
        history = await lake.audit.for_catalog(PLATFORM_ADMIN, "heliophysics")
        assert [e.action for e in history.items] == [
            Action.COLLECTION_DELETE,
            Action.COLLECTION_COMMIT,
        ]
        assert history.items[1].actor == "dave" and history.items[1].detail == {"version": 3}
        async with store.transaction() as tx:
            archived = await tx.connection.fetchrow(
                "select f.rel_path, f.size, f.sha256, c.message from huron_file_archive.files f"
                " join huron_file_archive.commits c on c.id=f.commit_id where f.collection_id=$1",
                cid,
            )
            assert archived is not None and tuple(archived) == ("raw.bin", 8, "a" * 64, "message")
    finally:
        await store.close()


async def _grant(
    url: str, scope_type: str, scope_id: uuid.UUID | None, role: str, group: str
) -> None:
    connection = await asyncpg.connect(url)
    try:
        await connection.execute(
            "insert into huron.grants (id, scope_type, scope_id, role, ldap_group, created_at,"
            " created_by) values ($1, $2, $3, $4, $5, $6, 't')",
            uuid.uuid4(),
            scope_type,
            scope_id,
            role,
            group,
            datetime.now(UTC),
        )
    finally:
        await connection.close()


async def _roles(url: str) -> list[tuple[str, str]]:
    connection = await asyncpg.connect(url)
    try:
        rows = await connection.fetch("select role, ldap_group from huron.grants order by role")
    finally:
        await connection.close()
    return [(row["role"], row["ldap_group"]) for row in rows]
