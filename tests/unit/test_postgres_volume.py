"""Exercise the development volume guard with an isolated container engine."""

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
OLD = "custom_postgres-data"
CURRENT = "custom_postgres18-demo"


@pytest.fixture
def engine(tmp_path: Path) -> Path:
    """Represent named volumes as files and simulate the Docker CLI."""
    docker = tmp_path / "docker"
    docker.write_text(
        """#!/bin/sh
set -eu
case "$1 $2" in
    "compose -f")
        if test "$4" != config; then
            echo "$4" > stack-action
            exit 4
        fi
        case "$3" in
            docker-compose.app.yml) kind=demo ;;
            docker-compose.yml) kind=data ;;
        esac
        echo "volumes:
  postgres18-$kind:
    name: custom_postgres18-$kind
    external: true" ;;
    "volume ls") test -z "${FAIL_LIST:-}" && ls -1 ;;
    "volume create") test "$3" = --label; echo "$4" > "$5" ;;
    "volume inspect") cut -d= -f2 "$5" ;;
    "volume rm") unlink "$3" ;;
    *) exit 4 ;;
esac
"""
    )
    docker.chmod(0o700)
    return tmp_path


@pytest.mark.parametrize("target", ["up", "app"])
def test_make_stops_before_switching_stacks_on_an_old_volume(engine: Path, target: str) -> None:
    """Finding a legacy database must leave the running stack alone."""
    (engine / OLD).write_text("old catalog")
    (engine / "huron.dev.yaml").touch()
    (engine / "scripts").symlink_to(ROOT / "scripts", target_is_directory=True)
    result = subprocess.run(
        ["make", "-f", str(ROOT / "Makefile"), target],
        cwd=engine,
        env={"PATH": f"{engine}:{os.environ['PATH']}"},
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode != 0 and OLD in result.stderr
    assert not (engine / "stack-action").exists()
    assert not list(engine.glob("custom_postgres18-*"))


def test_legacy_volume_requires_an_explicit_fresh_install(engine: Path) -> None:
    """An empty replacement must never masquerade as a successful upgrade."""
    (engine / OLD).write_text("old catalog")
    result = _run(engine, "prepare")
    assert result.returncode != 0 and OLD in result.stderr
    assert not (engine / CURRENT).exists()
    assert _run(engine, "prepare", HURON_FRESH_POSTGRES="1").returncode == 0
    assert (engine / CURRENT).is_file()
    assert _run(engine, "prepare").returncode == 0
    assert _run(engine, "reset").returncode == 0
    assert not (engine / CURRENT).exists()
    assert (engine / OLD).read_text() == "old catalog"


def test_fresh_database_persists_and_only_its_owner_can_reset_it(engine: Path) -> None:
    """Ordinary restarts and a second end-to-end run must preserve existing data."""
    assert _run(engine, "reset").returncode == 0
    assert _run(engine, "new").returncode == 0
    original = (engine / CURRENT).read_text()
    assert _run(engine, "new").returncode != 0
    assert _run(engine, "prepare").returncode == 0
    assert (engine / CURRENT).read_text() == original
    (engine / CURRENT).write_text("unrelated")
    for action in ("prepare", "reset"):
        assert _run(engine, action).returncode != 0
        assert (engine / CURRENT).read_text() == "unrelated"


def test_unavailable_engine_and_unknown_actions_never_create_a_volume(engine: Path) -> None:
    """Stop before initialization when the volume inventory or action is uncertain."""
    assert _run(engine, "prepare", FAIL_LIST="1").returncode != 0
    assert _run(engine, "unexpected").returncode != 0
    assert not (engine / CURRENT).exists()


def test_demo_reset_preserves_the_host_database_in_the_same_project(engine: Path) -> None:
    """The two stacks use different volumes even with a shared project override."""
    host = engine / "custom_postgres18-data"
    assert _run(engine, "prepare", "docker-compose.yml").returncode == 0
    original = host.read_text()
    assert _run(engine, "prepare").returncode == 0
    assert (engine / CURRENT).is_file()
    assert _run(engine, "reset").returncode == 0
    assert not (engine / CURRENT).exists()
    assert host.read_text() == original


def _run(
    engine: Path, action: str, stack: str = "docker-compose.app.yml", **overrides: str
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            "bash",
            str(ROOT / "scripts/postgres-volume.sh"),
            action,
            "docker",
            "compose",
            "-f",
            stack,
        ],
        cwd=engine,
        env={"PATH": f"{engine}:{os.environ['PATH']}", **overrides},
        text=True,
        capture_output=True,
        check=False,
    )
