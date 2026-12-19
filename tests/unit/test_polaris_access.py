"""Exercise scoped tool access at the Polaris HTTP boundary."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import httpx
import pytest

from huron.applications.polaris.access import ToolAccess
from huron.core.lake.bindings.models import NativeTarget
from huron.pkg.clock import FrozenClock
from huron.pkg.errors import Forbidden, Unavailable

ORIGIN = "https://polaris.invalid"
PARENT = NativeTarget("lab", "HURON", "survey", ("x.y", "wind 1"), "approved-9")
LOCATION = "s3://observations/lab/wind"
TABLE = UUID("68effa46-c31d-4eba-874a-977ae91d963c")
NOW = datetime(2026, 12, 19, tzinfo=UTC)
EPOCH = int(NOW.timestamp()) * 1000
REPOSITORY = "polaris/v1/survey/namespaces/x.y%1Fwind%201/icechunk-repositories/cube"
ICEBERG = "v1/survey/namespaces/x.y%1Fwind%201/tables/cube"


@pytest.mark.parametrize(
    ("kind", "mode", "path", "header"),
    [
        ("icechunk", "read", REPOSITORY, "Polaris-Icechunk-Repository-Access-Delegation"),
        ("icechunk", "read-write", REPOSITORY, "Polaris-Icechunk-Repository-Access-Delegation"),
        ("iceberg", "read", ICEBERG, "X-Iceberg-Access-Delegation"),
        ("iceberg", "read-write", ICEBERG, "X-Iceberg-Access-Delegation"),
    ],
)
async def test_issue_and_refresh_check_live_identity_and_restrict_delegation(
    kind: str, mode: str, path: str, header: str
) -> None:
    trace: list[str] = []
    suffix = "?access-mode=" + mode if kind == "icechunk" else ""

    async def authorize() -> None:
        trace.append("authorize")

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.headers["Polaris-Realm"] == "HURON"
        assert "cookie" not in request.headers
        assert "client-secret" not in str(request.url)
        if request.method == "POST":
            assert request.url.path.endswith("/oauth/tokens")
            assert b"scope=PRINCIPAL_ROLE%3Atool-registration" in request.content
            return _oauth()
        assert request.method == "GET"
        assert request.headers["Authorization"] == "Bearer tool-token"
        url = str(request.url).removeprefix(ORIGIN + "/api/catalog/")
        if "/credentials" in url:
            trace.append("renew")
            assert url == path + "/credentials" + suffix
            assert header not in request.headers
            return httpx.Response(200, json=_lease(kind, mode, renewal=True))
        if header in request.headers:
            trace.append("issue")
            assert url == path + suffix
            assert request.headers[header] == "vended-credentials"
            return httpx.Response(200, json=_lease(kind, mode))
        trace.append("identity")
        assert url == path
        return httpx.Response(200, json=_registration(kind))

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        tool = _tool(client, kind, mode, authorize=authorize)
        first = await tool.issue()
        assert first.session_token == "private-token"
        assert first.expires_at_ms == EPOCH + 12000
        assert first.prefix == LOCATION + ("/" if kind == "icechunk" else "")
        assert "private" not in repr(first)
        next_lease = await tool.renew(first)
        assert next_lease.access_key_id == "private-id"
        assert next_lease.secret_access_key == "private-secret"
        assert next_lease.session_token == "renewed-token"
        assert "private" not in repr(tool)
    assert trace == [
        "authorize",
        "identity",
        "issue",
        "authorize",
        "authorize",
        "identity",
        "renew",
        "identity",
        "authorize",
    ]


@pytest.mark.parametrize(
    "changes",
    [
        {"exclusive_registration": False},
        {"max_lifetime_seconds": 0},
        {"max_lifetime_seconds": True},
        {"kind": "namespace"},
        {"mode": "admin"},
        {"name": "other/credentials"},
        {"target": replace(PARENT, namespace=())},
        {"table_uuid": TABLE},
        {"kind": "iceberg", "table_uuid": None},
        {"kind": "iceberg", "table_uuid": UUID(int=0)},
        {"location": "s3://bucket"},
        {"location": "s3://bucket/*"},
        {"location": "s3://user:password@bucket/data"},
        {"location": "s3://bucket/shared/../other"},
    ],
)
async def test_configuration_must_pin_a_single_scoped_registration(
    changes: dict[str, object],
) -> None:
    async with _script() as client:
        with pytest.raises(ValueError):
            _tool(client, **changes)


@pytest.mark.parametrize("deny", [1, 2, 3, 4])
async def test_authorization_failure_withholds_issue_and_renewal(deny: int) -> None:
    calls = 0

    async def authorize() -> None:
        nonlocal calls
        calls += 1
        if calls == deny:
            raise Forbidden("revoked")

    resource = _registration("icechunk")
    pages = [resource, _lease("icechunk"), resource, _lease("icechunk", renewal=True), resource]
    async with _script(*pages[: [0, 2, 2, 5][deny - 1]]) as client:
        tool = _tool(client, authorize=authorize)
        with pytest.raises(Forbidden, match="revoked"):
            lease = await tool.issue()
            await tool.renew(lease)
    assert calls == deny


async def test_renewal_refuses_foreign_and_expired_leases_without_network_access() -> None:
    clock = FrozenClock(NOW)
    async with _script(_registration("icechunk"), _lease("icechunk")) as client:
        tool = _tool(client, clock=clock)
        lease = await tool.issue()
        with pytest.raises(Forbidden):
            await _tool(client).renew(lease)
        clock.advance(timedelta(seconds=12))
        with pytest.raises(Forbidden):
            await tool.renew(lease)


@pytest.mark.parametrize(
    ("kind", "bad"),
    [
        ("icechunk", {"repository": {"name": "sibling", "location": LOCATION + "/"}}),
        ("icechunk", {"repository": {"name": "cube", "location": LOCATION + "-other/"}}),
        ("iceberg", {"metadata": {"location": LOCATION, "table-uuid": str(UUID(int=1))}}),
        ("iceberg", {"metadata": {"location": LOCATION + "-other", "table-uuid": str(TABLE)}}),
    ],
)
async def test_detect_replacement_before_issue_and_during_renewal(
    kind: str, bad: dict[str, object]
) -> None:
    resource = _registration(kind)
    async with _script(bad) as client:
        with pytest.raises(Forbidden):
            await _tool(client, kind).issue()
    async with _script(resource, _lease(kind), resource, _lease(kind, renewal=True), bad) as client:
        tool = _tool(client, kind)
        first = await tool.issue()
        with pytest.raises(Forbidden):
            await tool.renew(first)


@pytest.mark.parametrize(
    "properties",
    [
        {"write.data.path": LOCATION + "-sibling/"},
        {"write.metadata.path": LOCATION + "/../other"},
        {"write.data.path": 17},
    ],
)
async def test_iceberg_cannot_extend_a_grant_to_other_write_locations(
    properties: dict[str, object],
) -> None:
    metadata = {"location": LOCATION, "table-uuid": str(TABLE), "properties": properties}
    async with _script({"metadata": metadata}) as client:
        with pytest.raises(Forbidden):
            await _tool(client, "iceberg").issue()


@pytest.mark.parametrize(
    ("code", "error"),
    [
        (403, Forbidden),
        (404, Forbidden),
        (401, Unavailable),
        (500, Unavailable),
        (302, Unavailable),
    ],
)
async def test_no_retry_or_fallback_when_delegation_is_denied(
    code: int, error: type[Exception]
) -> None:
    async with _script(_registration("icechunk"), code) as client:
        with pytest.raises(error) as failed:
            await _tool(client).issue()
        assert "private" not in str(failed.value)


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"storage-access-configs": []},
        {"storage-access-configs": [{}, {}]},
        {"storage-access-configs": [{"prefix": LOCATION + "/", "config": None}]},
    ],
)
async def test_disabled_or_empty_vending_never_uses_an_alternate_config(
    body: dict[str, object],
) -> None:
    document = {
        **_registration("icechunk"),
        **body,
        "config": {"s3.access-key-id": "private-fallback"},
    }
    async with _script(_registration("icechunk"), document) as client:
        with pytest.raises(Unavailable):
            await _tool(client).issue()


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("s3.session-token", ""),
        ("s3.access-key-id", 1),
        ("s3.secret-access-key", "injected\nvalue"),
        ("s3.session-token-expires-at-ms", str(EPOCH)),
        ("s3.session-token-expires-at-ms", str(EPOCH + 12001)),
        ("s3.session-token-expires-at-ms", "not-an-expiry"),
        ("client.refresh-credentials-endpoint", "https://other.invalid/"),
        ("client.refresh-credentials-endpoint", REPOSITORY + "/credentials?access-mode=read-write"),
    ],
)
async def test_malformed_keys_expiry_and_refresh_paths_are_rejected(
    field: str, value: object
) -> None:
    document = _lease("icechunk")
    document["storage-access-configs"][0]["config"][field] = value
    async with _script(_registration("icechunk"), document) as client:
        with pytest.raises(Unavailable):
            await _tool(client).issue()


async def test_reject_a_broader_prefix_even_with_valid_keys() -> None:
    document = _lease("iceberg")
    document["storage-credentials"][0]["prefix"] = "s3://observations/lab/"
    async with _script(_registration("iceberg"), document) as client:
        with pytest.raises(Forbidden):
            await _tool(client, "iceberg").issue()


async def test_iceberg_requires_a_map_of_properties() -> None:
    metadata = {"location": LOCATION, "table-uuid": str(TABLE), "properties": []}
    async with _script({"metadata": metadata}) as client:
        with pytest.raises(Unavailable):
            await _tool(client, "iceberg").issue()


async def test_timeout_does_not_reveal_the_credential_source() -> None:
    async def timeout() -> None:
        raise TimeoutError("private source")

    async with _script() as client:
        with pytest.raises(Unavailable) as error:
            await _tool(client, authorize=timeout).issue()
        assert "private" not in str(error.value)


def _script(*responses: object) -> httpx.AsyncClient:
    pending = list(responses)

    def respond(request: httpx.Request) -> httpx.Response:
        assert pending, "unexpected remote call"
        if request.method == "POST":
            return _oauth()
        document = pending.pop(0)
        if isinstance(document, int):
            return httpx.Response(
                document, text="private reason", headers={"Location": "https://other.invalid"}
            )
        return httpx.Response(200, json=document)

    return httpx.AsyncClient(transport=httpx.MockTransport(respond), follow_redirects=True)


async def _allow() -> None:
    pass


def _tool(
    client: httpx.AsyncClient, kind: str = "icechunk", mode: str = "read", **changes: object
) -> ToolAccess:
    settings = {
        "target": PARENT,
        "kind": kind,
        "name": "cube",
        "mode": mode,
        "location": LOCATION,
        "table_uuid": TABLE if kind == "iceberg" else None,
        "clock": FrozenClock(NOW),
        "max_lifetime_seconds": 12,
        "authorize": _allow,
        "exclusive_registration": True,
    }
    settings.update(changes)
    return ToolAccess(client, ORIGIN, "tool-id", "client-secret", "tool-registration", **settings)


def _oauth() -> httpx.Response:
    return httpx.Response(
        200, json={"access_token": "tool-token", "token_type": "bearer", "expires_in": 60}
    )


def _registration(kind: str) -> dict[str, object]:
    if kind == "icechunk":
        return {"repository": {"name": "cube", "location": LOCATION + "/"}}
    return {"metadata": {"table-uuid": str(TABLE), "location": LOCATION}}


def _lease(kind: str, mode: str = "read", *, renewal: bool = False) -> dict[str, Any]:
    body = {} if renewal else _registration(kind)
    config = {
        "s3.access-key-id": "private-id",
        "s3.secret-access-key": "private-secret",
        "s3.session-token": "renewed-token" if renewal else "private-token",
        "s3.session-token-expires-at-ms": str(EPOCH + 12000),
    }
    key = "client.refresh-credentials-endpoint"
    if kind == "icechunk":
        config[key] = REPOSITORY + "/credentials?access-mode=" + mode
        body["storage-access-configs"] = [{"prefix": LOCATION + "/", "config": config}]
    else:
        if not renewal:
            body["config"] = {key: ICEBERG + "/credentials"}
        body["storage-credentials"] = [{"prefix": LOCATION, "config": config}]
    return body
