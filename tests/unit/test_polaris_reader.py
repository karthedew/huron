"""Exercise the metadata reader through the companion's published HTTP contract."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from urllib.parse import parse_qs

import httpx
import pytest

from huron.applications.polaris import PolarisReader, PolarisSession, validate_reader
from huron.core.lake.bindings.models import NativeTarget
from huron.core.lake.native import NativeDetail, NativePage
from huron.pkg.errors import Unavailable

ORIGIN = "https://service.invalid"
TARGET = NativeTarget("companion", "HURON", "sun & sky", ("A.B", "x%1F"), "9007199254740993")
TOKEN = {"access_token": "read-token", "token_type": "bearer", "expires_in": 60}
TABLE = "43fcd63b-6cbd-4eb3-8a0c-54fb99e8cd07"
CATALOG = replace(TARGET, namespace=())
ROOT = b"/v1/sun%20%26%20sky/namespaces"
NAMESPACE = ROOT + b"/A.B%1Fx%251F"
REPOSITORIES = b"/polaris" + NAMESPACE + b"/icechunk-repositories"


@pytest.mark.parametrize(
    "endpoint", [ORIGIN, "http://127.0.0.1:8181", "http://localhost/", "http://[::1]"]
)
def test_single_role_and_https_or_loopback_origin_are_supported(endpoint: str) -> None:
    validate_reader(endpoint, "catalog.reader-1")


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://other.invalid",
        "https://user:secret@service.invalid",
        "https://example.invalid/path",
        "https://example.invalid/?x=1",
        "https://example.invalid/#x",
        "https://example.invalid:65536",
        "https://example.invalid:bad",
        "https://",
        "https://no spaces",
        "",
    ],
)
def test_credentials_require_a_fixed_origin(endpoint: str) -> None:
    with pytest.raises(ValueError):
        validate_reader(endpoint, "reader")


@pytest.mark.parametrize("role", ["", "ALL", "all", "a,b", "a b", "a:admin", "a\n"])
def test_refuse_scopes_that_can_select_other_roles(role: str) -> None:
    with pytest.raises(ValueError):
        validate_reader(ORIGIN, role)


async def test_namespace_pages_use_one_role_and_keep_native_components_and_continuations() -> None:
    """Use the caller's page, the parent tuple and only the reader's credentials."""
    requests: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.method == "POST":
            return httpx.Response(200, json=TOKEN, headers={"Set-Cookie": "fromOauth=forbidden"})
        return httpx.Response(200, json={"namespaces": [], "next-page-token": "next+="})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(respond),
        auth=("client", "password"),
        cookies={"session": "private"},
        headers={"X-Iceberg-Access-Delegation": "vended-credentials"},
    ) as client:
        reader = PolarisReader(client, ORIGIN + "/", "reader", "secret&=", "metadata")
        assert await reader.listing(TARGET, "namespace", 3, None) == NativePage((), "next+=")

    oauth, listing = requests
    assert str(oauth.url) == ORIGIN + "/api/catalog/v1/oauth/tokens"
    assert parse_qs(oauth.content.decode()) == {
        "grant_type": ["client_credentials"],
        "client_id": ["reader"],
        "client_secret": ["secret&="],
        "scope": ["PRINCIPAL_ROLE:metadata"],
    }
    assert "Authorization" not in oauth.headers
    assert listing.method == "GET"
    assert listing.url.raw_path.split(b"?")[0] == b"/api/catalog/v1/sun%20%26%20sky/namespaces"
    assert dict(listing.url.params) == {"pageSize": "3", "pageToken": "", "parent": "A.B\x1fx%1F"}
    assert listing.headers["Authorization"] == "Bearer read-token"
    for request in requests:
        assert request.headers["Polaris-Realm"] == "HURON"
        assert request.headers["Accept-Encoding"] == "identity"
        assert "Cookie" not in request.headers
        assert "X-Iceberg-Access-Delegation" not in request.headers
        assert "Polaris-Icechunk-Repository-Access-Delegation" not in request.headers


@pytest.mark.parametrize(
    ("kind", "path", "document", "detail"),
    [
        (
            "namespace",
            NAMESPACE + b"%1F",
            {"namespace": ["A.B", "x%1F", "a %☃"], "properties": {"key": "private"}},
            NativeDetail("a %☃"),
        ),
        (
            "icechunk",
            REPOSITORIES + b"/",
            {
                "repository": {"name": "a %☃", "location": "s3://private/", "properties": {}},
                "storage-access-configs": [{"config": {"token": "private"}}],
            },
            NativeDetail("a %☃"),
        ),
        (
            "iceberg",
            NAMESPACE + b"/tables/",
            {
                "metadata": {
                    "table-uuid": TABLE,
                    "format-version": 2,
                    "current-schema-id": 3,
                    "last-updated-ms": 9007199254740993,
                    "current-snapshot-id": 9223372036854775807,
                    "properties": {"private": "do not disclose"},
                },
                "config": {"secret": "private"},
                "storage-credentials": [{"key": "private"}],
            },
            NativeDetail("a %☃", TABLE, 2, 3, "9007199254740993", "9223372036854775807"),
        ),
    ],
)
async def test_detail_uses_format_specific_paths_and_keeps_only_reviewed_fields(
    kind: str, path: bytes, document: dict[str, object], detail: NativeDetail
) -> None:
    requests: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json=TOKEN if request.method == "POST" else document)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        reader = PolarisReader(client, ORIGIN, "reader", "secret", "metadata")
        assert await reader.detail(TARGET, kind, "a %☃") == detail
    _, request = requests
    assert request.url.raw_path == b"/api/catalog" + path + b"a%20%25%E2%98%83"
    assert request.method == "GET"
    assert "X-Iceberg-Access-Delegation" not in request.headers
    assert "Polaris-Icechunk-Repository-Access-Delegation" not in request.headers


@pytest.mark.parametrize(
    ("kind", "path"),
    [("icechunk", REPOSITORIES), ("iceberg", NAMESPACE + b"/tables")],
)
async def test_native_pages_and_tokens_keep_reserved_characters(kind: str, path: bytes) -> None:
    entry = {"name": "a%&.#?+☃", "namespace": list(TARGET.namespace)}

    def respond(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json=TOKEN)
        assert request.url.raw_path.split(b"?")[0] == b"/api/catalog" + path
        assert dict(request.url.params) == {"pageSize": "100", "pageToken": "a+/=%26"}
        return httpx.Response(200, json={"identifiers": [entry], "next-page-token": None})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        reader = PolarisReader(client, ORIGIN, "reader", "secret", "metadata")
        assert await reader.listing(TARGET, kind, 100, "a+/=%26") == NativePage(("a%&.#?+☃",))


async def test_catalog_namespace_paths_have_no_parent_or_extra_separator() -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json=TOKEN)
        if request.url.params:
            assert "parent" not in request.url.params
            return httpx.Response(200, json={"namespaces": [["a.b"]]})
        assert request.url.raw_path == b"/api/catalog" + ROOT + b"/a.b"
        return httpx.Response(200, json={"namespace": ["a.b"]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        reader = PolarisReader(client, ORIGIN, "reader", "secret", "metadata")
        assert await reader.listing(CATALOG, "namespace", 1, None) == NativePage(("a.b",))
        assert await reader.detail(CATALOG, "namespace", "a.b") == NativeDetail("a.b")


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"namespaces": None},
        {"namespaces": [[]]},
        {"namespaces": [["sibling", "a"]]},
        {"namespaces": [["x"], ["x"]]},
        {"namespaces": [["x"], ["y"], ["z"]]},
        {"namespaces": [["\x1f"]]},
        {"namespaces": [["x" * 1025]]},
        {"namespaces": [], "next-page-token": 7},
        {"namespaces": [], "next-page-token": "previous"},
        {"namespaces": [], "next-page-token": "X" * 2049},
    ],
)
async def test_bad_namespace_pages_fail_instead_of_returning_a_partial_page(
    body: dict[str, object],
) -> None:
    async with _responding(httpx.Response(200, json=body)) as reader:
        with pytest.raises(Unavailable):
            await reader.listing(CATALOG, "namespace", 2, "previous")


async def test_objects_must_name_the_same_parent_even_when_dotted_names_match() -> None:
    child = {"namespace": ["A", "B", "x%1F"], "name": "child"}
    async with _responding(httpx.Response(200, json={"identifiers": [child]})) as reader:
        with pytest.raises(Unavailable):
            await reader.listing(TARGET, "iceberg", 1, None)


async def test_invalid_inputs_fail_before_authentication() -> None:
    def unexpected(request: httpx.Request) -> httpx.Response:
        pytest.fail("unexpected remote dispatch")

    async with httpx.AsyncClient(transport=httpx.MockTransport(unexpected)) as client:
        with pytest.raises(ValueError):
            PolarisReader(client, ORIGIN, "reader", "", "metadata")
        reader = PolarisReader(client, ORIGIN, "reader", "secret", "metadata")
        for limit, token in [(0, None), (101, None), (1, "x" * 2049), (1, "\n")]:
            with pytest.raises(Unavailable):
                await reader.listing(TARGET, "icechunk", limit, token)
        with pytest.raises(Unavailable):
            await reader.listing(CATALOG, "iceberg", 1, None)
        for name in [".", "..", "", "a\x1fb", "\ud800", "☃" * 342, "a/credentials", "x\\y"]:
            with pytest.raises(Unavailable):
                await reader.detail(TARGET, "icechunk", name)


@pytest.mark.parametrize("status", [403, 404])
async def test_only_detail_can_hide_a_missing_or_inaccessible_result(status: int) -> None:
    async with _responding(httpx.Response(status)) as reader:
        assert await reader.detail(TARGET, "icechunk", "child") is None
        with pytest.raises(Unavailable):
            await reader.listing(TARGET, "icechunk", 1, None)


@pytest.mark.parametrize(
    ("kind", "body"),
    [
        ("namespace", {"namespace": ["child"]}),
        ("icechunk", {"repository": {"name": "wrong"}}),
        ("icechunk", {"repository": {"name": "child", "location": 123}}),
        ("iceberg", {"metadata": None}),
        ("iceberg", {"metadata": {"table-uuid": TABLE, "format-version": True}}),
        ("iceberg", {"metadata": {"table-uuid": "not-a-uuid", "format-version": 2}}),
    ],
)
async def test_detail_requires_exact_identifiers_and_a_valid_format(
    kind: str, body: dict[str, object]
) -> None:
    async with _responding(httpx.Response(200, json=body)) as reader:
        with pytest.raises(Unavailable):
            await reader.detail(TARGET, kind, "child")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("current-schema-id", 2**31),
        ("current-schema-id", -1),
        ("current-snapshot-id", 2**63),
        ("current-snapshot-id", True),
        ("last-updated-ms", 1.2),
    ],
)
async def test_only_exact_iceberg_integers_are_accepted(field: str, value: object) -> None:
    metadata = {"format-version": 2, "table-uuid": TABLE, field: value}
    async with _responding(httpx.Response(200, json={"metadata": metadata})) as reader:
        with pytest.raises(Unavailable):
            await reader.detail(TARGET, "iceberg", "child")


async def test_a_new_iceberg_table_needs_no_snapshot() -> None:
    metadata = {"format-version": 1, "table-uuid": TABLE}
    async with _responding(httpx.Response(200, json={"metadata": metadata})) as reader:
        assert await reader.detail(TARGET, "iceberg", "child") == NativeDetail("child", TABLE, 1)


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(401, text="secret"),
        httpx.Response(500, text="secret"),
        httpx.Response(302, headers={"location": "https://other.invalid"}),
        httpx.Response(200, text="secret"),
        httpx.Response(200, json=["not", "an", "object"]),
        httpx.Response(200, content=b'{"namespaces":[],"namespaces":[]}'),
        httpx.Response(200, content=b'{"namespaces":[],"unrelated":NaN}'),
        httpx.Response(200, content=b'{"namespaces":[]}' + b" " * 1024**2),
        httpx.Response(200, content=b'{"namespaces":[]}', headers={"content-encoding": "none"}),
    ],
)
async def test_unexpected_responses_never_become_empty_results_or_disclose_the_service(
    response: httpx.Response,
) -> None:
    async with _responding(response) as reader:
        with pytest.raises(Unavailable) as failure:
            await reader.listing(CATALOG, "namespace", 1, None)
        assert failure.value.status == 503
        assert "secret" not in str(failure.value.problem())
        assert "invalid" not in str(failure.value.problem())


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(403),
        httpx.Response(200, json={**TOKEN, "expires_in": 0}),
        httpx.Response(200, json={**TOKEN, "access_token": "x\ninjected"}),
        httpx.Response(200, json={**TOKEN, "token_type": "other"}),
        httpx.Response(200, json={**TOKEN, "extra": "x" * 65536}),
    ],
)
async def test_bad_service_credentials_never_reach_the_catalog(response: httpx.Response) -> None:
    def oauth_only(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        return response

    async with httpx.AsyncClient(transport=httpx.MockTransport(oauth_only)) as client:
        reader = PolarisReader(client, ORIGIN, "reader", "secret", "metadata")
        with pytest.raises(Unavailable):
            await reader.detail(TARGET, "icechunk", "child")


async def test_network_timeouts_do_not_reveal_request_details() -> None:
    async def timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("private upstream endpoint")

    async with httpx.AsyncClient(transport=httpx.MockTransport(timeout)) as client:
        reader = PolarisReader(client, ORIGIN, "reader", "secret", "metadata")
        with pytest.raises(Unavailable) as failure:
            await reader.listing(CATALOG, "namespace", 2, None)
        assert "private" not in str(failure.value.problem())


async def test_one_token_for_concurrent_requests_and_no_replay_after_expiry() -> None:
    attempts: list[str] = []

    async def respond(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            attempts.append(request.headers["Polaris-Realm"])
            await asyncio.sleep(0)
            return httpx.Response(200, json={**TOKEN, "access_token": str(len(attempts))})
        assert request.headers["Authorization"] == f"Bearer {len(attempts)}"
        return httpx.Response(401 if request.url.path.endswith("/expired") else 404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        reader = PolarisReader(client, ORIGIN, "reader", "secret", "metadata")
        await asyncio.gather(*(reader.detail(TARGET, "iceberg", name) for name in ("x", "y")))
        with pytest.raises(Unavailable):
            await reader.detail(TARGET, "iceberg", "expired")
        await reader.detail(TARGET, "iceberg", "x")
        await reader.detail(replace(TARGET, realm="OTHER"), "iceberg", "x")
    assert attempts == ["HURON", "HURON", "OTHER"]


async def test_catalog_post_keeps_the_origin_and_does_not_follow_redirects() -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/tokens"):
            return httpx.Response(200, json=TOKEN)
        assert request.method == "POST"
        assert request.content == b'{"namespace":["new"]}'
        assert str(request.url) == ORIGIN + "/api/catalog/v1/demo/namespaces"
        return httpx.Response(307, headers={"location": "https://other.invalid/"})

    transport = httpx.MockTransport(respond)
    async with httpx.AsyncClient(transport=transport, follow_redirects=True) as client:
        session = PolarisSession(client, ORIGIN, "worker", "secret", "provision")
        for path in ["https://other.invalid", "/v1/../../other"]:
            with pytest.raises(ValueError):
                await session.request("HURON", path)
        result = await session.request("HURON", "/v1/demo/namespaces", body={"namespace": ["new"]})
        assert result == (307, {})


@asynccontextmanager
async def _responding(response: httpx.Response) -> AsyncIterator[PolarisReader]:
    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "service.invalid"
        return httpx.Response(200, json=TOKEN) if request.method == "POST" else response

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        yield PolarisReader(client, ORIGIN, "reader", "secret", "metadata")
