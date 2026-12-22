"""Manage Polaris links, native children and local descriptions from the CLI."""

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from tests.support.cli import Cli
from tests.support.volume import profile

CAT = "weather"
NS = "wind"
TARGET = {"deployment": "lab", "realm": "HURON", "catalog": "forecasts"}
META = {"title": "Run 7", "description": "Solar wind run seven"}
JSON = ("-o", "json")


@pytest.fixture
def linked(tmp_path: Path, request: pytest.FixtureRequest) -> Iterator[Cli]:
    """An administrator with a linked catalog and namespace."""
    cli = Cli(tmp_path, polaris_enabled=True, **getattr(request, "param", {}))
    try:
        cli.login_as("alice")
        cli.ok("create", "org", "lab")
        cli.ok("create", "catalog", CAT, "--org", "lab", "--backend", "polaris")
        cli.ok("create", "namespace", f"{CAT}.{NS}", "--backend", "polaris", "--allow-collections")
        for args, parts, identity in [
            ((), [], "catalog"),
            (("--namespace", NS), ["wind.test"], "wind"),
        ]:
            tag = _read(cli, "get", "binding", CAT, *args)["etag"]
            file = _file(cli, dict(TARGET, namespace=parts, identity=identity))
            current = _read(cli, "set", "binding", CAT, *args, "--file", file, "--etag", tag)
            assert current["revision"] == 1 and current["etag"] != tag
        yield cli
    finally:
        cli.close()


def test_polaris_can_bypass_a_pending_filesystem_parent(tmp_path: Path) -> None:
    cli = Cli(tmp_path, raw_profiles={"demo": profile(tmp_path)}, polaris_enabled=True)
    try:
        cli.login_as("alice")
        cli.ok("create", "org", "lab")
        assert _read(cli, "adm", "bind-storage", "lab", "demo")["state"] == "pending"
        create = ("create", "catalog", CAT, "--org", "lab", "--backend")
        assert cli.run(*create, "filesystem").exit_code == 6
        cli.ok(*create, "polaris")
        cli.ok("create", "namespace", f"{CAT}.{NS}.daily", "--parents", "--backend", "polaris")
        status = _read(cli, "get", "hierarchy", CAT, "--namespace", f"{NS}.daily")
        assert not status["provision_enabled"] and not status["linked"]
    finally:
        cli.close()


def test_disabled_service_and_permissions_are_independent(seeded_cli: Cli) -> None:
    cli = seeded_cli
    cli.login_as("carol")
    query = ("get", "hierarchy", "heliophysics", "--namespace", "solar-wind")
    status = _read(cli, *query)
    assert status["can_link"] and not status["native_enabled"] and not status["provision_enabled"]
    assert (
        cli.run("create", "namespace", "heliophysics.test", "--backend", "polaris").exit_code == 6
    )
    cli.login_as("erin")
    assert not _read(cli, *query)["can_link"]
    assert cli.run("get", "binding", "heliophysics").exit_code == 4


def test_binding_changes_require_the_reviewed_tag(linked: Cli) -> None:
    cli = linked
    status = _read(cli, "get", "hierarchy", CAT)
    assert status["can_link"] and status["linked"]
    ns = ("--namespace", NS)
    current = _read(cli, "get", "binding", CAT, *ns)
    assert current["target"]["namespace"] == ["wind.test"]
    remove = ("unset", "binding", CAT, *ns, "--etag", current["etag"])
    assert _read(cli, *remove)["state"] == "unlinked"
    assert cli.run(*remove).exit_code == 6
    assert not _read(cli, "get", "hierarchy", CAT, *ns)["linked"]
    cli.login_as("mallory")
    assert cli.run("get", "binding", CAT).exit_code == 5


def test_discovery_only_explains_why_an_administrator_cannot_provision(linked: Cli) -> None:
    status = _read(linked, "get", "hierarchy", CAT, "--namespace", NS)
    assert status["linked"] and status["can_provision"] and not status["provision_enabled"]
    tag = _read(linked, "get", "binding", CAT, "--namespace", NS)["etag"]
    failed = linked.run("create", "provision", CAT, NS, "data", "--kind", "icechunk", "--etag", tag)
    assert failed.exit_code == 6 and "provisioning is disabled" in failed.stderr
    assert json.loads(linked.ok(*JSON, "get", "provision", CAT, NS).stdout) == []


@pytest.mark.parametrize("linked", [{"polaris_provisioning_enabled": True}], indirect=True)
def test_queue_inspect_retry_and_cancel_a_request(linked: Cli) -> None:
    cli = linked
    assert _read(cli, "get", "hierarchy", CAT, "--namespace", NS)["provision_enabled"]
    tag = _read(cli, "get", "binding", CAT, "--namespace", NS)["etag"]
    parent = ("provision", CAT, NS)
    created = _read(cli, "create", *parent, "weather.v3", "--kind", "icechunk", "--etag", tag)
    assert created["state"] == "pending" and created["name"] == "weather.v3"
    request = (*parent, created["id"])
    assert _read(cli, "get", *request) == created
    assert created["name"] in cli.ok("get", *parent).stdout
    assert cli.run("set", *request, "--etag", tag).exit_code == 2
    assert cli.run("set", *request, "--retry", "--etag", tag).exit_code == 6
    assert _read(cli, "delete", *request, "--etag", tag)["state"] == "cancelled"


def test_mapped_descriptions_and_evidence_keep_their_ids(linked: Cli) -> None:
    cli = linked
    schema = _read(cli, "describe", "catalog", CAT)["schema"]["id"]
    fields = _file(cli, {"title": "urn:science:title"})
    publish = ("create", "mapping", schema, "--file", fields)
    first = _read(cli, *publish)
    assert _read(cli, "get", "mapping", first["id"]) == first
    assert cli.run(*publish).exit_code == 6
    second = _read(cli, *publish, "--expected-version", "1")
    assert second["version"] == 2
    assert "alice" in cli.ok("get", "mappings", schema).stdout
    assert json.loads(cli.ok(*JSON, "get", "mappings", schema).stdout) == [second, first]
    cli.ok("create", "collection", f"{CAT}.{NS}.run", "--metadata", _file(cli, META))
    collection = _read(cli, "describe", "collection", f"{CAT}.{NS}.run")
    local = {
        "expected_version": collection["version"],
        "level": "original",
        "mapping_id": first["id"],
    }
    source = _read(
        cli, "create", "asset", "--collection-id", collection["id"], "--file", _file(cli, local)
    )
    assert source["kind"] == "collection" and source["metadata"] == META
    parent = _read(cli, "get", "binding", CAT, "--namespace", NS)
    native = {
        "namespace_id": parent["namespace_id"],
        "revision": parent["revision"],
        "kind": "iceberg",
        "reference": "9007199254740995",
        "level": "summary",
        "metadata": META,
        "mapping_id": second["id"],
    }
    asset = _read(
        cli, "create", "asset", "--catalog", CAT, "--namespace", NS, "--file", _file(cli, native)
    )
    assert _read(cli, "get", "asset", asset["id"]) == asset
    assert _read(cli, "get", "asset", asset["id"], "--location") == {"catalog": CAT, "path": NS}
    assert "iceberg" in cli.ok("get", "assets", CAT, NS).stdout
    edge = _read(
        cli,
        "create",
        "relationship",
        asset["id"],
        source["id"],
        "--relation",
        "related",
        "--evidence",
        "manifest",
    )
    assert edge["evidence"] == "manifest"
    assert _read(cli, "get", "relationship", edge["id"]) == edge
    assert "related" in cli.ok("get", "relationships", asset["id"]).stdout
    query = ("find", "run", "--org", "lab", "--type", "asset")
    assert _read(cli, *query, "--facets") == {"asset": 2}
    assert "iceberg" in cli.ok(*query).stdout
    cli.ok("unset", "binding", CAT, "--namespace", NS, "--etag", parent["etag"])
    assert _read(cli, *query, "--facets") == {"asset": 1}
    assert "iceberg" not in cli.ok(*query).stdout


def test_native_names_stay_in_query_parameters_across_pages(cli: Cli) -> None:
    cli.login_as("alice")
    name = "[red]a.b & 100%?γ"
    calls = []

    def send(request: httpx.Request) -> httpx.Response:
        calls.append((request.url.path, dict(request.url.params)))
        if request.url.path.endswith("/detail"):
            return httpx.Response(
                200, json={"name": name, "current_snapshot_id": "9007199254740995"}
            )
        if "cursor" in request.url.params:
            return httpx.Response(200, json={"items": [{"name": "second"}]})
        return httpx.Response(200, json={"items": [{"name": name}], "next_cursor": "next?"})

    with httpx.Client(transport=httpx.MockTransport(send)) as client:
        cli.http.close()
        cli.http = client
        command = ("get", "native", CAT)
        listed = cli.ok(*command, "--kind", "namespace").stdout
        assert name in listed and "second" in listed
        detail = _read(cli, *command, "--kind", "iceberg", "--namespace", NS, "--name", name)
        assert detail["current_snapshot_id"] == "9007199254740995"
    root = f"/api/v1/catalogs/{CAT}/native"
    assert calls == [
        (root, {"kind": "namespace"}),
        (root, {"kind": "namespace", "cursor": "next?"}),
        (f"{root}/detail", {"kind": "iceberg", "path": NS, "name": name}),
    ]


@pytest.mark.parametrize(
    "args",
    [
        ("get", "binding", "bad/name"),
        ("get", "binding", CAT, "--namespace", "../wrong"),
        ("unset", "binding", CAT, "--etag", "*"),
        ("get", "native", CAT, "--kind", "unknown"),
        ("create", "provision", CAT, NS, "child", "--kind", "iceberg", "--etag", "a" * 64),
        ("create", "asset", "--file", "x"),
        ("create", "asset", "--catalog", CAT, "--file", "x"),
        ("create", "asset", "--collection-id", "a" * 32, "--namespace", NS, "--file", "x"),
        ("create", "catalog", CAT, "--org", "lab", "--backend", "unknown"),
    ],
)
def test_invalid_parents_options_and_preconditions_send_nothing(
    cli: Cli, args: tuple[str, ...]
) -> None:
    cli.login_as("alice")
    calls: list[httpx.Request] = []
    cli.router.observe = calls.append
    assert cli.run(*args).exit_code == 2
    assert not calls


def _read(cli: Cli, *args: str) -> dict[str, Any]:
    result: dict[str, Any] = json.loads(cli.ok(*JSON, *args).stdout)
    return result


def _file(cli: Cli, body: dict[str, Any]) -> str:
    path = cli.home / "input.json"
    path.write_text(json.dumps(body))
    return str(path)
