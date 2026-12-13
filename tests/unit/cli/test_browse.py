"""Browsing and administration verbs that need no share."""

import json
from pathlib import Path

from tests.support.cli import Cli


def test_capabilities_distinguish_features_from_personal_grants(seeded_cli: Cli) -> None:
    cli = seeded_cli
    cli.login_as("mallory")
    assert "directory" in cli.ok("whoami").stdout
    assert "raw" in cli.ok("get", "capabilities").stdout
    capabilities = json.loads(cli.ok("-o", "json", "get", "capabilities").stdout)
    assert capabilities["modules"] == ["raw"]
    assert capabilities["user_assignments"] and not capabilities["collection_files"]


def test_organizations_and_grants(seeded_cli: Cli) -> None:
    cli = seeded_cli
    cli.login_as("alice")
    listing = cli.ok("get", "orgs")
    assert "helio" in listing.stdout and "NAME" in listing.stdout
    described = json.loads(cli.ok("-o", "json", "describe", "org", "helio").stdout)
    assert described["catalog_count"] == 1
    cli.ok("adm", "grant", "org_admin", "more-admins", "--org", "helio")
    grants = json.loads(cli.ok("-o", "json", "get", "grants", "--org", "helio").stdout)
    assert grants["org_admin"] == ["helio-org-admins", "more-admins"]
    revoked = cli.ok("adm", "revoke", "org_admin", "more-admins", "--org", "helio")
    assert "revoked more-admins" in revoked.stdout
    cli.login_as("erin")
    denied = cli.run("get", "grants", "--org", "helio")
    assert denied.exit_code == 4 and "FORBIDDEN" in denied.stderr


def test_catalogs_use_describe_and_roles(seeded_cli: Cli) -> None:
    cli = seeded_cli
    cli.login_as("carol")
    assert "heliophysics" in cli.ok("get", "catalogs").stdout
    assert "heliophysics" in cli.ok("get", "catalogs", "--org", "helio").stdout
    assert cli.run("describe", "catalog").exit_code == 2
    cli.ok("catalog", "heliophysics")
    assert "huron-base v1" in cli.ok("get", "catalogs").stdout
    assert "namespace_count" in cli.ok("describe", "catalog").stdout
    assert "helio-contributors" in cli.ok("get", "grants").stdout
    sources = json.loads(cli.ok("-o", "json", "get", "grants").stdout)
    assert {"role": "reader", "group": "helio-readers", "scope": "catalog"} in sources
    granted = cli.ok("adm", "grant", "reader", "guests", "--catalog", "heliophysics")
    assert "added guests" in granted.stdout
    cli.ok("adm", "revoke", "reader", "guests", "--catalog", "heliophysics")
    assert cli.run("catalog", "missing").exit_code == 5
    assert cli.run("adm", "grant", "owner", "x", "--catalog", "heliophysics").exit_code == 2


def test_schemas(seeded_cli: Cli, tmp_path: Path) -> None:
    cli = seeded_cli
    cli.login_as("bob")
    platform = json.loads(cli.ok("-o", "json", "get", "schemas").stdout)
    base = platform[0]["id"]
    document = tmp_path / "helio.json"
    document.write_text(
        json.dumps(
            {
                "type": "object",
                "properties": {"mission": {"type": "string"}},
                "required": ["mission"],
            }
        )
    )
    preview = cli.ok(
        "-o",
        "json",
        "adm",
        "publish",
        "schema",
        "helio",
        "helio",
        str(document),
        "--extends",
        base,
        "--validate",
    )
    assert "title" in json.loads(preview.stdout)["properties"]
    published = cli.ok(
        "adm", "publish", "schema", "helio", "helio", str(document), "--extends", base
    )
    assert "published helio v1" in published.stdout
    listed = json.loads(cli.ok("-o", "json", "get", "schemas", "helio").stdout)
    schema_id = listed[0]["id"]
    resolved = json.loads(
        cli.ok("-o", "json", "describe", "schema", schema_id, "--resolved").stdout
    )
    assert "mission" in resolved["required"]
    authored = cli.ok("-o", "json", "describe", "schema", schema_id, "--authored")
    assert json.loads(authored.stdout) == json.loads(document.read_text())
    assert cli.ok("describe", "schema", schema_id).exit_code == 0
    assigned = cli.ok("adm", "assign", "schema", schema_id, "--catalog", "heliophysics")
    assert "heliophysics now uses helio v1: 0 active" in assigned.stdout
    latest = cli.ok("-o", "json", "get", "schemas", "helio", "--name", "helio", "--latest")
    assert json.loads(latest.stdout) == listed
    changes = cli.ok("-o", "json", "describe", "schema", schema_id, "--changes")
    assert json.loads(changes.stdout)["previous"] is None
    using = cli.ok("-o", "json", "find", "", "--org", "helio", "--schema-id", schema_id)
    assert [r["path"] for r in json.loads(using.stdout)] == ["heliophysics"]
    bad = tmp_path / "bad.json"
    bad.write_text("[1]")
    assert cli.run("adm", "publish", "schema", "helio", "x", str(bad)).exit_code == 2
    assert (
        cli.run("adm", "publish", "schema", "helio", "x", str(tmp_path / "missing.json")).exit_code
        == 2
    )
    cli.login_as("alice")
    platform_doc = tmp_path / "base.json"
    platform_doc.write_text(json.dumps({"type": "object"}))
    publish = ("adm", "publish", "schema", "platform", "huron-base", str(platform_doc))
    assert cli.run(*publish).exit_code == 6
    review = cli.ok("-o", "json", *publish, "--expected-version", "1", "--preview")
    assert json.loads(review.stdout)["latest_id"] == base
    assert "huron-base v2" in cli.ok(*publish, "--expected-version", "1").stdout


def test_preview_and_publish_an_independent_schema(seeded_cli: Cli, tmp_path: Path) -> None:
    cli = seeded_cli
    cli.login_as("bob")
    document = tmp_path / "instrument.json"
    document.write_text('{"type": "object"}')
    publish = ("adm", "publish", "schema", "helio", "instrument", str(document))
    preview = json.loads(cli.ok("-o", "json", *publish, "--preview").stdout)
    assert preview["latest_id"] is None
    assert preview["comparison"]["current"] == 1
    assert "published instrument v1" in cli.ok(*publish).stdout
    listing = ("-o", "json", "get", "schemas", "helio", "--name", "instrument")
    first = json.loads(cli.ok(*listing).stdout)[0]
    assert first["extends_id"] is None
    cli.ok("adm", "assign", "schema", first["id"], "--catalog", "heliophysics")
    proposed = {"type": "object", "properties": {"serial": {"type": "integer", "maximum": 2**60}}}
    document.write_text(json.dumps(proposed))
    assert cli.run(*publish, "--preview").exit_code == 6
    assert cli.run(*publish).exit_code == 6
    assert json.loads(cli.ok("-o", "json", *publish, "--validate").stdout)["properties"]
    next_version = (*publish, "--expected-version", "1")
    review = json.loads(cli.ok("-o", "json", *next_version, "--preview").stdout)
    assert review["latest_id"] == first["id"]
    assert review["catalogs"] == 1 and review["pins"] == review["children"] == 0
    assert review["comparison"]["previous"] == 1 and review["comparison"]["current"] == 2
    assert review["comparison"]["items"][0]["path"] == "/properties/serial"
    assert json.loads(cli.ok(*listing).stdout) == [first]
    assert "published instrument v2" in cli.ok(*next_version).stdout
    lost = cli.run(*next_version)
    assert lost.exit_code == 6 and "VERSION_CONFLICT" in lost.stderr and "--preview" in lost.stderr
    second, historical = json.loads(cli.ok(*listing).stdout)
    assert second["extends_id"] is None and historical == first
    exported = cli.ok("-o", "json", "describe", "schema", second["id"], "--authored")
    assert json.loads(exported.stdout) == proposed
    catalog = cli.ok("-o", "json", "describe", "catalog", "heliophysics")
    assert json.loads(catalog.stdout)["schema"]["id"] == first["id"]


def test_schema_options_reject_conflicts_and_invalid_versions(
    seeded_cli: Cli, tmp_path: Path
) -> None:
    cli = seeded_cli
    cli.login_as("bob")
    document = tmp_path / "schema.json"
    document.write_text('{"type": "object"}')
    publish = ("adm", "publish", "schema", "helio", "series", str(document))
    assert cli.run(*publish, "--validate", "--preview").exit_code == 2
    assert cli.run(*publish, "--expected-version", "-1").exit_code == 2
    base = json.loads(cli.ok("-o", "json", "get", "schemas").stdout)[0]["id"]
    describe = ("describe", "schema", base)
    for view in [("--resolved",), ("--changes",), ("--previous", base)]:
        assert cli.run(*describe, "--authored", *view).exit_code == 2
    assert cli.run(*describe, "--resolved", "--changes").exit_code == 2
    cli.login_as("erin")
    for flags in [("--validate",), ("--preview",), ()]:
        denied = cli.run(*publish, *flags)
        assert denied.exit_code == 4 and "FORBIDDEN" in denied.stderr


def test_namespaces_collections_search_and_log(seeded_cli: Cli) -> None:
    cli = seeded_cli
    from huron.core.lake.collections.models import Update
    from tests.support.lake import CONTRIBUTOR, VALID_METADATA

    lake = cli.runtime.lake
    view = cli.loop.call(
        lake.collections.create(
            CONTRIBUTOR, "heliophysics", "solar-wind", "run7", dict(VALID_METADATA)
        )
    )
    cli.loop.call(
        lake.collections.update(
            CONTRIBUTOR, view.collection.id, 1, Update(metadata_patch={"labels": {"site": "a"}})
        )
    )
    cli.loop.call(lake.collections.activate(CONTRIBUTOR, view.collection.id, 2))
    cli.login_as("erin")
    cli.ok("catalog", "heliophysics")
    assert "heliophysics.solar-wind" in cli.ok("get", "namespaces").stdout
    assert cli.ok("get", "namespaces", "solar-wind").stdout.count("heliophysics") == 0
    assert "run7" in cli.ok("get", "collections", "solar-wind").stdout
    assert "Run 7" in cli.ok("describe", "collection", "solar-wind.run7").stdout
    assert "run7" in cli.ok("search", "-q", "solar", "-l", "site=a", "--state", "active").stdout
    assert "run7" in cli.ok("--catalog", "heliophysics", "search").stdout
    assert cli.run("get", "files", "heliophysics.solar-wind.run7").exit_code == 5
    assert "collection.activate" in cli.ok("get", "log", "solar-wind.run7").stdout
    assert cli.run("describe", "collection").exit_code == 2
    assert cli.run("describe", "collection", "solar-wind.missing").exit_code == 5
    yaml_out = cli.ok("-o", "yaml", "whoami").stdout
    assert "subject: erin" in yaml_out
    assert (
        cli.ok(
            "--catalog",
            "heliophysics",
            "--api-url",
            "http://huron.test",
            "get",
            "collections",
            "solar-wind",
        ).exit_code
        == 0
    )
