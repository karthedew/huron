"""Verify tool access against native catalogs, object storage and the live authority."""

import asyncio
import json
import os
import secrets
import subprocess
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

import httpx
import pytest

from huron.applications.polaris.access import S3Lease, ToolAccess
from huron.applications.polaris.broker import ToolBroker
from huron.core.lake.access import ToolGrant
from huron.core.lake.bindings.models import Binding, NativeTarget
from huron.core.metastore.postgres import PostgresStore
from huron.core.security.rbac import Actor, Role, ScopeType
from huron.pkg.errors import Forbidden
from tests.support.api import Service, service
from tests.support.lake import PLATFORM_ADMIN, actor
from tests.support.polaris import (
    MANAGEMENT,
    PolarisLogin,
    PolarisStack,
    create_principal,
    grant_native_access,
    object_status,
    polaris_stack,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.environ.get("HURON_TEST_POLARIS_ACCESS") != "1",
        reason="enable HURON_TEST_POLARIS_ACCESS with pinned storage and an Icechunk interpreter",
    ),
]

BUCKET = "huron-tools"
DEADLINE = 15.0
type Kind = Literal["icechunk", "iceberg"]


@pytest.fixture(scope="module")
def provider() -> Iterator[tuple[PolarisStack, str]]:
    """Give the tests a clean bucket on the project's own ephemeral storage volume."""
    with polaris_stack(storage=True) as stack:
        yield stack, stack.create_bucket(BUCKET)


async def test_native_tools_write_read_and_lose_access_within_the_bound(
    provider: tuple[PolarisStack, str],
) -> None:
    """The writer and reader receive distinct, prefix-limited storage sessions."""
    stack, endpoint = provider
    async with _tools(stack, endpoint, "measurements") as tools:
        cube, table = tools.targets
        writable = await cube.writer.issue()
        snapshot = _snapshot(endpoint, writable, write=True)
        assert snapshot and _snapshot(endpoint, await cube.reader.issue(), write=False) == snapshot
        assert (await table.writer.issue()).prefix == table.location
        _commit(stack, table)
        for target in tools.targets:
            _denied_siblings(stack, target)
            with pytest.raises(Forbidden):
                await target.reader_broker.session(tools.admin).issue()
            lease = await target.writer.issue()
            assert _object(endpoint, lease, target, "PUT") == 200
            assert _object(endpoint, await target.writer.renew(lease), target) == 200
            other = cube if target is table else table
            assert _object(endpoint, lease, other, "PUT") == 403
            read = await target.reader.issue()
            assert _object(endpoint, read, target) == 200
            assert _object(endpoint, read, target, "PUT") == 403
            assert _object(endpoint, read, other) == 403
            with pytest.raises(Forbidden):
                await other.reader.renew(read)
        await _revoke(tools, endpoint)


@pytest.mark.parametrize(("catalog", "suffix"), [("reused", ""), ("moved", "-moved")])
async def test_old_role_cannot_issue_or_refresh_after_replacement(
    provider: tuple[PolarisStack, str], catalog: str, suffix: str
) -> None:
    """Keep the caller and Huron grant unchanged and replace just the native registration."""
    stack, endpoint = provider
    async with _tools(stack, endpoint, catalog) as tools:
        for target in tools.targets:
            lease = await target.reader.issue()
            url = target.path + "/credentials"
            if target.kind == "icechunk":
                url += "?access-mode=read"
            with stack.client(target.reader_login) as old, stack.client() as root:
                assert old.get(url).status_code == 200
                before = root.get(target.path).raise_for_status().json()
                params = {"purgeRequested": "false"} if target.kind == "iceberg" else None
                root.delete(target.path, params=params).raise_for_status()
                new_id = _create(
                    root,
                    _listing(catalog, target.kind),
                    target.kind,
                    target.name,
                    target.location + suffix,
                )
                after = root.get(target.path).raise_for_status().json()
                if target.kind == "iceberg":
                    assert new_id != target.table_uuid
                else:
                    assert (before == after) is (not suffix)
                assert old.get(url).status_code == 403
            with stack.client(target.reader_login) as fresh:
                assert fresh.get(url).status_code == 403
            assert lease.expires_at_ms > int(time.time() * 1000)
            with pytest.raises(Forbidden):
                await target.reader.renew(lease)
            with pytest.raises(Forbidden):
                await target.reader_broker.session(tools.account).issue()


@dataclass(frozen=True)
class _Target:
    kind: Kind
    name: str
    path: str
    location: str
    table_uuid: UUID | None
    writer_login: PolarisLogin
    reader_login: PolarisLogin
    writer: ToolAccess
    reader: ToolAccess
    reader_broker: ToolBroker


@dataclass(frozen=True)
class _Tools:
    api: Service
    admin: Actor
    account: Actor
    org: str
    targets: tuple[_Target, _Target]


@dataclass(frozen=True)
class _Catalog:
    """An operator sets up one private principal per account and registration."""

    name: str
    binding: Binding
    root: httpx.Client
    store: PostgresStore
    client: httpx.AsyncClient
    endpoint: str

    def target(self, kind: Kind, name: str, reader: Actor, writer: Actor) -> _Target:
        """Create one approved registration and one similarly named sibling."""
        path = _listing(self.name, kind)
        location = f"s3://{BUCKET}/{self.name}/lab/{name}"
        table_uuid = _create(self.root, path, kind, name, location)
        _create(self.root, path, kind, name + "-sibling", location + "-sibling")
        assert reader.user_id and writer.user_id
        grant = ToolGrant(
            reader.user_id,
            self.binding,
            kind,
            name,
            "read",
            f"{self.name}-{name}-{reader.subject}",
            location,
            table_uuid,
        )
        reader_login, read = self._broker(grant)
        writer_login, write = self._broker(
            replace(
                grant,
                user_id=writer.user_id,
                mode="read-write",
                role=f"{self.name}-{name}-{writer.subject}",
            )
        )
        return _Target(
            kind,
            name,
            path + "/" + name,
            location,
            table_uuid,
            writer_login,
            reader_login,
            write.session(writer),
            read.session(reader),
            read,
        )

    def _broker(self, grant: ToolGrant) -> tuple[PolarisLogin, ToolBroker]:
        login = create_principal(self.root, grant.role)
        privileges = ["TABLE_READ_PROPERTIES", "TABLE_READ_DATA"]
        if grant.mode == "read-write":
            privileges.append("TABLE_WRITE_DATA")
        grant_native_access(
            self.root, login, self.name, [_grant(grant.name, privilege) for privilege in privileges]
        )
        return login, ToolBroker(
            self.store,
            grant,
            self.client,
            self.endpoint,
            login.client_id,
            login.client_secret,
            exclusive_registration=True,
        )


@asynccontextmanager
async def _tools(stack: PolarisStack, endpoint: str, catalog: str) -> AsyncIterator[_Tools]:
    store = PostgresStore(stack.dsn("huron_runtime"))
    await store.connect()
    async with (
        service(
            store=store,
            polaris_enabled=True,
            authorization_mode="internal",
            platform_admin_group="",
            group_directory_url="",
            platform_admin_user_id=PLATFORM_ADMIN.user_id,
        ) as api,
        httpx.AsyncClient(trust_env=False) as client,
    ):
        admin = replace(
            actor("alice"), authorization_mode="internal", policy=api.runtime.settings.policy
        )
        lake = api.runtime.lake
        await lake.organizations.create(admin, catalog)
        await lake.catalogs.create(admin, catalog, catalog, backend="polaris")
        await lake.namespaces.create(admin, catalog, "", "lab", backend="polaris")
        for path in (None, "lab"):
            current = await lake.bindings.get(admin, catalog, path)
            remote = NativeTarget(
                "fixture", "HURON", catalog, ("lab",) if path else (), secrets.token_hex(16)
            )
            binding = await lake.bindings.link(admin, catalog, current.fingerprint(), remote, path)
        reader = await _account(api, admin, catalog, "erin", Role.READER)
        writer = await _account(api, admin, catalog, "instrument", Role.CONTRIBUTOR)
        with stack.client() as root:
            _catalog(root, catalog, endpoint)

            fixture = _Catalog(catalog, binding, root, store, client, stack.endpoint)
            targets = (
                fixture.target("icechunk", "cube", reader, writer),
                fixture.target("iceberg", "events", reader, writer),
            )
        yield _Tools(api, admin, reader, catalog, targets)


async def _account(api: Service, admin: Actor, catalog: str, name: str, role: Role) -> Actor:
    account = replace(
        actor(name), authorization_mode="internal", policy=api.runtime.settings.policy
    )
    response = await api.client.get("/api/v1/auth/whoami", headers=await api.headers(name))
    assert account.user_id and response.raise_for_status().json()["user_id"] == str(account.user_id)
    await api.runtime.lake.grants.change_user_role(
        admin, ScopeType.ORGANIZATION, catalog, role, account.user_id, True
    )
    return account


def _catalog(root: httpx.Client, name: str, endpoint: str) -> None:
    location = f"s3://{BUCKET}/{name}/"
    catalog = {
        "name": name,
        "type": "INTERNAL",
        "properties": {
            "default-base-location": location,
            "polaris.config.allow.client-specified.table.location": "true",
            "polaris.config.enable.credential.vending": "true",
        },
        "storageConfigInfo": {
            "storageType": "S3",
            "allowedLocations": [location],
            "endpoint": endpoint,
            "endpointInternal": "http://storage:9000",
            "stsEndpoint": "http://storage:9000",
            "region": "us-east-1",
            "pathStyleAccess": True,
            "kmsUnavailable": True,
            "stsUnavailable": False,
        },
    }
    root.post(MANAGEMENT + "/catalogs", json={"catalog": catalog}).raise_for_status()
    root.post(
        f"/api/catalog/v1/{name}/namespaces", json={"namespace": ["lab"], "properties": {}}
    ).raise_for_status()


def _listing(catalog: str, kind: Kind) -> str:
    if kind == "icechunk":
        return f"/api/catalog/polaris/v1/{catalog}/namespaces/lab/icechunk-repositories"
    return f"/api/catalog/v1/{catalog}/namespaces/lab/tables"


def _create(root: httpx.Client, path: str, kind: Kind, name: str, location: str) -> UUID | None:
    body: dict[str, object] = {"name": name, "location": location + "/"}
    if kind == "iceberg":
        field = {"id": 1, "name": "value", "required": True, "type": "int"}
        body["schema"] = {"type": "struct", "schema-id": 0, "fields": [field]}
    data = root.post(path, json=body).raise_for_status().json()
    return UUID(data["metadata"]["table-uuid"]) if kind == "iceberg" else None


def _grant(name: str, privilege: str) -> dict[str, object]:
    return {"type": "table", "namespace": ["lab"], "tableName": name, "privilege": privilege}


def _object(endpoint: str, lease: S3Lease, target: _Target, method: str = "GET") -> int:
    address = endpoint + "/" + BUCKET + urlsplit(target.location).path + "/sample"
    return object_status(
        address, method, lease.access_key_id, lease.secret_access_key, lease.session_token
    )


def _snapshot(endpoint: str, lease: S3Lease, *, write: bool) -> str:
    script = Path(__file__).resolve().parents[1] / "support" / "polaris_icechunk.py"
    config = {
        "endpoint": endpoint,
        "prefix": lease.prefix,
        "write": write,
        "access_key_id": lease.access_key_id,
        "secret_access_key": lease.secret_access_key,
        "session_token": lease.session_token,
    }
    native = subprocess.run(
        [os.environ["HURON_TEST_ICECHUNK_PYTHON"], "-B", "-I", str(script)],
        env={"AWS_EC2_METADATA_DISABLED": "true", "TOKIO_WORKER_THREADS": "2"},
        input=json.dumps(config),
        text=True,
        capture_output=True,
        check=True,
        timeout=20,
    )
    return native.stdout.strip()


def _commit(stack: PolarisStack, target: _Target) -> None:
    body = {
        "identifier": {"namespace": ["lab"], "name": target.name},
        "requirements": [{"type": "assert-table-uuid", "uuid": str(target.table_uuid)}],
        "updates": [{"action": "set-properties", "updates": {"test.status": "written"}}],
    }
    with stack.client(target.writer_login) as writer:
        initial = writer.get(target.path).raise_for_status().json()
        revision = writer.post(target.path, json=body).raise_for_status().json()
        assert initial["metadata-location"] != revision["metadata-location"]
    with stack.client(target.reader_login) as reader:
        metadata = reader.get(target.path).raise_for_status().json()["metadata"]
        assert metadata["properties"]["test.status"] == "written"
        assert reader.post(target.path, json=body).status_code == 403


def _denied_siblings(stack: PolarisStack, target: _Target) -> None:
    for login in (target.reader_login, target.writer_login):
        with stack.client(login) as client:
            path = target.path + "-sibling"
            assert client.get(path).status_code == 403
            assert client.get(path + "/credentials").status_code == 403


async def _revoke(tools: _Tools, endpoint: str) -> None:
    leases = [await t.reader.renew(await t.reader.issue()) for t in tools.targets]
    assert tools.account.user_id
    start = time.monotonic()
    await tools.api.runtime.lake.grants.change_user_role(
        tools.admin, ScopeType.ORGANIZATION, tools.org, Role.READER, tools.account.user_id, False
    )
    for target, lease in zip(tools.targets, leases, strict=True):
        with pytest.raises(Forbidden):
            await target.reader.renew(lease)
        with pytest.raises(Forbidden):
            await target.reader_broker.session(tools.account).issue()
        assert _object(endpoint, lease, target) == 200
    print(f"Broker denied renewal and fresh issue after {time.monotonic() - start:.3f}s")
    await asyncio.gather(
        *(
            _wait_for_expiry(endpoint, target, lease, start)
            for target, lease in zip(tools.targets, leases, strict=True)
        )
    )


async def _wait_for_expiry(endpoint: str, target: _Target, lease: S3Lease, start: float) -> None:
    while True:
        code = _object(endpoint, lease, target)
        elapsed = time.monotonic() - start
        assert elapsed <= DEADLINE
        if code == 400:
            break
        assert code == 200
        await asyncio.sleep(0.2)
    # The pinned RustFS build reports an expired session as InvalidRequest.
    # Verify its expiry time and a fresh control read on the same object.
    assert time.time() >= lease.expires_at_ms / 1000
    assert _object(endpoint, await target.writer.issue(), target) == 200
    print(f"{target.kind} storage denied the issued lease after {elapsed:.3f}s")
