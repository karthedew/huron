"""A CLI using company token exchange and a live HTTP service backed by PostgreSQL."""

import asyncio
import io
import json
import socket
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

import httpx
import pytest
import uvicorn
from rich.console import Console

from huron.applications.api.app import create_app
from huron.applications.api.runtime import Runtime, build_runtime
from huron.applications.cli.app import run
from huron.applications.cli.config import Config
from huron.applications.cli.services import Services
from huron.applications.cli.state import StateDir, Tokens
from huron.core.metastore.postgres import PostgresStore
from tests.fakes.groups import FakeGroups
from tests.fakes.issuer import FakeIssuer
from tests.fakes.prompter import ScriptedPrompter
from tests.support.api import USERS, settings
from tests.support.cli import LoopThread
from tests.support.clock import frozen
from tests.support.postgres import truncate

pytestmark = pytest.mark.integration


class Stack:
    """A uvicorn server on a free port and a CLI pointed at it."""

    def __init__(self, database_url: str, home: Path) -> None:
        self.loop = LoopThread()
        self.loop.call(truncate(database_url))
        store = PostgresStore(database_url)
        self.loop.call(store.connect())
        self.clock = frozen()
        self.issuer = FakeIssuer()
        self.runtime: Runtime = self.loop.call(
            build_runtime(
                settings(store="postgres", database_url=database_url),
                store=store,
                http=httpx.AsyncClient(transport=self.issuer.transport()),
                groups=FakeGroups(USERS),
                clock=self.clock,
            )
        )
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            self.port = probe.getsockname()[1]
        config = uvicorn.Config(
            create_app(runtime=self.runtime),
            host="127.0.0.1",
            port=self.port,
            log_level="warning",
            lifespan="off",
        )
        self.server = uvicorn.Server(config)
        self.serving = asyncio.run_coroutine_threadsafe(self.server.serve(), self.loop.loop)
        for _ in range(200):
            if self.server.started:
                break
            self.loop.call(asyncio.sleep(0.02))
        self.config_path = home / "config.yaml"
        Config(
            api_url=f"http://127.0.0.1:{self.port}",
            issuer="https://idp.test",
        ).save(self.config_path)
        self.state = StateDir(home / "state")
        self.http = httpx.Client(timeout=10)
        self.prompter = ScriptedPrompter()

    def login(self, user: str) -> None:
        response = self.http.post(
            f"http://127.0.0.1:{self.port}/api/v1/auth/exchange",
            json={"company_token": self.issuer.sign(user, now=self.clock.now().timestamp())},
        )
        response.raise_for_status()
        identity = response.json()
        self.state.write_tokens(
            Tokens(
                identity["huron_token"],
                datetime.fromisoformat(identity["expires_at"]).timestamp(),
                identity["subject"],
            )
        )

    def huron(self, *argv: str, expect: int = 0) -> str:
        out, err = io.StringIO(), io.StringIO()
        services = Services(
            environ={},
            config_path=self.config_path,
            config=Config.load(self.config_path, {}),
            state=self.state,
            http=self.http,
            clock=self.clock,
            out=Console(file=out, width=200, color_system=None),
            err=Console(file=err, width=200, color_system=None),
            prompter=self.prompter,
            sleep=lambda _: None,
            open_browser=lambda _: None,
        )
        code = run(services, list(argv))
        assert code == expect, f"datalake {' '.join(argv)} → {code}\n{err.getvalue()}"
        return out.getvalue()

    def close(self) -> None:
        self.server.should_exit = True
        self.serving.result(timeout=10)
        self.http.close()
        self.loop.call(self.runtime.close())
        self.loop.stop()


@pytest.fixture
def stack(database_url: str, tmp_path: Path) -> Iterator[Stack]:
    running = Stack(database_url, tmp_path)
    yield running
    running.close()


def test_every_role_end_to_end(stack: Stack, tmp_path: Path) -> None:
    stack.login("alice")
    stack.huron("create", "org", "helio")
    stack.huron("adm", "grant", "org_admin", "helio-org-admins", "--org", "helio")
    stack.login("bob")
    stack.huron("create", "catalog", "heliophysics", "--org", "helio")
    stack.huron(
        "adm", "grant", "catalog_admin", "helio-catalog-admins", "--catalog", "heliophysics"
    )
    stack.login("carol")
    for role, group in (("contributor", "helio-contributors"), ("reader", "helio-readers")):
        stack.huron("adm", "grant", role, group, "--catalog", "heliophysics")
    stack.huron("create", "namespace", "heliophysics.solar-wind", "--allow-collections")
    schema = tmp_path / "helio.json"
    schema.write_text(
        json.dumps(
            {
                "type": "object",
                "required": ["mission"],
                "properties": {"mission": {"type": "string"}},
            }
        )
    )
    stack.login("bob")
    base = json.loads(stack.huron("-o", "json", "get", "schemas"))[0]["id"]
    stack.huron("adm", "publish", "schema", "helio", "helio", str(schema), "--extends", base)
    helio = json.loads(stack.huron("-o", "json", "get", "schemas", "helio"))[0]["id"]
    stack.login("carol")
    stack.huron("adm", "assign", "schema", helio, "--catalog", "heliophysics")

    stack.login("dave")
    stack.huron("catalog", "heliophysics")
    stack.prompter.answers.extend(["Run 7", "Solar wind", "parker", *([False] * 7)])
    stack.huron("create", "collection", "solar-wind.run7")
    stack.prompter.answers.extend(
        [None, None, None, False, False, False, False, True, "wind, sun", False, False]
    )
    stack.huron("edit", "meta")
    stack.huron("publish", "meta")
    stack.login("erin")
    assert "run7" in stack.huron("--catalog", "heliophysics", "search", "-q", "run")
    meta = json.loads(stack.huron("-o", "json", "get", "meta", "solar-wind.run7"))
    assert meta["metadata"]["keywords"] == ["wind", "sun"]
    stack.huron("delete", "collection", "solar-wind.run7", "--yes", expect=4)
    stack.login("dave")
    stack.huron("delete", "collection", "solar-wind.run7", "--yes")
    stack.huron("describe", "collection", "solar-wind.run7", expect=5)


def test_direct_grantee_can_pin_and_clear_an_exact_schema_version(
    stack: Stack, tmp_path: Path
) -> None:
    stack.login("mallory")
    account = json.loads(stack.huron("-o", "json", "whoami"))
    assert account["groups"] == [] and account["roles"] == []
    user_id = account["user_id"]
    stack.login("alice")
    stack.huron("create", "org", "helio")
    stack.huron("adm", "grant", "contributor", "--user", user_id, "--org", "helio")
    stack.huron("create", "catalog", "heliophysics", "--org", "helio")
    stack.huron("create", "namespace", "heliophysics.solar-wind", "--allow-collections")
    inherited = json.loads(
        stack.huron("-o", "json", "get", "user-grants", "--catalog", "heliophysics")
    )
    assert inherited == [{"role": "contributor", "scope": "organization", "user_id": user_id}]
    base = json.loads(stack.huron("-o", "json", "get", "schemas"))[0]["id"]
    schema = tmp_path / "schema.json"
    schema.write_text(
        json.dumps(
            {"type": "object", "required": ["orbit"], "properties": {"orbit": {"type": "integer"}}}
        )
    )
    stack.huron("adm", "publish", "schema", "helio", "orbit", str(schema), "--extends", base)
    pin = json.loads(stack.huron("-o", "json", "get", "schemas", "helio"))[0]["id"]

    stack.login("mallory")
    stack.huron("catalog", "heliophysics")
    metadata = tmp_path / "metadata.json"
    original = {"title": "Orbit", "description": "A test observation", "orbit": 7}
    metadata.write_text(json.dumps(original))
    stack.huron(
        "create", "collection", "solar-wind.run", "--metadata", str(metadata), "--schema", pin
    )
    assert json.loads(stack.huron("-o", "json", "describe", "collection"))["schema_id"] == pin
    stack.huron("unset", "schema")
    cleared = json.loads(stack.huron("-o", "json", "describe", "collection"))
    assert cleared["schema_id"] is None and cleared["schema"]["id"] == base
    metadata.write_text(json.dumps({**original, "orbit": "wrong type"}))
    stack.huron("edit", "meta", "--file", str(metadata))
    stack.huron("set", "schema", pin, expect=7)
    assert json.loads(stack.huron("-o", "json", "get", "meta"))["draft"]["orbit"] == "wrong type"
    metadata.write_text(json.dumps({**original, "orbit": 8}))
    stack.huron("edit", "meta", "--file", str(metadata))
    stack.huron("set", "schema", pin)
    pinned = json.loads(stack.huron("-o", "json", "describe", "collection"))
    assert pinned["schema_id"] == pin and pinned["metadata"]["orbit"] == 8
    assert pinned["version"] == cleared["version"] + 1
    assert json.loads(stack.huron("-o", "json", "get", "meta"))["draft"] is None

    same_token = stack.state.read_tokens()
    assert same_token is not None
    stack.login("alice")
    stack.huron("adm", "revoke", "contributor", "--user", user_id, "--org", "helio")
    stack.state.write_tokens(same_token)
    stack.huron("describe", "collection", "solar-wind.run", expect=5)
