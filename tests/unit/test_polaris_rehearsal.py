"""Check the local recovery boundary without reading a site configuration or database."""

import os
import subprocess
from pathlib import Path

import pytest
from deploy.polaris import rehearse


@pytest.fixture
def site(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Set up only the two identity fields the operator command uses."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("DOCKER_HOST", raising=False)
    base = tmp_path / ".local" / "datalake"
    backup = base / "backup"
    backup.mkdir(mode=0o700, parents=True)
    (base / "huron.yaml").write_text("instance_id: e6bea5c4-2ee9-491a-ab59-94bf9f087b59\n")
    (base / "compose.yaml").write_text("name: datalake-local\n")
    return backup


@pytest.mark.parametrize("error", ["", "role", "restore", "drift", "target", "permissions"])
def test_only_isolated_matching_copies_pass(
    error: str, site: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Stop before exporting on target errors. Always stop a copy after a mismatch."""
    calls: list[str] = []

    def respond(args: list[str], data: bytes = b"") -> bytes:
        if "inspect" in args:
            return b"unix:///var/run/docker.sock"
        if "config" in args:
            return b"https://127.0.0.1:6443"
        if "svc" in args:
            return b"web" if error == "target" else b"datalake-proxy"
        if "compose" in args:
            assert "-p" in args and args[args.index("-p") + 1] == "datalake-local"
        if "run" in args:
            assert "--network=none" in args and "--tmpfs" in args and "--pull=never" in args
            calls.append("start")
            return b"temporary-copy"
        isolated = "temporary-copy" in args
        if "pg_dumpall" in args:
            calls.append("roles")
            if isolated and error == "role":
                return b""
            return b"CREATE ROLE site_owner;\n"
        if "pg_dump" in args:
            db = args[-1]
            calls.append(db)
            if (error == "restore" and isolated) or (error == "drift" and calls.count(db) == 3):
                return b"changed"
            return b"\\restrict " + str(len(calls)).encode() + b"\nprivate row\n"
        assert isolated
        if "cat" in args:
            return b"postgres"
        if "stop" in args:
            calls.append("stop")
        elif "psql" in args:
            if b"ROLLBACK" in data:
                calls.append("write")
        else:
            pytest.fail("Unexpected command")
        return b""

    def run(
        args: list[str], *, input: bytes, **kwargs: object
    ) -> subprocess.CompletedProcess[bytes]:
        return subprocess.CompletedProcess(args, 0, respond(args, input))

    monkeypatch.setattr(subprocess, "run", run)
    if error == "permissions":
        site.chmod(0o755)
    previous = os.umask(0o077)
    try:
        if error:
            with pytest.raises(SystemExit):
                rehearse.main()
        else:
            rehearse.main()
    finally:
        os.umask(previous)
    assert "private row" not in capsys.readouterr().out
    if error in {"target", "permissions"}:
        assert not calls and not list(site.iterdir())
    else:
        assert calls.count("start") == calls.count("stop") == (1 if error else 2)
        assert calls.count("write") == (0 if error else 3)
        for dump in site.glob("*/*.sql"):
            assert dump.stat().st_mode & 0o077 == 0
