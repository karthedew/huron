"""Organization, catalog and namespace verbs that create directories on the share."""

import json

from tests.support.cli import Cli


def test_admins_build_the_hierarchy(cli: Cli) -> None:
    cli.login_as("alice")
    cli.ok("create", "org", "helio", "--display-name", "Heliophysics")
    cli.ok("adm", "grant", "org_admin", "helio-org-admins", "--org", "helio")
    cli.login_as("bob")
    result = cli.ok("create", "catalog", "heliophysics", "--org", "helio")
    assert "Catalog heliophysics is ready" in result.stdout
    cli.ok("adm", "grant", "catalog_admin", "helio-catalog-admins", "--catalog", "heliophysics")
    cli.login_as("carol")
    cli.ok("adm", "grant", "contributor", "helio-contributors", "--catalog", "heliophysics")
    cli.ok("adm", "grant", "reader", "helio-readers", "--catalog", "heliophysics")
    cli.ok("catalog", "heliophysics")
    cli.ok("create", "namespace", "solar-wind.l0.daily", "--parents", "--allow-collections")
    listing = json.loads(cli.ok("-o", "json", "get", "namespaces", "solar-wind.l0").stdout)
    assert listing[0]["collections_allowed"] is True
    cli.ok("set", "namespace", "solar-wind.l0.daily", "--no-allow-collections")


def test_missing_parents_are_refused_without_parents(seeded_cli: Cli) -> None:
    cli = seeded_cli
    cli.login_as("carol")
    result = cli.run("create", "namespace", "heliophysics.nope.child")
    assert result.exit_code == 5


def test_deletion_removes_empty_catalog_records(seeded_cli: Cli) -> None:
    cli = seeded_cli
    cli.login_as("carol")
    cli.ok("create", "namespace", "heliophysics.archive")
    cli.ok("delete", "namespace", "heliophysics.archive")
    cli.login_as("bob")
    cli.ok("create", "catalog", "spare", "--org", "helio")
    cli.ok("delete", "catalog", "spare")
    cli.login_as("alice")
    cli.ok("create", "org", "geo")
    cli.ok("delete", "org", "geo")
    busy = cli.run("delete", "org", "helio")
    assert busy.exit_code == 6


def test_other_api_errors_pass_through(seeded_cli: Cli) -> None:
    cli = seeded_cli
    cli.login_as("erin")
    assert cli.run("create", "catalog", "x", "--org", "helio").exit_code == 4
    assert cli.run("create", "org", "x").exit_code == 4
    assert cli.run("create", "namespace", "heliophysics.x").exit_code == 4
