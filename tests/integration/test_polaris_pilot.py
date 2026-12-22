"""Real Keycloak login and read-only Polaris discovery through the API, CLI and browser."""

import json
import os
from uuid import uuid4

import httpx
import pytest

from huron.applications.cli.errors import ExitCode
from tests.support.polaris import (
    PolarisLogin,
    PolarisStack,
    create_native_catalog,
    create_principal,
    grant_native_access,
    polaris_stack,
)
from tests.support.polaris_pilot import Pilot, company

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.environ.get("HURON_TEST_POLARIS_PILOT") != "1",
        reason="enable HURON_TEST_POLARIS_PILOT with Keycloak, the companion and built web",
    ),
]

CATALOG = "catalogs/sky"
NAMESPACE = f"{CATALOG}/namespaces/wind"
NATIVE = f"{CATALOG}/native?path=wind&kind="
FORMATS = ("icechunk", "iceberg")


def test_company_roles_control_native_discovery_across_restart_and_outage() -> None:
    """Preserve local authorization, identity and bindings while a reader is unavailable."""
    with polaris_stack() as stack, company(stack) as pilot:
        reader, table = _register(stack)
        with pilot.api(), pilot.account("admin") as admin:
            profile = _link(admin, stack.endpoint, reader, table)
            tag = admin.get(f"{NAMESPACE}/binding").raise_for_status().headers["etag"]

        with pilot.api(profile, reader.client_secret), pilot.web():
            with pilot.account("admin") as admin:
                _check_discovery(pilot, admin)
                _check_suspension(admin, stack, tag)
            with pilot.account("reader") as member:
                assert member.get(f"{NAMESPACE}/binding").status_code == 403
                _check_discovery(pilot, member)
            with pilot.account("neutral") as outsider:
                assert outsider.get(CATALOG).status_code == 404
                assert outsider.get(f"{CATALOG}/native?kind=namespace").status_code == 404
                pilot.cli("get", "native", "sky", "--kind", "namespace", expect=ExitCode.NOT_FOUND)
                for kind in FORMATS:
                    assert outsider.get(NATIVE + kind).status_code == 404
                    pilot.cli(
                        "get",
                        "native",
                        "sky",
                        "--namespace",
                        "wind",
                        "--kind",
                        kind,
                        expect=ExitCode.NOT_FOUND,
                    )

            for name in ("admin", "reader", "neutral"):
                pilot.browse(name)


def _check_discovery(pilot: Pilot, client: httpx.Client) -> None:
    root = client.get(f"{CATALOG}/native?kind=namespace").raise_for_status().json()
    assert root == {"items": [{"name": "science"}], "next_cursor": None}
    command = ("get", "native", "sky", "--kind", "namespace")
    assert json.loads(pilot.cli(*command)) == root["items"]
    assert json.loads(pilot.cli(*command, "--name", "science"))["name"] == "science"
    for kind in FORMATS:
        name = f"{kind}-data"
        page = client.get(NATIVE + kind).raise_for_status().json()
        assert page == {"items": [{"name": name}], "next_cursor": None}
        args = ("get", "native", "sky", "--namespace", "wind", "--kind", kind)
        assert json.loads(pilot.cli(*args)) == page["items"]
        assert json.loads(pilot.cli(*args, "--name", name))["name"] == name


def _check_suspension(admin: httpx.Client, stack: PolarisStack, tag: str) -> None:
    hierarchy = admin.get(f"{CATALOG}/hierarchy?path=wind").raise_for_status().json()
    assert hierarchy["linked"] and hierarchy["native_enabled"]
    assert hierarchy["can_provision"] and not hierarchy["provision_enabled"]
    request = admin.post(
        f"{NAMESPACE}/provision",
        headers={"If-Match": tag},
        json={"kind": "namespace", "name": "unapproved"},
    )
    assert request.status_code == 409
    assert admin.get(f"{NAMESPACE}/provision").raise_for_status().json()["items"] == []
    # Keep the same published port throughout the interruption.
    stack.compose("pause", "polaris")
    try:
        assert admin.get(NATIVE + "icechunk").status_code == 503
        assert admin.get(CATALOG).raise_for_status().json()["name"] == "sky"
        assert admin.get(f"{NAMESPACE}/binding").raise_for_status().headers["etag"] == tag
    finally:
        stack.compose("unpause", "polaris")
    assert admin.get(NATIVE + "icechunk").raise_for_status().json()["items"] == [
        {"name": "icechunk-data"}
    ]


def _register(stack: PolarisStack) -> tuple[PolarisLogin, str]:
    base = "/api/catalog/v1/sky/namespaces"
    tables = f"{base}/science/tables"
    repos = "/api/catalog/polaris/v1/sky/namespaces/science/icechunk-repositories"
    field = {"id": 1, "name": "sample", "type": "long", "required": True}
    schema = {"type": "struct", "schema-id": 0, "fields": [field]}
    namespace = {"namespace": ["science"]}
    with stack.client() as root:
        create_native_catalog(root, "sky")
        root.post(base, json={**namespace, "properties": {}}).raise_for_status()
        root.post(
            base, json={"namespace": ["private-sibling"], "properties": {}}
        ).raise_for_status()
        for suffix in ("data", "hidden"):
            root.post(
                tables, json={"name": f"iceberg-{suffix}", "schema": schema}
            ).raise_for_status()
            cube = {
                "name": f"icechunk-{suffix}",
                "location": f"file:///home/polaris/sky/science/icechunk-{suffix}",
            }
            root.post(repos, json={**cube, "properties": {}}).raise_for_status()
        reader = create_principal(root, "pilot-reader")
        detail = {"type": "table", **namespace, "privilege": "TABLE_READ_PROPERTIES"}
        grant_native_access(
            root,
            reader,
            "sky",
            [
                {"type": "catalog", "privilege": "NAMESPACE_LIST"},
                {"type": "namespace", **namespace, "privilege": "TABLE_LIST"},
                {"type": "namespace", **namespace, "privilege": "NAMESPACE_READ_PROPERTIES"},
                {**detail, "tableName": "iceberg-data"},
                {**detail, "tableName": "icechunk-data"},
            ],
        )
        table = root.get(f"{tables}/iceberg-data").raise_for_status().json()
        return reader, table["metadata"]["table-uuid"]


def _link(
    admin: httpx.Client, endpoint: str, reader: PolarisLogin, table: str
) -> dict[str, object]:
    catalog = admin.post(
        "organizations/constellation-insights/catalogs", json={"name": "sky", "backend": "polaris"}
    ).raise_for_status()
    namespace = admin.post(
        f"{CATALOG}/namespaces", json={"name": "wind", "backend": "polaris"}
    ).raise_for_status()
    root = {"deployment": "trial", "realm": "HURON", "catalog": "sky", "identity": str(uuid4())}
    child = {"namespace": ["science"], "identity": str(uuid4())}
    for scope, target in [(CATALOG, {**root, "namespace": []}), (NAMESPACE, {**root, **child})]:
        path = f"{scope}/binding"
        tag = admin.get(path).raise_for_status().headers["etag"]
        admin.put(path, headers={"If-Match": tag}, json=target).raise_for_status()
    return {
        **root,
        "catalog_id": catalog.json()["id"],
        "endpoint": endpoint,
        "role": reader.role,
        "client_id": reader.client_id,
        "client_secret_env": "HURON_POLARIS_READER_TRIAL",
        "namespaces": [
            {
                **child,
                "namespace_id": namespace.json()["id"],
                "icechunk": ["icechunk-data"],
                "iceberg": {"iceberg-data": table},
            }
        ],
    }
