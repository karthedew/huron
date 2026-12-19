"""Verify the restricted worker against the companion's catalog HTTP interface."""

from __future__ import annotations

import json
from dataclasses import replace
from uuid import uuid4

import httpx
import pytest

from huron.applications.polaris.provision import PolarisProvisioner
from huron.core.lake.bindings.models import Binding, NativeTarget
from huron.core.lake.provision import Intent
from huron.core.security.rbac import Actor
from huron.pkg.errors import Unavailable

ORIGIN = "https://service.invalid"
LOCATION = "file:///warehouse/solar/approved"
TARGET = NativeTarget("companion", "HURON", "a.b", ("north & south", "x%1F"), "9007199254740993")
PARENT = Binding(uuid4(), uuid4(), 3, TARGET, 1)
ACTOR = Actor("operator", "Test", frozenset())
NAME = "x.y %雪"
NAMESPACES = b"/api/catalog/v1/a.b/namespaces"
PREFIX = b"/a.b/namespaces/north%20%26%20south%1Fx%251F"
REPOS = b"/api/catalog/polaris/v1" + PREFIX + b"/icechunk-repositories"
MARK = {"huron-request-id": "server-only-receipt"}


@pytest.mark.parametrize(
    ("kind", "path", "key"),
    [
        ("namespace", NAMESPACES, b"/north%20%26%20south%1Fx%251F%1F"),
        ("icechunk", REPOS, b"/"),
    ],
)
async def test_one_create_for_the_approved_registration_and_separate_live_observations(
    kind: str, path: bytes, key: bytes
) -> None:
    calls: list[httpx.Request] = []
    expected = (
        {"namespace": [*TARGET.namespace, NAME], "properties": MARK}
        if kind == "namespace"
        else {"name": NAME, "location": LOCATION + "/", "properties": MARK}
    )

    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/tokens"):
            assert b"PRINCIPAL_ROLE%3Aprovision" in request.content
            return _token()
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(404)
        if request.method == "POST":
            assert request.url.raw_path == path
            assert json.loads(request.content) == expected
        document = expected if kind == "namespace" else {"repository": expected}
        return httpx.Response(200, json=document)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        worker = _worker(client, kind, LOCATION if kind == "icechunk" else None)
        intent = _intent(kind)
        assert worker.approves(intent)
        assert await worker.inspect(intent) == "missing"
        assert await worker.create(intent) is None
        assert await worker.inspect(intent) == "matched"

    assert [call.method for call in calls] == ["GET", "POST", "GET"]
    assert calls[0].url == calls[2].url
    assert calls[0].url.raw_path == path + key + b"x.y%20%25%E9%9B%AA"
    for call in calls:
        assert call.headers["Polaris-Realm"] == "HURON"
        assert call.headers["Authorization"] == "Bearer worker-token"
        assert "Polaris-Icechunk-Repository-Access-Delegation" not in call.headers
        assert "X-Iceberg-Access-Delegation" not in call.headers


async def test_approval_rejects_a_different_parent_revision_kind_or_child_offline() -> None:
    def unexpected(request: httpx.Request) -> httpx.Response:
        pytest.fail("unapproved network dispatch")

    async with httpx.AsyncClient(transport=httpx.MockTransport(unexpected)) as client:
        worker = _worker(client)
        request = _intent()
        for other in (
            replace(request, binding=replace(PARENT, namespace_id=uuid4())),
            replace(request, binding=replace(PARENT, revision=PARENT.revision + 1)),
            replace(request, binding=replace(PARENT, parent_revision=2)),
            replace(request, binding=replace(PARENT, target=None)),
            replace(request, name="other"),
            replace(request, kind="icechunk"),
        ):
            assert not worker.approves(other)
            with pytest.raises(Unavailable):
                await worker.create(other)
            with pytest.raises(Unavailable):
                await worker.inspect(other)

        unsafe = replace(PARENT, target=replace(TARGET, catalog=".."))
        pinned = PolarisProvisioner(
            client,
            ORIGIN,
            "worker",
            "secret",
            "provision",
            unsafe.namespace_id,
            unsafe.fingerprint(),
            "namespace",
            NAME,
        )
        with pytest.raises(Unavailable):
            await pinned.inspect(replace(request, binding=unsafe))


@pytest.mark.parametrize(
    ("kind", "name", "location"),
    [
        ("iceberg", NAME, None),
        ("namespace", NAME, LOCATION),
        ("namespace", "a/b", None),
        ("namespace", "..", None),
        ("namespace", "a\x1fb", None),
        ("icechunk", NAME, None),
        ("icechunk", NAME, "/relative"),
        ("icechunk", NAME, "s3:///missing-bucket"),
        ("icechunk", NAME, "s3://role:secret@private/key"),
        ("icechunk", NAME, "s3://private/key?auth=secret"),
        ("icechunk", NAME, "file:///data/../secret"),
        ("icechunk", NAME, "file://host/share/key"),
        ("icechunk", NAME, "file:/noncanonical"),
        ("icechunk", NAME, "s3://bucket/path//"),
        ("icechunk", NAME, "https://irrelevant.invalid/private"),
        ("icechunk", NAME, "s3://bucket"),
    ],
)
async def test_configuration_rejects_ambiguous_or_unsafe_targets(
    kind: str, name: str, location: str | None
) -> None:
    async with httpx.AsyncClient() as client:
        with pytest.raises(ValueError):
            _worker(client, kind, location, name)


async def test_configuration_requires_a_complete_binding_fingerprint() -> None:
    async with httpx.AsyncClient() as client:
        with pytest.raises(ValueError):
            PolarisProvisioner(
                client, ORIGIN, "worker", "secret", "provision", uuid4(), "1", "namespace", NAME
            )


@pytest.mark.parametrize("location", ["gs://bucket/prefix", "abfss://science@account/data"])
async def test_object_store_locations_are_fixed_by_the_operator(location: str) -> None:
    async with httpx.AsyncClient() as client:
        worker = _worker(client, "icechunk", location)
        assert worker.approves(_intent("icechunk"))


@pytest.mark.parametrize(
    ("kind", "document"),
    [
        ("namespace", {"namespace": [NAME], "properties": MARK}),
        ("namespace", {"namespace": [*TARGET.namespace, NAME]}),
        ("namespace", {"namespace": [*TARGET.namespace, NAME], "properties": ["wrong"]}),
        ("icechunk", {}),
        ("icechunk", {"name": "other", "location": LOCATION + "/", "properties": MARK}),
        ("icechunk", {"name": NAME, "location": "file:///other/", "properties": MARK}),
        ("icechunk", {"name": NAME, "location": LOCATION + "/", "properties": {}}),
        (
            "icechunk",
            {
                "name": NAME,
                "location": LOCATION + "/",
                "properties": {"huron-request-id": "copied-from-another-operation"},
            },
        ),
    ],
)
async def test_an_unproven_registration_is_a_conflict_and_never_a_reason_to_retry(
    kind: str, document: dict[str, object]
) -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            assert request.url.path.endswith("/tokens")
            return _token()
        result = {"repository": document} if kind == "icechunk" else document
        return httpx.Response(200, json=result)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        worker = _worker(client, kind, LOCATION + "/" if kind == "icechunk" else None)
        assert await worker.inspect(_intent(kind)) == "conflict"


@pytest.mark.parametrize("status", [307, 401, 403, 409, 500])
async def test_a_service_failure_cannot_establish_absence_or_trigger_a_replay(status: int) -> None:
    calls: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/tokens"):
            return _token()
        calls.append(request.method)
        assert request.url.host == "service.invalid"
        return httpx.Response(
            status,
            headers={"Location": "https://redirect.invalid"},
            text="private raw response",
        )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(respond), follow_redirects=True
    ) as client:
        worker = _worker(client, "icechunk", "s3://warehouse/approved/")
        request = _intent("icechunk")
        for call in (worker.create, worker.inspect):
            with pytest.raises(Unavailable) as failure:
                await call(request)
            assert "private" not in str(failure.value.problem())
    assert calls == ["POST", "GET"]


def _intent(kind: str = "namespace") -> Intent:
    return Intent(uuid4(), PARENT, ACTOR, kind, NAME, MARK["huron-request-id"])


def _worker(
    client: httpx.AsyncClient,
    kind: str = "namespace",
    location: str | None = None,
    name: str = NAME,
) -> PolarisProvisioner:
    assert PARENT.namespace_id is not None
    return PolarisProvisioner(
        client,
        ORIGIN,
        "worker",
        "worker-secret",
        "provision",
        PARENT.namespace_id,
        PARENT.fingerprint(),
        kind,
        name,
        location,
    )


def _token() -> httpx.Response:
    return httpx.Response(
        200, json={"access_token": "worker-token", "token_type": "bearer", "expires_in": 60}
    )
