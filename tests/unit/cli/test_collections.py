"""Creating, activating, selecting, editing and deleting collection records."""

import json
from pathlib import Path

import pytest

from tests.support.cli import Cli

BASE_ANSWERS = ["Run 7", "Solar wind run seven", *([False] * 7)]


@pytest.fixture
def ready(seeded_cli: Cli) -> Cli:
    """Dave is signed in with heliophysics selected and a namespace ready for collections."""
    seeded_cli.login_as("carol")
    seeded_cli.ok("create", "namespace", "heliophysics.solar-wind", "--allow-collections")
    seeded_cli.login_as("dave")
    seeded_cli.ok("catalog", "heliophysics")
    return seeded_cli


def create(cli: Cli, name: str = "run7") -> None:
    cli.prompter.answers.extend(BASE_ANSWERS)
    cli.ok("create", "collection", f"solar-wind.{name}")


def test_create_walks_through_metadata_and_activates(ready: Cli) -> None:
    create(ready)
    described = json.loads(ready.ok("-o", "json", "describe", "collection").stdout)
    assert described["state"] == "active" and described["version"] == 3


def test_drafts_from_a_file_activate_later(ready: Cli, tmp_path: Path) -> None:
    metadata = tmp_path / "meta.json"
    metadata.write_text(json.dumps({"title": "Run 8"}))
    ready.ok("create", "collection", "solar-wind.run8", "--metadata", str(metadata), "--draft")
    refused = ready.run("activate", "collection")
    assert refused.exit_code == 7 and "METADATA_INVALID" in refused.stderr
    ready.prompter.answers.extend(["Run 8", "desc", *([False] * 7)])
    ready.ok("edit", "meta")
    ready.ok("validate", "meta")
    ready.ok("publish", "meta")
    ready.ok("activate", "collection")
    assert "active" in ready.ok("describe", "collection").stdout


def test_metadata_overrides_and_publish(ready: Cli, tmp_path: Path) -> None:
    create(ready)
    override = tmp_path / "override.json"
    override.write_text(
        json.dumps(
            {"type": "object", "properties": {"run": {"type": "integer"}}, "required": ["run"]}
        )
    )
    refused = ready.run("set", "override", str(override))
    assert refused.exit_code == 7 and "METADATA_INVALID" in refused.stderr
    current = json.loads(ready.ok("-o", "json", "describe", "collection").stdout)["metadata"]
    draft = tmp_path / "draft.json"
    draft.write_text(json.dumps({**current, "run": 7}))
    ready.ok("edit", "meta", "--file", str(draft))
    ready.ok("set", "override", str(override))
    shown = json.loads(ready.ok("-o", "json", "get", "meta").stdout)
    assert shown["metadata"]["run"] == 7 and shown["draft"] is None
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"type": "array"}))
    assert ready.run("set", "override", str(bad)).exit_code == 7
    assert ready.run("publish", "meta").exit_code == 2
    ready.state.write_draft(ready.config_current(), {"title": ""})
    invalid = ready.run("validate", "meta")
    assert invalid.exit_code == 7 and "/title" in invalid.stderr
    ready.prompter.answers.extend(["Fresh", "desc", "8", *([False] * 7)])
    ready.ok("edit", "meta", "--from-scratch")
    assert ready.state.read_draft(ready.config_current()) == {
        "title": "Fresh",
        "description": "desc",
        "run": 8,
    }
    ready.ok("publish", "meta")
    assert "Fresh" in ready.ok("describe", "collection").stdout


def test_delete_leaves_the_raw_file_and_its_mode_untouched(ready: Cli, tmp_path: Path) -> None:
    raw = tmp_path / "helio/heliophysics/solar-wind/run7/raw.bin"
    raw.parent.mkdir(parents=True)
    raw.write_bytes(b"original")
    raw.chmod(0o440)
    ready.environ["HURON_MOUNT_PREFIX"] = str(tmp_path)
    create(ready)
    ready.prompter.answers.append(False)
    assert ready.run("delete", "collection", "solar-wind.run7").exit_code == 130
    ready.ok("delete", "collection", "solar-wind.run7", "--yes")
    assert raw.read_bytes() == b"original" and raw.stat().st_mode & 0o777 == 0o440
    assert ready.run("describe", "collection", "solar-wind.run7").exit_code == 5


def test_drafts_delete_without_touching_the_share(ready: Cli) -> None:
    ready.prompter.answers.extend(BASE_ANSWERS)
    ready.ok("create", "collection", "solar-wind.draft", "--draft")
    ready.ok("delete", "collection", "solar-wind.draft", "--yes")
    assert ready.run("describe", "collection", "solar-wind.draft").exit_code == 5


def test_another_contributor_cannot_delete(ready: Cli) -> None:
    create(ready)
    ready.login_as("frank")
    assert ready.run("delete", "collection", "solar-wind.run7", "--yes").exit_code == 4
