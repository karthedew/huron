"""Run restricted hierarchy writes against the isolated companion services."""

import os
import secrets
import subprocess
import sys
from collections.abc import Iterator
from uuid import UUID

import httpx
import pytest

from huron.applications.polaris.provision import PolarisProvisioner
from huron.core.lake.provision import ProvisionWorker
from huron.core.metastore.postgres import PostgresStore
from tests.support.api import Service, service
from tests.support.polaris import (
    MANAGEMENT,
    PolarisLogin,
    PolarisStack,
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

NAMESPACES = "/api/catalog/v1/ice/namespaces"
REPOSITORIES = "/api/catalog/polaris/v1/ice/namespaces/science/icechunk-repositories"
LOCATION = "file:///home/polaris/ice/science"
DELEGATE = {"Polaris-Icechunk-Repository-Access-Delegation": "vended-credentials"}
CATALOG = "/api/v1/catalogs/ice"
PARENT = CATALOG + "/namespaces/wind"
REQUESTS = PARENT + "/provision"


@pytest.fixture(scope="module")
def hierarchy() -> Iterator[tuple[PolarisStack, PolarisLogin]]:
    """Grant create and inspect privileges in only one subtree."""
    with polaris_stack(vending_failure=True) as stack:
        with stack.client() as root:
            create_native_catalog(root, "ice")
            for name in ("science", "outside"):
                root.post(
                    NAMESPACES, json={"namespace": [name], "properties": {}}
                ).raise_for_status()
            worker = create_principal(root, "controller")
            grant_native_access(
                root,
                worker,
                "ice",
                [
                    {"type": "namespace", "namespace": ["science"], "privilege": privilege}
                    for privilege in (
                        "NAMESPACE_CREATE",
                        "NAMESPACE_READ_PROPERTIES",
                        "TABLE_CREATE",
                        "TABLE_READ_PROPERTIES",
                    )
                ],
            )
        yield stack, worker


def test_provisioner_cannot_delegate_or_create_in_another_subtree(
    hierarchy: tuple[PolarisStack, PolarisLogin],
) -> None:
    """Try data access with the exact role that the worker uses."""
    stack, worker = hierarchy
    with stack.client(worker) as client:
        body = {"name": "existing", "location": LOCATION + "/existing", "properties": {}}
        client.post(REPOSITORIES, json=body).raise_for_status()
        path = REPOSITORIES + "/existing"
        assert client.get(path).status_code == 200
        assert client.delete(path).status_code == 403
        for mode in ("read", "read-write"):
            params = {"access-mode": mode}
            assert client.get(path, headers=DELEGATE, params=params).status_code == 403
            assert client.get(path + "/credentials", params=params).status_code == 403
        body = {"name": "delegated", "location": LOCATION + "/delegated", "properties": {}}
        assert client.post(REPOSITORIES, json=body, headers=DELEGATE).status_code == 403
        assert client.get(REPOSITORIES + "/delegated").status_code == 404
        other = {"namespace": ["outside", "denied"], "properties": {}}
        assert client.post(NAMESPACES, json=other).status_code == 403
        assert client.get(NAMESPACES + "/outside").status_code == 403
        grants = f"{MANAGEMENT}/catalogs/ice/catalog-roles/controller/grants"
        request = {"grant": {"type": "catalog", "privilege": "TABLE_WRITE_DATA"}}
        assert client.put(grants, json=request).status_code == 403


def test_delegated_create_can_fail_after_polaris_saves_the_registration(
    hierarchy: tuple[PolarisStack, PolarisLogin],
) -> None:
    """Reproduce a post-registration error in a separate test catalog without cloud access."""
    stack, _ = hierarchy
    base = "s3://fixture-test/vending"
    catalog = {
        "name": "vending",
        "type": "INTERNAL",
        "properties": {"default-base-location": base},
        "storageConfigInfo": {
            "storageType": "S3",
            "allowedLocations": [base],
            "region": "us-east-1",
            "roleArn": "arn:aws:iam::000000000000:role/test",
            "endpoint": "http://127.0.0.1:1",
            "pathStyleAccess": True,
            "stsUnavailable": True,
            "kmsUnavailable": True,
        },
    }
    with stack.client() as root:
        root.post(MANAGEMENT + "/catalogs", json={"catalog": catalog}).raise_for_status()
        root.post(
            "/api/catalog/v1/vending/namespaces", json={"namespace": ["science"], "properties": {}}
        ).raise_for_status()
        vendor = create_principal(root, "vendor")
        grant_native_access(
            root,
            vendor,
            "vending",
            [
                {"type": "namespace", "namespace": ["science"], "privilege": privilege}
                for privilege in (
                    "TABLE_CREATE",
                    "TABLE_READ_PROPERTIES",
                    "TABLE_WRITE_DATA",
                    "TABLE_READ_DATA",
                )
            ],
        )
        path = "/api/catalog/polaris/v1/vending/namespaces/science/icechunk-repositories"
        properties = {"huron-request-id": secrets.token_hex(20)}
        body = {
            "name": "observations",
            "location": base + "/science/observations",
            "properties": properties,
        }
        with stack.client(vendor) as client:
            failed = client.post(path, headers=DELEGATE, json=body)
            assert failed.status_code == 400
            assert "no credentials are available" in failed.json()["error"]["message"]
            found = client.get(path + "/observations").raise_for_status().json()
            assert found["repository"]["properties"] == properties
            assert not found.get("storage-access-configs")
        listed = root.get(path).raise_for_status().json()["identifiers"]
        assert listed == [{"namespace": ["science"], "name": "observations"}]


async def test_lost_registration_receipt_is_reconciled_after_restart_without_replay(
    hierarchy: tuple[PolarisStack, PolarisLogin],
) -> None:
    """Recover one lost registration and reject accidental adoption after relinking."""
    stack, login = hierarchy
    store = PostgresStore(stack.dsn("huron_runtime"))
    await store.connect()
    events: list[str] = []
    lost = 0
    endpoint = stack.endpoint

    async def interrupt(response: httpx.Response) -> None:
        nonlocal lost
        request = response.request
        if not request.url.path.startswith(REPOSITORIES):
            return
        events.append(request.method)
        if request.method == "POST":
            assert response.status_code == 200
            lost = 2
        if lost:
            lost -= 1
            await response.aclose()
            raise httpx.ReadTimeout("response lost", request=request)

    def worker(service_api: Service, http: httpx.AsyncClient, tag: str) -> ProvisionWorker:
        adapter = PolarisProvisioner(
            http,
            endpoint,
            login.client_id,
            login.client_secret,
            login.role,
            parent,
            tag.strip('"'),
            "icechunk",
            "temperature",
            LOCATION + "/temperature",
        )
        return ProvisionWorker(service_api.runtime.store, service_api.clock, True, adapter)

    async with service(store=store, polaris_enabled=True, polaris_provisioning_enabled=True) as api:
        headers = await api.headers("alice")
        parent, tag = await _bind(api, headers)
        namespace = await _request(api, headers, tag, "namespace", "child")
        _namespace_worker(stack, login, parent, tag, namespace, enabled=False)
        await _state(api, headers, namespace, "pending", "unknown")
        _namespace_worker(stack, login, parent, tag, namespace, enabled=True)
        await _state(api, headers, namespace, "applied", "matched")
        repository = await _request(api, headers, tag, "icechunk", "temperature")
        async with httpx.AsyncClient(
            trust_env=False, event_hooks={"response": [interrupt]}
        ) as http:
            await worker(api, http, tag).run(repository)
            await _state(api, headers, repository, "blocked", "unknown")
            assert events.count("POST") == 1 and lost == 0

    with stack.client() as root:
        ns = root.get(NAMESPACES + "/science%1Fchild").raise_for_status().json()
        assert ns["properties"]["huron-request-id"]
        path = REPOSITORIES + "/temperature"
        saved = root.get(path).raise_for_status().json()
        assert saved["repository"]["properties"]["huron-request-id"]

    await store.connect()
    async with service(store=store, polaris_enabled=True, polaris_provisioning_enabled=True) as api:
        headers = await api.headers("alice")
        tagged = {**headers, "If-Match": tag}
        retry = await api.client.post(f"{REQUESTS}/{repository}/retry", headers=tagged)
        assert retry.status_code == 202
        assert retry.json()["state"] == "dispatched"
        async with httpx.AsyncClient(
            trust_env=False, event_hooks={"response": [interrupt]}
        ) as http:
            await worker(api, http, tag).run(repository)
            await _state(api, headers, repository, "applied", "matched")
            assert events.count("POST") == 1
            # A new binding has no claim on the earlier registration, even with
            # the same name, location and original namespace identity.
            url = PARENT + "/binding"
            current = await api.client.get(url, headers=headers)
            removed = await api.client.delete(url, headers=tagged)
            unlinked = {**headers, "If-Match": removed.raise_for_status().headers["etag"]}
            restored = await api.client.put(url, headers=unlinked, json=current.json()["target"])
            tag = restored.raise_for_status().headers["etag"]
            fresh = await _request(api, headers, tag, "icechunk", "temperature")
            await worker(api, http, tag).run(fresh)
            await _state(api, headers, fresh, "blocked", "conflict")
            assert events.count("POST") == 1
    with stack.client() as root:
        assert root.get(NAMESPACES + "/science%1Fchild").raise_for_status().json() == ns
        assert root.get(path).raise_for_status().json() == saved


def _namespace_worker(
    stack: PolarisStack, login: PolarisLogin, parent: UUID, tag: str, uid: UUID, *, enabled: bool
) -> None:
    process = subprocess.run(
        [sys.executable, "-B", "-m", "huron.applications.polaris.worker"],
        env={
            "HURON_POLARIS_ENABLED": "1",
            "HURON_POLARIS_PROVISIONING_ENABLED": "1" if enabled else "0",
            "HURON_DATABASE_URL": stack.dsn("huron_runtime"),
            "HURON_PROVISION_REQUEST_ID": str(uid),
            "HURON_PROVISION_NAMESPACE_ID": str(parent),
            "HURON_PROVISION_FINGERPRINT": tag.strip('"'),
            "HURON_PROVISION_ENDPOINT": stack.endpoint,
            "HURON_PROVISION_CLIENT_ID": login.client_id,
            "HURON_PROVISION_CLIENT_SECRET": login.client_secret,
            "HURON_PROVISION_ROLE": login.role,
            "HURON_PROVISION_KIND": "namespace",
            "HURON_PROVISION_NAME": "child",
        },
        capture_output=True,
        timeout=30,
        check=True,
    )
    assert not process.stdout and not process.stderr


async def _state(
    api: Service, headers: dict[str, str], uid: UUID, expected: str, observed: str
) -> None:
    result = await api.client.get(f"{REQUESTS}/{uid}", headers=headers)
    assert result.raise_for_status().json()["state"] == expected
    assert result.json()["observed"] == observed
    assert "file:" not in result.text and "huron-request-id" not in result.text


async def _request(api: Service, headers: dict[str, str], tag: str, kind: str, name: str) -> UUID:
    result = await api.client.post(
        REQUESTS, headers={**headers, "If-Match": tag}, json={"kind": kind, "name": name}
    )
    assert result.status_code == 202
    assert result.json()["state"] == "pending"
    return UUID(result.json()["id"])


async def _bind(api: Service, headers: dict[str, str]) -> tuple[UUID, str]:
    orgs = "/api/v1/organizations"
    for path, body in (
        (orgs, {"name": "sky"}),
        (orgs + "/sky/catalogs", {"name": "ice", "backend": "polaris"}),
        (CATALOG + "/namespaces", {"name": "wind", "backend": "polaris"}),
    ):
        (await api.client.post(path, headers=headers, json=body)).raise_for_status()
    for path, target in ((CATALOG, []), (PARENT, ["science"])):
        url = path + "/binding"
        before = await api.client.get(url, headers=headers)
        tagged = {**headers, "If-Match": before.raise_for_status().headers["etag"]}
        values = {
            "deployment": "fixture",
            "catalog": "ice",
            "realm": "HURON",
            "namespace": target,
            "identity": secrets.token_hex(16),
        }
        linked = await api.client.put(url, headers=tagged, json=values)
        linked.raise_for_status()
    return UUID(linked.json()["namespace_id"]), linked.headers["etag"]
