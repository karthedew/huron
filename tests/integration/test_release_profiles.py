"""Exercise clean installs and populated upgrades through the PostgreSQL-backed API."""

import asyncio
import os
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from uuid import UUID

import httpx
import pytest
from alembic import command

from huron.applications.api.app import create_app
from huron.applications.api.readers import ReaderSettings
from huron.applications.api.settings import Settings
from huron.core.metastore.postgres import PostgresStore
from huron.core.security.rbac import Role, Scope
from tests.fakes.groups import groups_transport
from tests.fakes.issuer import ISSUER, FakeIssuer
from tests.support.api import INSTANCE_ID, USERS, settings
from tests.support.catalog import collection, tree
from tests.support.lake import STRANGER
from tests.support.postgres import alembic_config, migrated_database
from tests.support.volume import profile

pytestmark = pytest.mark.integration

V1 = "/api/v1"
ORGS = V1 + "/organizations"
CAT = V1 + "/catalogs/ocean"
ME = V1 + "/auth/whoami"
SECRET = "release-test-credential-" + "F" * 32
ACCESS = "release-test-token-" + "A" * 32
FILES = "release-test-reader-" + "R" * 32
READER = "HURON_POLARIS_READER_RELEASE"
TARGET = dict(deployment="lab", realm="HURON", catalog="science", identity="original")


@dataclass(frozen=True)
class Deployment:
    """Independent switches on an otherwise identical service configuration."""

    files: bool
    polaris: bool

    def config(self, url: str, root: Path, reader: ReaderSettings | None = None) -> Settings:
        """Retain approved profiles when suspending a service."""
        return settings(
            store="postgres",
            database_url=url,
            log_format="json",
            filesystem_enabled=self.files,
            polaris_enabled=self.polaris,
            raw_profiles={"local": profile(root)},
            polaris_readers=[reader] if reader else [],
        )


@pytest.mark.parametrize(
    "revision", ["head", "0008_authorization_config"], ids=["empty", "populated"]
)
@pytest.mark.parametrize(
    "deployment",
    [Deployment(True, False), Deployment(False, True), Deployment(True, True)],
    ids=["filesystem", "polaris", "combined"],
)
def test_profile_restart_and_rollback_preserve_authority_and_records(
    database_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    revision: str,
    deployment: Deployment,
) -> None:
    """Use a new PostgreSQL database for every install path and deployment."""
    for key in tuple(os.environ):
        if key.startswith("HURON_"):
            monkeypatch.delenv(key)
    monkeypatch.setenv(READER, SECRET)
    monkeypatch.setenv("HURON_READER_SECRET", FILES)
    with migrated_database(database_url, revision) as url:
        legacy = None
        if revision != "head":
            legacy = asyncio.run(_populate(url))
            asyncio.run(_before_upgrade(deployment.config(url, tmp_path)))
            command.upgrade(alembic_config(url), "head")
        calls: list[str] = []
        issuer = FakeIssuer()
        groups = groups_transport(USERS)

        async def provider(
            transport: httpx.AsyncHTTPTransport, request: httpx.Request
        ) -> httpx.Response:
            if request.url.host == "idp.test":
                return issuer.handler(request)
            if request.url.host == "groups.test":
                return await groups.handle_async_request(request)
            assert request.url.host == "provider.invalid"
            calls.append(request.method)
            if request.method == "POST":
                assert request.url.path.endswith("/v1/oauth/tokens")
                return httpx.Response(
                    200, json={"access_token": ACCESS, "expires_in": 60, "token_type": "bearer"}
                )
            assert request.url.path.endswith("/v1/science/namespaces")
            if len(calls) == 2:
                return httpx.Response(503, text=SECRET)
            return httpx.Response(200, json={"namespaces": [["unapproved"]]})

        monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", provider)
        asyncio.run(_exercise(deployment, url, tmp_path, legacy, issuer))
        assert calls == (["POST", "GET"] * 2 if deployment.polaris else [])
        logs = capsys.readouterr()
        assert "broker.exchange" in logs.out
        assert not any(secret in logs.out + logs.err for secret in (SECRET, ACCESS, FILES))


@dataclass(frozen=True)
class _Records:
    """Local identities, link tag and the access token from the original process."""

    organization: str
    catalog: str
    tag: str
    account: str
    user: dict[str, str] = field(repr=False)

    @property
    def grant(self) -> str:
        """The API address of the direct reader assignment."""
        return f"{CAT}/user-grants/reader/{self.account}"


async def _exercise(
    deployment: Deployment, url: str, root: Path, legacy: str | None, issuer: FakeIssuer
) -> None:
    initial = deployment.config(url, root)
    original = await _enroll(initial, issuer)
    reader = ReaderSettings.model_validate(
        {
            **TARGET,
            "catalog_id": UUID(original.catalog),
            "endpoint": "https://provider.invalid",
            "client_id": "private-reader",
            "client_secret_env": READER,
            "role": "read-only",
            "namespaces": [],
        }
    )
    active = deployment.config(url, root, reader)
    paused = Deployment(False, False).config(url, root, reader)
    async with _start(active, issuer) as restarted:
        client = restarted.client
        assert (await client.get(CAT, headers=original.user)).status_code == 200
        assert (await client.delete(original.grant)).status_code == 204
        await _verify(restarted, original, deployment, legacy, 503 if deployment.polaris else 409)
    async with _start(paused, issuer) as offline:
        await _verify(offline, original, deployment, legacy, 409)
    async with _start(active, issuer) as restored:
        await _verify(restored, original, deployment, legacy, 200 if deployment.polaris else 409)


async def _populate(url: str) -> str:
    store = PostgresStore(url)
    await store.connect()
    try:
        _, catalog, namespace = await tree(store)
        record = collection(catalog, namespace, "legacy", metadata={"title": "Pre-upgrade"})
        async with store.transaction() as tx:
            await tx.collections.insert(record)
            assert STRANGER.user_id is not None
            await tx.grants.remember_user(STRANGER.user_id, ISSUER, "sub-mallory")
            assert await tx.grants.change_user_role(
                Scope.catalog(catalog.id), Role.READER, STRANGER.user_id, True
            )
        return str(record.id)
    finally:
        await store.close()


@asynccontextmanager
async def _client(config: Settings) -> AsyncGenerator[httpx.AsyncClient]:
    app = create_app(config)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://huron.test",
            event_hooks={"response": [_public_response]},
        ) as client,
    ):
        yield client


async def _before_upgrade(config: Settings) -> None:
    """An older search schema must not receive traffic from the new application."""
    async with _client(config) as client:
        assert (await client.get("/healthz")).status_code == 200
        response = await client.get("/readyz")
        assert response.status_code == 503
        assert response.json()["checks"]["database"] is False


async def _public_response(response: httpx.Response) -> None:
    body = await response.aread() + str(response.headers).encode()
    private = (
        SECRET,
        ACCESS,
        FILES,
        "private-reader",
        "provider.invalid",
        "reader.test",
        "nfs:/helio",
        READER,
    )
    assert not any(value.encode() in body for value in private)


@dataclass(frozen=True)
class _Session:
    """An API process with a live control plane and a test identity provider."""

    config: Settings
    client: httpx.AsyncClient
    issuer: FakeIssuer

    async def headers(self, name: str) -> dict[str, str]:
        """Exchange an ID token for a fresh application token."""
        response = await self.client.post(
            V1 + "/auth/exchange", json={"company_token": self.issuer.sign(name)}
        )
        response.raise_for_status()
        return {"Authorization": "Bearer " + response.json()["huron_token"]}


@asynccontextmanager
async def _start(config: Settings, issuer: FakeIssuer) -> AsyncGenerator[_Session]:
    async with _client(config) as client:
        health = await client.get("/healthz")
        assert health.json()["instance_id"] == str(INSTANCE_ID)
        await _ready(client)
        running = _Session(config, client, issuer)
        client.headers.update(await running.headers("alice"))
        features = (await client.get(V1 + "/capabilities")).json()
        assert features["collection_files"] is config.filesystem_enabled
        assert ("polaris" in features["modules"]) is config.polaris_enabled
        yield running


async def _ready(client: httpx.AsyncClient) -> None:
    response = await client.get("/readyz")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "checks": {"database": True, "signing_keys": True},
    }


async def _enroll(config: Settings, issuer: FakeIssuer) -> _Records:
    async with _start(config, issuer) as api:
        c = api.client
        org = (await c.post(ORGS, json={"name": "reserve"})).json()["id"]
        reservation = await c.put(
            ORGS + "/reserve/bindings", json={"organization_id": org, "profile": "local"}
        )
        if config.filesystem_enabled:
            assert reservation.json()["state"] == "pending"
            waiting = await c.post(
                ORGS + "/reserve/catalogs", json={"name": "waiting", "backend": "inherit"}
            )
            assert waiting.status_code == 409
        else:
            assert reservation.status_code == 409
        # Combined deployments can create a Polaris catalog under a pending filesystem parent.
        parent = "reserve"
        if not config.polaris_enabled:
            parent = "archive"
            (await c.post(ORGS, json={"name": parent})).raise_for_status()
        backend = "polaris" if config.polaris_enabled else "inherit"
        created = await c.post(
            f"{ORGS}/{parent}/catalogs", json={"name": "ocean", "backend": backend}
        )
        assert created.status_code == 201 and not created.json()["storage"]
        catalog = created.json()["id"]
        initial = await c.get(CAT + "/binding")
        linked = await c.put(
            CAT + "/binding",
            headers={"If-Match": initial.headers["etag"]},
            json=dict(TARGET, namespace=[]),
        )
        if config.polaris_enabled:
            assert linked.status_code == 200
        else:
            assert linked.status_code == 409
        tag = (await c.get(CAT + "/binding")).headers["etag"]
        user = await api.headers("mallory")
        account = (await c.get(ME, headers=user)).json()["user_id"]
        assert account and (await c.get(CAT, headers=user)).status_code == 404
        records = _Records(org, catalog, tag, account, user)
        assert (await c.put(records.grant)).status_code == 204
        assert (await c.get(CAT, headers=user)).status_code == 200
        return records


async def _verify(
    api: _Session,
    original: _Records,
    deployment: Deployment,
    legacy: str | None,
    native_status: int,
) -> None:
    client = api.client
    again = await api.headers("mallory")
    for headers in (original.user, again):
        assert (await client.get(ME, headers=headers)).json()["user_id"] == original.account
        assert (await client.get(CAT, headers=headers)).status_code == 404
        denied = await client.get(CAT + "/native", params={"kind": "namespace"}, headers=headers)
        assert denied.status_code == 404
    native = await client.get(CAT + "/native", params={"kind": "namespace"})
    assert native.status_code == native_status
    if native_status == 200:
        assert native.json()["items"] == []
    assert (await client.get(CAT)).json()["id"] == original.catalog
    assert (await client.get(CAT + "/binding")).headers["etag"] == original.tag
    if legacy:
        assert original.account == str(STRANGER.user_id)
        old = await client.get(f"{V1}/collections/{legacy}", headers=again)
        assert old.json()["metadata"] == {"title": "Pre-upgrade"}
        assert old.json()["identifier"] == "heliophysics.solar-wind.legacy"
    if deployment.files:
        status = await client.get(f"{V1}/operations/{original.organization}")
        if api.config.filesystem_enabled:
            assert (
                status.json()["id"] == original.organization and status.json()["state"] == "pending"
            )
        else:
            assert status.status_code == 409
    log = (await client.get(CAT + "/log")).json()["items"]
    actions = [row["action"] for row in log]
    assert actions.count("catalog.create") == 1
    assert actions.count("catalog.grant") == actions.count("catalog.revoke") == 1
    assert actions.count("binding.link") == int(deployment.polaris)
    await _ready(client)
