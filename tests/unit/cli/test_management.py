"""CLI changes require the correct resource, assignment source and precondition."""

import json
from pathlib import Path

import httpx
import pytest

from huron.applications.cli.output import human_size
from tests.support.cli import Cli
from tests.support.lake import VALID_METADATA

CATALOG = "heliophysics"
NAMESPACE = "heliophysics.solar-wind"
JSON = ("-o", "json")


def test_explicit_backend_and_owner_must_match_on_repetition(seeded_cli: Cli) -> None:
    cli = seeded_cli
    cli.login_as("alice")
    cli.ok("create", "org", "helio")
    cli.ok("create", "org", "other")
    catalog = ("create", "catalog", CATALOG, "--org")
    cli.ok(*catalog, "helio")
    assert cli.run(*catalog, "other").exit_code == 6
    for command in ((*catalog, "helio"), ("create", "namespace", NAMESPACE)):
        mismatch = cli.run(*command, "--backend", "filesystem")
        assert mismatch.exit_code == 6 and "backend" in mismatch.stderr


def test_pin_and_clear_a_schema_without_changing_metadata(seeded_cli: Cli, tmp_path: Path) -> None:
    cli = seeded_cli
    cli.login_as("alice")
    schema = json.loads(cli.ok(*JSON, "describe", "catalog", CATALOG).stdout)["schema"]["id"]
    path = tmp_path / "metadata.json"
    path.write_text(json.dumps(VALID_METADATA))
    cli.ok("create", "collection", NAMESPACE + ".run", "--metadata", str(path))
    cli.ok("set", "schema", schema)
    assert json.loads(cli.ok(*JSON, "describe", "collection").stdout)["schema_id"] == schema
    cli.ok("unset", "schema")
    restored = json.loads(cli.ok(*JSON, "describe", "collection").stdout)
    assert restored["schema_id"] is None and restored["metadata"] == VALID_METADATA
    assert cli.run("get", "files", "--save-to", str(path)).exit_code == 2
    assert json.loads(path.read_text()) == VALID_METADATA


def test_direct_assignments_remain_scoped(seeded_cli: Cli) -> None:
    cli = seeded_cli
    cli.login_as("mallory")
    user = json.loads(cli.ok(*JSON, "whoami").stdout)["user_id"]
    cli.login_as("alice")
    cli.ok("catalog", CATALOG)
    get = ("get", "user-grants")
    assert cli.run(*get, "--platform", "--org", "helio").exit_code == 2
    for role, scope, query in [
        ("reader", (), ()),
        ("contributor", ("--org", "helio"), ("--org", "helio")),
        ("platform_admin", (), ("--platform",)),
    ]:
        grant = (role, "--user", user, *scope)
        cli.ok("adm", "grant", *grant)
        assert user in cli.ok(*get, *query).stdout
        cli.ok("adm", "revoke", *grant)
        assert user not in cli.ok(*get, *query).stdout
    for args in [
        ("reader", "group", "--user", user),
        ("reader", "--user", user, "--org", "helio", "--catalog", CATALOG),
        ("platform_admin", "--user", user, "--org", "helio"),
        ("reader", "group", "--org", "helio", "--catalog", CATALOG),
        ("platform_admin", "group", "--catalog", CATALOG),
    ]:
        assert cli.run("adm", "grant", *args).exit_code == 2
    assert cli.run("adm", "revoke", "reader").exit_code == 2
    cli.ok("adm", "grant", "platform_admin", "group")
    cli.ok("adm", "revoke", "platform_admin", "group")


def test_old_service_without_a_tag_cannot_approve_a_change(cli: Cli) -> None:
    cli.login_as("alice")
    calls: list[str] = []

    def send(request: httpx.Request) -> httpx.Response:
        calls.append(request.method)
        return httpx.Response(200, json={})

    with httpx.Client(transport=httpx.MockTransport(send)) as client:
        cli.http.close()
        cli.http = client
        result = cli.run("set", "catalog", CATALOG, "--description", "new")
        assert result.exit_code == 1 and "does not support" in result.stderr
        missing = cli.run("get", "binding", CATALOG)
        assert missing.exit_code == 1 and "binding tag" in missing.stderr
    assert calls == ["GET", "GET"]


@pytest.mark.parametrize(
    ("size", "text"),
    [
        (0, "0 B"),
        (1023, "1023 B"),
        (1024, "1.0 KiB"),
        (2**20 - 1, "1.0 MiB"),
        (2**60, "1024.0 PiB"),
    ],
)
def test_file_sizes_round_at_unit_boundaries(size: int, text: str) -> None:
    assert human_size(size) == text
