"""File downloads cannot overwrite a destination or leave truncated results."""

import json
import os
from pathlib import Path

import httpx
import pytest

from huron.applications.cli.client import ApiClient
from huron.applications.cli.errors import CliError
from huron.applications.storage.owner import DirectoryOwner
from huron.applications.storage.reader import Reader
from huron.core.lake.storage.operations import Provisioner
from tests.support.cli import Cli
from tests.support.lake import VALID_METADATA
from tests.support.volume import profile, temporary_volume


def test_download_preserves_existing_paths_and_never_saves_an_error(tmp_path: Path) -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer example"
        if request.url.params["path"] == "missing":
            return httpx.Response(404)
        if request.url.params["path"] == "truncated":
            return httpx.Response(200, content=b"123", headers={"Content-Length": "5"})
        return httpx.Response(200, content=b"123")

    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        client = ApiClient(http, "https://huron.test", lambda: "example")
        target = tmp_path / "result"
        client.download("record", "data.bin", target)
        assert target.read_bytes() == b"123"
        target.write_bytes(b"kept")
        with pytest.raises(CliError):
            client.download("record", "data.bin", target)
        with pytest.raises(CliError):
            client.download("record", "missing", tmp_path / "absent")
        with pytest.raises(CliError):
            client.download("record", "truncated", tmp_path / "absent")
        assert list(tmp_path.iterdir()) == [target] and target.read_bytes() == b"kept"


@pytest.mark.skipif(
    os.geteuid() == 0 or os.getegid() == 0, reason="owner tests require non-root identities"
)
def test_cli_reports_pending_storage_and_downloads_a_draft(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "volume"
    root.mkdir()
    raw = profile(root)
    volume = temporary_volume(raw)
    secret = "b" * 48
    monkeypatch.setenv(raw.reader_secret_env, secret)
    cli = Cli(tmp_path / "home", raw_profiles={"demo": raw})
    try:
        cli.login_as("alice")
        cli.ok("create", "org", "helio")
        binding = json.loads(cli.ok("-o", "json", "adm", "bind-storage", "helio", "demo").stdout)
        assert binding["state"] == "pending"
        with volume.open(reader=False) as fd:
            owner = DirectoryOwner(fd, volume)
            worker = Provisioner(cli.runtime.store, cli.clock, raw.identity("demo"), owner)
            (root / "helio").mkdir()
            cli.loop.call(worker.step())
            assert "blocked" in cli.ok("get", "storage", binding["id"]).stdout
            (root / "helio").rename(root / "original")
            cli.ok("adm", "retry-storage", binding["id"])
            cli.loop.call(worker.step())
            catalog = cli.ok("create", "catalog", "sun", "--org", "helio")
            assert "datalake get storage" in catalog.stdout
            cli.loop.call(worker.step())
            ns = cli.ok("create", "namespace", "sun.fields", "--allow-collections")
            assert "datalake get storage" in ns.stdout
            child = cli.run("create", "namespace", "sun.fields.day", "--parents")
            assert child.exit_code == 2 and "get storage" in child.stderr
            cli.loop.call(worker.step())
            document = tmp_path / "metadata.json"
            document.write_text(json.dumps(VALID_METADATA))
            made = cli.ok("create", "collection", "sun.fields.run", "--metadata", str(document))
            assert "datalake get storage" in made.stdout
            ready = cli.loop.call(worker.step())
            assert ready and ready.state == "ready"
            sample = root / ready.path / "example.dat"
            sample.write_bytes(b"file")
            sample.chmod(0o660)
            reader = Reader(volume, secret)
            proxy = httpx.AsyncClient(transport=httpx.ASGITransport(app=reader.app))
            previous = cli.runtime.http
            cli.runtime.http = proxy
            try:
                assert "example.dat" in cli.ok("get", "files", "sun.fields.run").stdout
                local = tmp_path / "result"
                cli.ok(
                    "get", "files", "sun.fields.run", "--path", sample.name, "--save-to", str(local)
                )
                assert local.read_bytes() == b"file"
            finally:
                cli.runtime.http = previous
                cli.loop.call(proxy.aclose())
    finally:
        cli.close()
