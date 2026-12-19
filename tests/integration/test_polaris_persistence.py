"""Restart both runtimes and recover the two installations from one PostgreSQL backup."""

import asyncio
import os
from typing import Any

import asyncpg
import httpx
import pytest

from huron.core.metastore.postgres import PostgresStore
from tests.support.api import service
from tests.support.polaris import PolarisStack, polaris_stack

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.environ.get("HURON_TEST_POLARIS") != "1",
        reason="set HURON_TEST_POLARIS=1 with the pinned companion images and PostgreSQL 18 tools",
    ),
]

NAMESPACES = "/api/catalog/v1/ice/namespaces"
REPOSITORIES = "/api/catalog/polaris/v1/ice/namespaces/space/icechunk-repositories"
BASE = "file:///home/polaris/ice"
LIST = "polaris/v1/{prefix}/namespaces/{namespace}/icechunk-repositories"
ITEM = LIST + "/{icechunk-repository}"


def test_two_isolated_services_restart_and_write_only_to_the_restored_database() -> None:
    """Preserve IDs, grants, migrations and table owners without replaying bootstrap."""
    with polaris_stack() as stack:
        asyncio.run(_isolation(stack, "shared"))
        original = asyncio.run(_huron(stack, "shared", "seed"))
        with stack.client() as client:
            _register(client)
            remote = _records(client)

        stack.stop()
        stack.start()
        with stack.client() as client:
            assert _records(client) == remote
        assert asyncio.run(_huron(stack, "shared")) == original

        stack.stop()
        before = asyncio.run(_snapshot(stack, "shared"))
        stack.restore()
        assert asyncio.run(_snapshot(stack, "restored")) == before
        asyncio.run(_isolation(stack, "restored"))

        stack.start("restored")
        assert asyncio.run(_huron(stack, "restored", "fresh")) == original
        with stack.client() as client:
            assert _records(client) == remote
            _namespace(client, "fresh")
        stack.stop()
        after = asyncio.run(_snapshot(stack, "restored"))
        assert after["counts"]["huron.catalogs"] == before["counts"]["huron.catalogs"] + 1
        assert after["counts"]["polaris.entities"] > before["counts"]["polaris.entities"]
        assert asyncio.run(_snapshot(stack, "shared")) == before


async def _isolation(stack: PolarisStack, database: str) -> None:
    roles = (("huron", "polaris.version"), ("polaris", "huron.catalogs"))
    for schema, foreign in roles:
        for role in ("owner", "runtime"):
            async with stack.connection(f"{schema}_{role}", database) as db:
                forbidden = [
                    f"select count(*) from {foreign}",
                    f"delete from {foreign} where false",
                    "create table public.forbidden(n int)",
                    "create schema other",
                ]
                if role == "runtime":
                    forbidden.append(f"create table {schema}.forbidden(n int)")
                    forbidden.append("create temporary table forbidden(n int)")
                    forbidden.append("select count(*) from huron_file_archive.files")
                if schema == "huron" and role == "runtime":
                    forbidden.extend(
                        [
                            "update huron.schemas set name=name where false",
                            "update huron.concept_maps set version=version where false",
                            "delete from huron.assets where false",
                            "delete from huron.relationships where false",
                            "delete from huron.audit where false",
                            "delete from huron.backend_bindings where false",
                            "delete from huron.provision_requests where false",
                            "update huron.provision_requests set receipt=receipt where false",
                            "delete from huron.authorization_config where false",
                            "update huron.alembic_version set version_num='test' where false",
                        ]
                    )
                if schema == "polaris" and role == "runtime":
                    forbidden.append("delete from polaris.version where false")
                for statement in forbidden:
                    with pytest.raises(asyncpg.InsufficientPrivilegeError):
                        await db.execute(statement)
                if schema == "huron":
                    assert await db.fetchval("select similarity('ice','ice')") == 1


async def _huron(stack: PolarisStack, database: str, create: str | None = None) -> str:
    store = PostgresStore(stack.dsn("huron_runtime", database))
    await store.connect()
    async with service(store=store, polaris_enabled=True) as api:
        client = api.client
        headers = await api.headers("alice")
        if create == "seed":
            response = await client.post(
                "/api/v1/organizations", headers=headers, json={"name": "sky"}
            )
            response.raise_for_status()
        if create:
            response = await client.post(
                "/api/v1/organizations/sky/catalogs",
                headers=headers,
                json={"name": create, "backend": "polaris"},
            )
            response.raise_for_status()
        seed = await client.get("/api/v1/catalogs/seed", headers=headers)
        return str(seed.raise_for_status().json()["id"])


def _register(client: httpx.Client) -> None:
    catalog = {
        "name": "ice",
        "type": "INTERNAL",
        "properties": {"default-base-location": BASE},
        "storageConfigInfo": {"storageType": "FILE", "allowedLocations": [BASE]},
    }
    client.post("/api/management/v1/catalogs", json={"catalog": catalog}).raise_for_status()
    _namespace(client, "space")
    repository = {
        "name": "temperature",
        "location": BASE + "/space/temperature",
        "properties": {"purpose": "persistence"},
    }
    client.post(REPOSITORIES, json=repository).raise_for_status()


def _namespace(client: httpx.Client, name: str) -> None:
    client.post(NAMESPACES, json={"namespace": [name], "properties": {}}).raise_for_status()
    assert client.get(NAMESPACES + "/" + name).raise_for_status().json()["namespace"] == [name]


def _records(client: httpx.Client) -> tuple[int, dict[str, Any]]:
    catalog = client.get("/api/management/v1/catalogs/ice").raise_for_status().json()
    assert catalog["type"] == "INTERNAL"
    config = client.get("/api/catalog/v1/config", params={"warehouse": "ice"}).raise_for_status()
    assert {e for e in config.json()["endpoints"] if "icechunk" in e} == {
        f"GET {LIST}",
        f"POST {LIST}",
        f"GET {ITEM}",
        f"DELETE {ITEM}",
        f"GET {ITEM}/credentials",
    }
    assert client.get(NAMESPACES + "/space").raise_for_status().json()["namespace"] == ["space"]
    entries = client.get(REPOSITORIES).raise_for_status().json()["identifiers"]
    assert entries == [{"namespace": ["space"], "name": "temperature"}]
    repo = client.get(REPOSITORIES + "/temperature").raise_for_status().json()
    assert repo["repository"]["location"] == BASE + "/space/temperature/"
    assert repo["repository"]["properties"]["purpose"] == "persistence"
    assert not repo.get("storage-access-configs")
    return catalog["createTimestamp"], repo["repository"]


async def _snapshot(stack: PolarisStack, database: str) -> dict[str, Any]:
    """Only the test administrator compares the two schemas."""
    async with stack.connection("postgres", database) as db:
        rows = await db.fetch("""
            select schemaname,tablename,tableowner from pg_tables
            where schemaname in ('huron','huron_file_archive','polaris') order by 1,2
        """)
        assert {schema for schema, _, _ in rows} == {"huron", "huron_file_archive", "polaris"}
        for schema, _, owner in rows:
            assert owner == ("polaris_owner" if schema == "polaris" else "huron_owner")
        counts = {
            f"{schema}.{table}": await db.fetchval(f'select count(*) from "{schema}"."{table}"')
            for schema, table, _ in rows
        }
        extension = await db.fetchrow("""
            select e.extversion,n.nspname,pg_get_userbyid(e.extowner) from pg_extension e
            join pg_namespace n on n.oid=e.extnamespace where e.extname='pg_trgm'
        """)
        assert extension and tuple(extension)[1:] == ("huron", "huron_owner")
        version = await db.fetchval(
            "select version_value from polaris.version where version_key='version'"
        )
        assert version == 6
        return {
            "owners": rows,
            "counts": counts,
            "pg_trgm": extension,
            "polaris_version": version,
            "huron_version": await db.fetchval("select version_num from huron.alembic_version"),
            "polaris": await db.fetch(
                "select realm_id,catalog_id,id,parent_id,name from polaris.entities order by 1,2,3"
            ),
            "huron": await db.fetch(
                "select organization_id,id,name from huron.catalogs order by 1,2"
            ),
            "grants": await db.fetch("""
                 select table_schema,table_name,grantee,privilege_type,is_grantable
                 from information_schema.table_privileges
                 where table_schema in ('huron','huron_file_archive','polaris')
                 order by 1,2,3,4
            """),
            "schemas": await db.fetch("""
                select nspname,pg_get_userbyid(nspowner), nspacl::text
                from pg_namespace
                where nspname in ('huron','huron_file_archive','polaris','public') order by 1
            """),
            "database_access": await db.fetch("""
                select pg_get_userbyid(acl.grantor), acl.grantee, privilege_type, is_grantable
                from pg_database d, lateral aclexplode(d.datacl) acl
                where d.datname=current_database() order by 1,2,3
            """),
            "accounts": await db.fetch("select id, issuer, subject from huron.users order by id"),
            "roles": await db.fetch("select * from huron.grants order by id"),
            "assignments": await db.fetch("select * from huron.user_grants order by id"),
            "native_grants": await db.fetch("""
                select realm_id, securable_catalog_id, securable_id,
                       grantee_catalog_id, grantee_id, privilege_code
                from polaris.grant_records order by 1,2,3,4,5,6
            """),
            "principals": await db.fetch("""
                select realm_id, principal_id, principal_client_id
                from polaris.principal_authentication_data order by 1,2,3
            """),
            "sequences": await db.fetch("""
                select relname,pg_get_userbyid(relowner),relacl::text from pg_class
                where relkind='S' and relnamespace='huron'::regnamespace order by 1
            """),
        }
