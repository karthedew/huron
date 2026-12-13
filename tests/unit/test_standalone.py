"""Portable deployment scripts stop at failed migrations before any service changes."""

import os
import subprocess
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "deploy/standalone"


@pytest.mark.parametrize("target", ["podman", "swarm"])
@pytest.mark.parametrize("outcome", ["Complete", "Failed", "disabled"])
def test_application_release_waits_for_a_successful_migration(
    tmp_path: Path, target: str, outcome: str
) -> None:
    """Run the shipped shell script with a fake container engine."""
    cli = tmp_path / ("docker" if target == "swarm" else "podman-compose")
    cli.write_text(
        """#!/bin/sh
echo "$*" >> actions
case "$*" in
    *"run --rm -T migrate") [ "$OUTCOME" = Complete ] ;;
    "service ps "*) echo "$OUTCOME 3 seconds ago" ;;
esac
"""
    )
    cli.chmod(0o700)
    if outcome != "disabled":
        (tmp_path / "migrate.yaml").touch()
    env = dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}", OUTCOME=outcome)
    run = subprocess.run(
        ["sh", str(SCRIPTS / f"{target}.sh"), "lake"], cwd=tmp_path, env=env, timeout=5
    )
    actions = (tmp_path / "actions").read_text().splitlines()
    assert ("migrate.yaml" in actions[0]) == (outcome != "disabled")
    if outcome == "Failed":
        assert run.returncode
        assert all(f"{target}.yaml" not in action for action in actions)
        assert not any("stack rm" in action for action in actions)
    else:
        assert run.returncode == 0
        assert f"{target}.yaml" in actions[-1]
        if outcome == "Complete" and target == "swarm":
            assert "stack rm lake-migration-" in actions[-2]
