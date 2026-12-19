"""Exercise Polaris metadata grants with both formats in one isolated realm."""

import os
import uuid
from collections.abc import Iterator
from dataclasses import replace

import httpx
import pytest

from huron.core.metastore.postgres import PostgresStore
from tests.support.api import USERS, Service, service
from tests.support.polaris import (
    MANAGEMENT,
    PolarisLogin,
    PolarisStack,
    assign_principal_role,
    create_native_catalog,
    create_principal,
    grant_native_access,
    polaris_stack,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.environ.get("HURON_TEST_POLARIS") != "1",
        reason="set HURON_TEST_POLARIS=1 with the pinned companion images",
    ),
]
CATALOGS = {"sky": "erin", "sea": "dave"}
FORMATS = ("icechunk", "iceberg")
CHILD = ("science", "archive")
NAMESPACE = {"type": "namespace", "namespace": ["science"]}
DETAIL = {"type": "table", "namespace": ["science"], "privilege": "TABLE_READ_PROPERTIES"}


@pytest.fixture(scope="module")
def native() -> Iterator[tuple[PolarisStack, dict[str, PolarisLogin]]]:
    """Install two independent catalog readers with no privilege on each other's objects."""
    with polaris_stack() as stack:
        readers = {}
        with stack.client() as root:
            for catalog in CATALOGS:
                _register(root, catalog)
                login = create_principal(root, f"metadata-{catalog}")
                grant_native_access(
                    root,
                    login,
                    catalog,
                    [
                        {"type": "catalog", "privilege": "NAMESPACE_LIST"},
                        {**NAMESPACE, "privilege": "TABLE_LIST"},
                        {**NAMESPACE, "privilege": "NAMESPACE_READ_PROPERTIES"},
                        {**DETAIL, "tableName": "icechunk-data"},
                        {**DETAIL, "tableName": "iceberg-data"},
                        {**DETAIL, "tableName": "icechunk-repeat"},
                        {**DETAIL, "tableName": "iceberg-repeat"},
                    ],
                )
                detail = replace(login, role=f"archive-{catalog}")
                assign_principal_role(root, login.role, detail.role)
                grant_native_access(
                    root,
                    detail,
                    catalog,
                    [
                        {
                            "type": "namespace",
                            "namespace": CHILD,
                            "privilege": "NAMESPACE_READ_PROPERTIES",
                        }
                    ],
                )
                readers[catalog] = login
        yield stack, readers


@pytest.mark.parametrize(("catalog", "other"), [("sky", "sea"), ("sea", "sky")])
def test_metadata_grants_allow_only_registered_objects_and_never_delegate(
    native: tuple[PolarisStack, dict[str, PolarisLogin]], catalog: str, other: str
) -> None:
    """Compare native listings, object reads and denied operations as the same principal."""
    stack, readers = native
    with stack.client(readers[catalog]) as client:
        ns = f"/api/catalog/v1/{catalog}/namespaces"
        namespaces = client.get(ns).raise_for_status().json()["namespaces"]
        assert sorted(namespaces) == [["private"], ["science"]]
        assert client.get(ns + "/science").status_code == 200
        assert client.get(ns + "/private").status_code == 403
        assert client.post(ns, json={"namespace": ["new"], "properties": {}}).status_code == 403
        grants = f"{MANAGEMENT}/catalogs/{catalog}/catalog-roles/metadata-{catalog}/grants"
        grant = {"grant": {**NAMESPACE, "privilege": "TABLE_READ_DATA"}}
        assert client.put(grants, json=grant).status_code == 403
        for kind in FORMATS:
            path = _listing(kind, catalog)
            name = f"{kind}-data"
            # Polaris lists the sibling even when its detail grant is absent.
            listed = client.get(path).raise_for_status().json()
            assert {item["name"] for item in listed["identifiers"]} == {
                name,
                f"{kind}-hidden",
                f"{kind}-repeat",
            }
            assert client.get(path + f"/{kind}-hidden").status_code == 403
            for denied in (_listing(kind, other), _listing(kind, catalog, "private")):
                assert client.get(denied).status_code == 403
                assert client.get(denied + "/" + name).status_code == 403
            item = path + "/" + name
            detail = client.get(item).raise_for_status().json()
            if kind == "icechunk":
                assert detail["repository"]["name"] == name
                assert not detail["storage-access-configs"]
            else:
                assert detail["metadata"]["table-uuid"]
                assert not detail.get("storage-credentials")
            _deny_delegation(client, kind, item)
            body = _registration(kind, catalog, "science", "new")
            assert client.post(path, json=body).status_code == 403
            assert client.delete(item).status_code == 403


async def test_huron_hides_unapproved_names_and_replacements_before_paging(
    native: tuple[PolarisStack, dict[str, PolarisLogin]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Exercise Huron and Polaris as separate services with one reader in each organization."""
    stack, readers = native
    store = PostgresStore(stack.dsn("huron_runtime"))
    await store.connect()
    profiles = []
    async with service(store=store, polaris_enabled=True) as api:
        for catalog, login in readers.items():
            secret = f"HURON_POLARIS_READER_{catalog.upper()}"
            monkeypatch.setenv(secret, login.client_secret)
            with stack.client(login) as client:
                tables = {
                    name: client.get(_listing("iceberg", catalog) + "/" + name)
                    .raise_for_status()
                    .json()["metadata"]["table-uuid"]
                    for name in ("iceberg-data", "iceberg-repeat")
                }
            profile = await _link(api, catalog, tables)
            profiles.append(
                {
                    **profile,
                    "endpoint": stack.endpoint,
                    "client_id": login.client_id,
                    "client_secret_env": secret,
                    "role": login.role,
                }
            )
    await store.connect()
    async with service(store=store, polaris_enabled=True, polaris_readers=profiles) as api:
        for catalog, reader in CATALOGS.items():
            headers = await api.headers(reader)
            base = f"/api/v1/catalogs/{catalog}/native"
            namespaces = await api.client.get(base + "?kind=namespace", headers=headers)
            assert namespaces.raise_for_status().json() == {
                "items": [{"name": "science"}],
                "next_cursor": None,
            }
            await _check_nested(api.client, headers, stack, readers[catalog], catalog)
            other = await api.headers("dave" if reader == "erin" else "erin")
            assert (
                await api.client.get(base + "?kind=namespace", headers=other)
            ).status_code == 404
            for kind in FORMATS:
                await _read_pages(api.client, headers, base, kind)
                with stack.client() as root:
                    _replace(root, kind, catalog)
                with stack.client(readers[catalog]) as client:
                    target = _listing(kind, catalog) + f"/{kind}-repeat"
                    assert client.get(target).status_code == 403
                query = f"?kind={kind}&path=wind"
                path = base + "/detail" + query + f"&name={kind}-repeat"
                assert (await api.client.get(path, headers=headers)).status_code == 404
                visible = await api.client.get(base + query + "&limit=1", headers=headers)
                assert visible.raise_for_status().json() == {
                    "items": [{"name": f"{kind}-data"}],
                    "next_cursor": None,
                }


async def _check_nested(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    stack: PolarisStack,
    login: PolarisLogin,
    catalog: str,
) -> None:
    base = f"/api/v1/catalogs/{catalog}/native"
    listing = base + "?kind=namespace&path=wind"
    detail = base + "/detail?kind=namespace&path=wind&name=archive"
    entries = await client.get(listing, headers=headers)
    assert entries.raise_for_status().json() == {
        "items": [{"name": "archive"}],
        "next_cursor": None,
    }
    found = await client.get(detail, headers=headers)
    assert found.raise_for_status().json() == {"name": "archive"}
    namespaces = f"/api/catalog/v1/{catalog}/namespaces"
    child = namespaces + "/science%1Farchive"
    scoped = replace(login, role=f"archive-{catalog}")
    with stack.client(scoped) as reader:
        assert reader.get(namespaces + "/science").status_code == 403
        assert reader.get(child).status_code == 200
    with stack.client() as root:
        root.delete(child).raise_for_status()
        root.post(namespaces, json={"namespace": CHILD, "properties": {}}).raise_for_status()
    with stack.client(login) as reader:
        # Its parent's grant also permits reading this replacement.
        assert reader.get(child).status_code == 200
    with stack.client(scoped) as reader:
        assert reader.get(child).status_code == 403
    assert (await client.get(detail, headers=headers)).status_code == 404
    current = await client.get(listing, headers=headers)
    assert current.raise_for_status().json() == {"items": [], "next_cursor": None}


async def _read_pages(
    client: httpx.AsyncClient, headers: dict[str, str], base: str, kind: str
) -> None:
    query = f"?kind={kind}&path=wind"
    listing = base + query + "&limit=1"
    detail = base + "/detail" + query + "&name="
    hidden = await client.get(detail + kind + "-hidden", headers=headers)
    assert hidden.status_code == 404
    first = await client.get(listing, headers=headers)
    page = first.raise_for_status().json()
    assert page["items"] == [{"name": f"{kind}-data"}]
    assert page["next_cursor"] and "hidden" not in first.text
    next_url = listing + "&cursor=" + page["next_cursor"]
    second = await client.get(next_url, headers=headers)
    assert second.raise_for_status().json() == {
        "items": [{"name": f"{kind}-repeat"}],
        "next_cursor": None,
    }
    record = await client.get(detail + kind + "-repeat", headers=headers)
    assert record.raise_for_status().json()["name"] == f"{kind}-repeat"
    assert "no-store" in record.headers["cache-control"]
    if kind == "icechunk":
        assert record.json() == {"name": "icechunk-repeat"}
    else:
        assert record.json()["format_version"] == 2
        assert record.json()["table_uuid"]
        assert "file:" not in record.text and "properties" not in record.text


async def _link(api: Service, catalog: str, tables: dict[str, str]) -> dict[str, object]:
    admin = await api.headers("alice")
    client = api.client
    org = f"{catalog}-lab"
    orgs = "/api/v1/organizations"
    (await client.post(orgs, headers=admin, json={"name": org})).raise_for_status()
    cat = await client.post(
        f"{orgs}/{org}/catalogs", headers=admin, json={"name": catalog, "backend": "polaris"}
    )
    base = f"/api/v1/catalogs/{catalog}"
    group = {"ldap_groups": USERS[CATALOGS[catalog]]}
    (await client.put(base + "/grants/reader", headers=admin, json=group)).raise_for_status()
    ns = await client.post(
        base + "/namespaces", headers=admin, json={"name": "wind", "backend": "polaris"}
    )
    sub = await client.post(
        base + "/namespaces",
        headers=admin,
        json={"parent": "wind", "name": "past", "backend": "polaris"},
    )
    nested = {"namespace": list(CHILD), "identity": str(uuid.uuid4())}
    target = {"deployment": "fixture", "realm": "HURON", "catalog": catalog}
    root = {**target, "identity": str(uuid.uuid4())}
    child = {"namespace": ["science"], "identity": str(uuid.uuid4())}
    for path, native in (
        (base, {**root, "namespace": []}),
        (base + "/namespaces/wind", {**target, **child}),
        (base + "/namespaces/wind.past", {**target, **nested}),
    ):
        binding = path + "/binding"
        previous = await client.get(binding, headers=admin)
        tagged = {**admin, "If-Match": previous.raise_for_status().headers["etag"]}
        (await client.put(binding, headers=tagged, json=native)).raise_for_status()
    return {
        **root,
        "catalog_id": cat.raise_for_status().json()["id"],
        "namespaces": [
            {
                **child,
                "namespace_id": ns.raise_for_status().json()["id"],
                "icechunk": ["icechunk-data", "icechunk-repeat"],
                "iceberg": tables,
            },
            {
                **nested,
                "namespace_id": sub.raise_for_status().json()["id"],
                "detail_role": f"archive-{catalog}",
            },
        ],
    }


def _replace(root: httpx.Client, kind: str, catalog: str) -> None:
    listing = _listing(kind, catalog)
    registration = _registration(kind, catalog, "science", "repeat")
    path = listing + f"/{kind}-repeat"
    before = root.get(path).raise_for_status().json()
    root.delete(path).raise_for_status()
    root.post(listing, json=registration).raise_for_status()
    after = root.get(path).raise_for_status().json()
    if kind == "icechunk":
        assert before == after
    else:
        assert before["metadata"]["table-uuid"] != after["metadata"]["table-uuid"]


def _deny_delegation(client: httpx.Client, kind: str, item: str) -> None:
    if kind == "icechunk":
        header = "Polaris-Icechunk-Repository-Access-Delegation"
        options = ["?access-mode=read", "?access-mode=read-write"]
    else:
        header = "X-Iceberg-Access-Delegation"
        options = [""]
    for query in options:
        request = client.get(item + query, headers={header: "vended-credentials"})
        assert request.status_code == 403
        assert client.get(item + "/credentials" + query).status_code == 403


def _listing(kind: str, catalog: str, namespace: str = "science") -> str:
    if kind == "icechunk":
        return f"/api/catalog/polaris/v1/{catalog}/namespaces/{namespace}/icechunk-repositories"
    return f"/api/catalog/v1/{catalog}/namespaces/{namespace}/tables"


def _register(root: httpx.Client, catalog: str) -> None:
    create_native_catalog(root, catalog)
    for ns in ("science", "private"):
        root.post(
            f"/api/catalog/v1/{catalog}/namespaces", json={"namespace": [ns], "properties": {}}
        ).raise_for_status()
        for kind in FORMATS:
            for suffix in ("data", "hidden", "repeat") if ns == "science" else ("data",):
                body = _registration(kind, catalog, ns, suffix)
                root.post(_listing(kind, catalog, ns), json=body).raise_for_status()
    root.post(
        f"/api/catalog/v1/{catalog}/namespaces",
        json={"namespace": CHILD, "properties": {}},
    ).raise_for_status()


def _registration(kind: str, catalog: str, ns: str, suffix: str) -> dict[str, object]:
    name = f"{kind}-{suffix}"
    if kind == "icechunk":
        return {
            "name": name,
            "location": f"file:///home/polaris/{catalog}/{ns}/{name}",
            "properties": {"purpose": "fixture only"},
        }
    field = {"id": 1, "name": "observation", "type": "long", "required": True}
    return {"name": name, "schema": {"type": "struct", "schema-id": 0, "fields": [field]}}
