"""Signed company evidence through Huron's public and private ASGI services in isolation."""

import asyncio
import json
import secrets
from collections.abc import AsyncIterator
from dataclasses import dataclass, replace
from datetime import timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import pytest

from huron.applications.decisions import create_app
from huron.core.lake.bindings.models import NativeTarget
from huron.core.metastore.postgres import PostgresStore, PostgresTransaction
from huron.core.security.rbac import Role, Scope
from tests.fakes.issuer import FakeIssuer
from tests.support.api import Service, service
from tests.support.lake import PLATFORM_ADMIN
from tests.support.postgres import truncate

pytestmark = pytest.mark.integration
DECISIONS = "/private/v1/decisions"
AUDIENCE = "polaris-tools"
ROOT = NativeTarget("local", "trial", "wind", (), "catalog-01")
CHILD = replace(ROOT, namespace=("data.2026",), identity="ns-01")
REGISTRATION = {
    "realm": "trial",
    "catalog": "wind",
    "namespace": ["data.2026"],
    "name": "grid",
    "format": "icechunk",
    "registration_id": "9223372036854775806",
    "table_uuid": None,
    "location": "s3://trial/grid/",
}
REQUEST = {**REGISTRATION, "action": "issue", "mode": "read", "subject": "sub-erin"}


@dataclass
class Trial:
    """One approved registration served by the API and the private decision service."""

    api: Service
    client: httpx.AsyncClient
    secret: str

    def evidence(self, **claims: Any) -> str:
        """Sign a tool token as the test issuer."""
        return self.api.issuer.sign(
            "erin", now=self.api.clock.now().timestamp(), audience=AUDIENCE, **claims
        )

    async def allowed(self, token: str, **changes: Any) -> bool:
        """The only successful outcome is a matching positive decision."""
        correlation = str(uuid4())
        response = await self.client.post(
            DECISIONS,
            json={**REQUEST, "request_id": correlation, **changes},
            headers={"X-Huron-Evidence": token},
        )
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        assert response.json() in [
            {"request_id": correlation, "allow": False},
            {"request_id": correlation, "allow": True},
        ]
        return bool(response.json()["allow"])


@pytest.fixture
async def trial(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> AsyncIterator[Trial]:
    store = None
    database_url = ""
    if getattr(request, "param", None) == "postgres":
        database_url = request.getfixturevalue("database_url")
        await truncate(database_url)
        store = PostgresStore(database_url)
        await store.connect()
    async with service(
        store=store,
        database_url=database_url,
        authorization_mode="oidc_groups",
        groups_pointer="/groups",
        group_directory_url="",
        polaris_enabled=True,
    ) as api:
        lake = api.runtime.lake
        settings = api.runtime.settings
        admin = replace(PLATFORM_ADMIN, authorization_mode="oidc_groups", policy=settings.policy)
        await lake.organizations.create(admin, "earth")
        await lake.grants.set_organization_role(admin, "earth", Role.READER, ["readers"])
        await lake.grants.set_organization_role(admin, "earth", Role.CONTRIBUTOR, ["writers"])
        await lake.catalogs.create(admin, "earth", "north")
        await lake.namespaces.create(admin, "north", "", "samples", True)
        before = await lake.bindings.get(admin, "north")
        await lake.bindings.link(admin, "north", before.fingerprint(), ROOT)
        before = await lake.bindings.get(admin, "north", "samples")
        link = await lake.bindings.link(admin, "north", before.fingerprint(), CHILD, "samples")
        config = {
            "instance_id": str(settings.instance_id),
            "deployment": "local",
            "audience": AUDIENCE,
            "client_ids": [AUDIENCE],
            "registrations": [{**REGISTRATION, "binding_fingerprint": link.fingerprint()}],
        }
        file = tmp_path / "decisions.json"
        file.write_text(json.dumps(config))
        secret = secrets.token_hex(32)
        monkeypatch.setenv("HURON_DECISION_FILE", str(file))
        monkeypatch.setenv("HURON_DECISION_SECRET", secret)
        app = create_app(
            settings=settings, store=api.runtime.store, http=api.runtime.http, clock=api.clock
        )
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="https://decisions.test",
                headers={"Authorization": f"Bearer {secret}"},
            ) as client,
        ):
            yield Trial(api, client, secret)


async def test_a_signed_reader_discovers_and_reads_until_revocation(trial: Trial) -> None:
    api = trial.api
    user = await api.token("erin", groups=["readers"])
    headers = {"Authorization": f"Bearer {user}"}
    token = trial.evidence(groups=["readers"])
    hierarchy = "/api/v1/catalogs/north/hierarchy?path=samples"
    assert (await api.client.get(hierarchy, headers=headers)).status_code == 200
    assert await trial.allowed(token)
    assert not await trial.allowed(token, mode="write")
    admin = replace(
        PLATFORM_ADMIN, authorization_mode="oidc_groups", policy=api.runtime.settings.policy
    )
    await api.runtime.lake.grants.set_organization_role(admin, "earth", Role.READER, [])
    assert not await trial.allowed(token, action="deliver")
    assert not await trial.allowed(token, action="renew")
    assert (await api.client.get(hierarchy, headers=headers)).status_code == 404


async def test_membership_removal_affects_fresh_claims_before_old_evidence_expires(
    trial: Trial,
) -> None:
    """Leave Huron grants in place and change just the issuer's group assertion."""
    api = trial.api
    hierarchy = "/api/v1/catalogs/north/hierarchy?path=samples"
    original = await api.token("erin", groups=["readers"], expires_in=1800)
    auth = {"Authorization": f"Bearer {original}"}
    previous = trial.evidence(groups=["readers"], expires_in=1800)
    assert await trial.allowed(previous)
    api.clock.advance(timedelta(seconds=899))
    fresh = await api.token("erin", groups=[])
    no_groups = {"Authorization": f"Bearer {fresh}"}
    assert (await api.client.get(hierarchy, headers=no_groups)).status_code == 404
    assert not await trial.allowed(trial.evidence(groups=[]), action="renew")
    assert (await api.client.get(hierarchy, headers=auth)).status_code == 200
    assert await trial.allowed(previous, action="renew")
    api.clock.advance(timedelta(seconds=1))
    assert (await api.client.get(hierarchy, headers=auth)).status_code == 401
    assert not await trial.allowed(previous, action="renew")
    assert await trial.allowed(trial.evidence(groups=["readers"]))


async def test_both_identity_checks_are_required_for_a_fresh_decision(trial: Trial) -> None:
    token = trial.evidence(groups=["writers"])
    for action in ("issue", "renew", "deliver"):
        assert await trial.allowed(token, action=action, mode="write")
    assert not await trial.allowed(token, subject="sub-someone-else")
    signed = {"groups": ["readers"]}
    for bad in (
        trial.evidence(),
        trial.evidence(groups="readers"),
        trial.evidence(groups=[]),
        trial.evidence(groups=[""]),
        trial.evidence(**signed, exp=0),
        trial.evidence(**signed, iss="https://other.test"),
        trial.evidence(**signed, aud=[AUDIENCE, "other"], azp="other"),
        trial.evidence(**signed, aud="huron-cli"),
        await trial.api.token("erin", **signed),
        "not-a-token",
    ):
        assert not await trial.allowed(bad)
    body = {**REQUEST, "request_id": str(uuid4())}
    response = await trial.client.post(
        DECISIONS, json=body, headers={"Authorization": "Bearer invalid", "X-Huron-Evidence": token}
    )
    assert response.status_code == 401 and response.json() == {"allow": False}
    assert (await trial.api.client.post(DECISIONS, json=body)).status_code == 404
    assert (await trial.client.get("/openapi.json")).status_code == 404


async def test_no_action_can_target_a_replacement_or_broader_scope(trial: Trial) -> None:
    token = trial.evidence(groups=["writers"])
    for changed in (
        {"registration_id": "9223372036854775805"},
        {"location": "s3://trial/other/"},
        {"name": "sibling"},
        {"realm": "other"},
        {"catalog": "south"},
        {"namespace": ["data", "2026"]},
    ):
        assert not await trial.allowed(token, **changed)
    for invalid in (
        {"request_id": "private-id"},
        {"subject": "   "},
        {"action": "grant"},
        {"action": "commit"},
        {"table_uuid": str(uuid4())},
        {"mode": "admin"},
        {"groups": ["writers"]},
        {"roles": ["platform_admin"]},
        {"deployment": "other"},
    ):
        response = await trial.client.post(
            DECISIONS,
            json={**REQUEST, "request_id": str(uuid4()), **invalid},
            headers={"X-Huron-Evidence": token},
        )
        assert response.status_code == 400 and response.json() == {"allow": False}


async def test_no_ambiguous_or_oversized_request_can_authorize(trial: Trial) -> None:
    token = trial.evidence(groups=["readers"])
    body = json.dumps({**REQUEST, "request_id": str(uuid4())})
    headers = {"Content-Type": "application/json", "X-Huron-Evidence": token}
    wrong_type = await trial.client.post(
        DECISIONS, content=body, headers={**headers, "Content-Type": "text/plain"}
    )
    assert wrong_type.status_code == 400 and wrong_type.json() == {"allow": False}
    for raw in ('{"subject": "sub-mallory",' + body[1:], " " * 32768 + body):
        response = await trial.client.post(DECISIONS, content=raw, headers=headers)
        assert response.status_code == 400 and response.json() == {"allow": False}
    for key in ("Authorization", "X-Huron-Evidence"):
        original = trial.client.headers["authorization"] if key == "Authorization" else token
        duplicates = [(key, original), (key, "other")]
        if key == "Authorization":
            duplicates.append(("X-Huron-Evidence", token))
        response = await trial.client.post(
            DECISIONS,
            content=body,
            headers=[("Content-Type", "application/json"), *duplicates],
        )
        assert response.status_code == 401 and response.json() == {"allow": False}


async def test_audit_identifies_account_and_scope_without_raw_claims_or_locations(
    trial: Trial, capsys: pytest.CaptureFixture[str]
) -> None:
    token = trial.evidence(groups=["readers"])
    assert await trial.allowed(token)
    assert not await trial.allowed(token, mode="write")
    captured = capsys.readouterr()
    assert token not in captured.err
    assert trial.secret not in captured.err
    assert "s3://" not in captured.err
    assert "sub-erin" not in captured.err and "readers" not in captured.err
    events = [json.loads(line) for line in captured.err.splitlines()]
    assert [entry["allow"] for entry in events] == [True, False]
    assert events[0]["actor_id"] == events[1]["actor_id"] and events[0]["actor_id"]
    assert events[0]["scope"] == events[1]["scope"] and events[0]["scope"]
    assert events[0]["action"] == "issue" and events[0]["request_id"]


async def test_new_signing_key_requires_refresh_and_claims_expire_at_the_original_deadline(
    trial: Trial,
) -> None:
    assert await trial.allowed(trial.evidence(groups=["readers"]))
    issuer = FakeIssuer(kid="rotated")
    trial.api.issuer.extra_jwks.extend(issuer.jwks()["keys"])
    token = issuer.sign(
        "erin",
        audience=AUDIENCE,
        groups=["readers"],
        expires_in=1800,
        now=trial.api.clock.now().timestamp(),
    )
    assert not await trial.allowed(token)
    trial.api.clock.advance(timedelta(seconds=60))
    assert await trial.allowed(token)
    trial.api.clock.advance(timedelta(seconds=840))
    assert not await trial.allowed(token, action="renew")


@pytest.mark.usefixtures("database_url")
@pytest.mark.parametrize("trial", ["postgres"], indirect=True)
@pytest.mark.parametrize("repeatable_default", [False, True])
async def test_restart_rotates_service_credentials_and_rechecks_revocation_after_lock_wait(
    trial: Trial, monkeypatch: pytest.MonkeyPatch, repeatable_default: bool
) -> None:
    api = trial.api
    store = api.runtime.store
    assert isinstance(store, PostgresStore)
    token = trial.evidence(groups=["readers"])
    assert await trial.allowed(token)
    secret = secrets.token_hex(32)
    monkeypatch.setenv("HURON_DECISION_SECRET", secret)
    url = api.runtime.settings.database_url
    if repeatable_default:
        separator = "&" if "?" in url else "?"
        url += separator + "default_transaction_isolation=repeatable%20read"
    app = create_app(
        settings=api.runtime.settings.model_copy(update={"store": "postgres", "database_url": url}),
        http=api.runtime.http,
        clock=api.clock,
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="https://decisions.test",
            headers={"Authorization": f"Bearer {secret}"},
        ) as client,
    ):
        fresh = Trial(api, client, secret)
        assert await fresh.allowed(token)
        old = await client.post(
            DECISIONS,
            json={**REQUEST, "request_id": str(uuid4())},
            headers={"Authorization": f"Bearer {trial.secret}", "X-Huron-Evidence": token},
        )
        assert old.status_code == 401
        async with asyncio.timeout(10), asyncio.TaskGroup() as tasks, store.transaction() as tx:
            org = await tx.organizations.get_by_name("earth")
            assert org
            scope = Scope.organization(org.id)
            await tx.lock_authority(scope, exclusive=True)
            await tx.grants.replace(scope, Role.READER, [], "admin")
            decision = tasks.create_task(fresh.allowed(token, action="deliver"))
            await _wait_for_lock(tx)
        assert not decision.result()
        assert not await fresh.allowed(token, action="renew")


@pytest.mark.usefixtures("database_url")
@pytest.mark.parametrize("trial", ["postgres"], indirect=True)
@pytest.mark.parametrize("remove_namespace", [False, True])
async def test_a_waiting_delivery_rejects_a_removed_link_or_namespace(
    trial: Trial, remove_namespace: bool
) -> None:
    api = trial.api
    store = api.runtime.store
    assert isinstance(store, PostgresStore)
    token = trial.evidence(groups=["readers"])
    assert await trial.allowed(token)
    async with asyncio.timeout(10), asyncio.TaskGroup() as tasks, store.transaction() as tx:
        child = await tx.bindings.resolve("local", "trial", "wind", ("data.2026",))
        assert child and child.namespace_id
        await tx.lock_catalog(child.catalog_id)
        decision = tasks.create_task(trial.allowed(token, action="deliver"))
        await _wait_for_lock(tx)
        await tx.bindings.save(
            replace(child, revision=child.revision + 1, target=None), child.revision
        )
        if remove_namespace:
            await tx.namespaces.delete(child.namespace_id)
    assert not decision.result()
    assert not await trial.allowed(token, action="renew")


async def test_an_issuer_outage_and_remote_plain_http_cannot_authorize(
    trial: Trial, capsys: pytest.CaptureFixture[str]
) -> None:
    token = trial.evidence(groups=["writers"])
    api = trial.api

    def offline(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="sensitive provider diagnostic")

    async with httpx.AsyncClient(transport=httpx.MockTransport(offline)) as http:
        app = create_app(
            settings=api.runtime.settings,
            store=api.runtime.store,
            http=http,
            clock=api.clock,
        )
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app, client=("192.0.2.1", 9000)),
                headers={"Authorization": f"Bearer {trial.secret}", "X-Huron-Evidence": token},
            ) as client,
        ):
            for scheme, status in [("http", 401), ("https", 503)]:
                response = await client.post(
                    f"{scheme}://decisions.test{DECISIONS}",
                    json={**REQUEST, "request_id": str(uuid4())},
                )
                assert response.status_code == status
                assert response.json() == {"allow": False}
    captured = capsys.readouterr()
    assert "sensitive provider diagnostic" not in captured.err
    assert trial.secret not in captured.err and token not in captured.err


async def _wait_for_lock(tx: PostgresTransaction) -> None:
    while not await tx.connection.fetchval(
        "select exists(select from pg_locks where not granted and locktype='advisory'"
        " and pg_backend_pid()=any(pg_blocking_pids(pid)))"
    ):
        await asyncio.sleep(0)
