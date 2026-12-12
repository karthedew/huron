"""The CLI against the real in-process service in managed mode, not a stand-in.

The service's settings declare helio and geo under their own roots, so the organization views,
the 409s and the bootstrap reconcile are the service's own; the share is in memory.
"""

import json
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.support.cli import Cli

HELIO_ROOT = Path("/data1/huron")
GEO_ROOT = Path("/data2/huron")
ORGANIZATIONS = [
    {
        "name": "helio",
        "display_name": "Heliophysics",
        "groups": {"org_admin": ["helio-org-admins"], "reader": ["helio-readers"]},
        "root": str(HELIO_ROOT),
        "export": "nfs1:/export/data1",
    },
    {
        "name": "geo",
        "display_name": "Geoscience",
        "groups": {"org_admin": ["geo-org-admins"]},
        "root": str(GEO_ROOT),
    },
]


@pytest.fixture
def managed(tmp_path: Path) -> Iterator[Cli]:
    running = Cli(tmp_path, organizations=ORGANIZATIONS)
    running.login_as("alice")
    yield running
    running.close()


def test_the_service_refuses_changes_to_declared_organizations(managed: Cli) -> None:
    created = managed.run("create", "org", "astro")
    assert created.exit_code == 6 and "service configuration" in created.stderr
    deleted = managed.run("delete", "org", "helio")
    assert (
        deleted.exit_code == 6
        and "First delete its entry from the service configuration" in deleted.stderr
    )
    granted = managed.run("adm", "grant", "org_admin", "other-admins", "--org", "helio")
    assert granted.exit_code == 6 and "groups.org_admin" in granted.stderr
    reader = managed.run("adm", "revoke", "reader", "helio-readers", "--org", "helio")
    assert reader.exit_code == 6 and "Edit `groups.reader` there" in reader.stderr


INHERITING = [
    {
        "name": "helio",
        "display_name": "Heliophysics",
        "groups": {
            "org_admin": ["helio-org-admins"],
            "contributor": ["helio-contributors"],
            "reader": ["helio-readers"],
        },
        "root": str(HELIO_ROOT),
    },
]


@pytest.fixture
def inheriting(tmp_path: Path) -> Iterator[Cli]:
    """helio declares org-wide contributor and reader groups; heliophysics has no grants."""
    running = Cli(tmp_path, organizations=INHERITING)
    running.login_as("alice")
    running.login_as("bob")
    running.ok("create", "catalog", "heliophysics", "--org", "helio")
    running.ok("create", "namespace", "heliophysics.solar-wind", "--allow-collections")
    yield running
    running.close()


def test_catalogs_inherit_the_organization_wide_groups(inheriting: Cli, tmp_path: Path) -> None:
    cli = inheriting
    sources = json.loads(cli.ok("-o", "json", "get", "grants", "--catalog", "heliophysics").stdout)
    assert [s for s in sources if s["scope"] == "catalog"] == []
    table = cli.ok("get", "grants", "--catalog", "heliophysics").stdout
    assert table.split()[:3] == ["ROLE", "GROUP", "SOURCE"]
    rows = {tuple(line.split(maxsplit=2)) for line in table.splitlines()[1:]}
    assert ("contributor", "helio-contributors", "organization helio") in rows
    assert ("reader", "helio-readers", "organization helio") in rows

    cli.login_as("dave")
    cli.ok("catalog", "heliophysics")
    cli.prompter.answers.extend(["Run 7", "Solar wind run seven", *([False] * 7)])
    cli.ok("create", "collection", "solar-wind.run7")
    cli.login_as("erin")
    cli.ok("catalog", "heliophysics")
    assert "run7" in cli.ok("get", "collections").stdout
    assert cli.run("set", "namespace", "solar-wind", "--no-allow-collections").exit_code == 4
