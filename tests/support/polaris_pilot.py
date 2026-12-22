"""Loopback CLI, API and web processes sharing a disposable Keycloak realm."""

from __future__ import annotations

import copy
import json
import os
import secrets
import socket
import subprocess
import sys
import time
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import httpx

from huron.applications.cli.errors import ExitCode
from huron.applications.cli.state import StateDir
from huron.core.security.broker.company import CompanyIdentity
from tests.support.polaris import PolarisStack

# Keycloak 26.8.2. Use only the local image and publish an ephemeral loopback port.
KEYCLOAK = "sha256:909341c6881cbf498410217bfafa3fc70b37a653dc5588befc7737ceb61974a4"
ROOT = Path(__file__).resolve().parents[2]
BROWSER = ["node", "tests/support/polaris_pilot.cjs"]
TOOL_CLIENT = "polaris-tools"
GROUPS = {
    "writer": "pilot-writers",
    "admin": "pilot-admins",
    "reader": "pilot-readers",
    "neutral": "pilot-users",
}


class Pilot:
    """Keep trial secrets and sign-in state out of the developer's environment."""

    def __init__(self, stack: PolarisStack, work: Path, *, tools: bool) -> None:
        self.stack = stack
        self.work = work
        self.tools = tools
        self.instance = str(uuid4())
        self.groups = {u: g for u, g in GROUPS.items() if tools or u != "writer"}
        self.ids = {name: str(uuid4()) for name in self.groups}
        self.passwords = {name: secrets.token_hex(24) for name in self.groups}
        self.secret = secrets.token_hex(32)
        self.issuer = ""
        self.base = f"http://127.0.0.1:{free_port()}"
        self.origin = f"http://localhost:{free_port()}"

    def settings(self, role: str) -> dict[str, str]:
        """Keep the private decision process and public API on the same group policy."""
        org = {
            "name": "constellation-insights",
            "display_name": "Constellation Insights",
            "groups": {"reader": [GROUPS["reader"]]},
        }
        settings = {
            "HURON_INSTANCE_ID": self.instance,
            "HURON_DATABASE_URL": self.stack.dsn(role),
            "HURON_ISSUER": self.base,
            "HURON_COMPANY_ISSUER": self.issuer,
            "HURON_COMPANY_AUDIENCE": "huron-cli",
            "HURON_COMPANY_CLIENT_IDS": '["huron-cli","huron-web"]',
            "HURON_AUTHORIZATION_MODE": "oidc_groups",
            "HURON_GROUPS_POINTER": "/groups",
            "HURON_PLATFORM_ADMIN_GROUP": GROUPS["admin"],
            "HURON_POLARIS_ENABLED": "true",
        }
        # The adapter trial must be able to revoke its grant through the API.
        if not self.tools:
            settings["HURON_ORGANIZATIONS"] = json.dumps([org])
        return settings

    @contextmanager
    def api(self, profile: dict[str, object] | None = None, secret: str = "") -> Generator[None]:
        """Restart on the original database. Leave the provisioning switch at its default."""
        env = self.settings("huron_runtime")
        if profile:
            env["HURON_POLARIS_READERS"] = json.dumps([profile])
            env["HURON_POLARIS_READER_TRIAL"] = secret
        args = [
            sys.executable,
            "-m",
            "uvicorn",
            "huron.applications.api.main:app",
            "--port",
            self.base.rsplit(":", 1)[1],
            "--no-access-log",
        ]
        with run_service(args, env, self.base + "/readyz"):
            yield

    @contextmanager
    def web(self) -> Generator[None]:
        """Run the built application with the trial web client and memory sessions."""
        port = self.origin.rsplit(":", 1)[1]
        env = {
            "HOST": "127.0.0.1",
            "PORT": port,
            "ORIGIN": self.origin,
            "HURON_API_URL": self.base,
            "HURON_WEB_OIDC_ISSUER": self.issuer,
            "HURON_WEB_OIDC_CLIENT_ID": "huron-web",
            "HURON_WEB_OIDC_CLIENT_SECRET": self.secret,
            "HURON_WEB_SESSION_PROVIDER": "memory",
            "HURON_WEB_DOCS_DIR": str(ROOT / "web/docs-site/dist"),
        }
        with run_service(["node", "web/build/index.js"], env, f"http://127.0.0.1:{port}/login"):
            yield

    @contextmanager
    def account(self, user: str) -> Generator[httpx.Client]:
        """Authenticate via PKCE. Check the account derived from the original issuer and subject."""
        self.cli("login", "--browser", login=user)
        state = StateDir(self.work / "huron")
        try:
            me = json.loads(self.cli("whoami"))
            expected = CompanyIdentity(self.ids[user], user, user, self.issuer)
            assert me["authorization_mode"] == "oidc_groups"
            assert me["user_id"] == str(expected.user_id)
            assert me["subject"] == user and me["groups"] == [GROUPS[user]]
            assert "polaris" in json.loads(self.cli("get", "capabilities"))["modules"]
            session = state.read_tokens()
            assert session is not None
            headers = {"Authorization": f"Bearer {session.huron_token}"}
            with httpx.Client(
                base_url=self.base + "/api/v1/", headers=headers, trust_env=False, timeout=15
            ) as client:
                yield client
        finally:
            self.cli("logout")
            assert state.read_tokens() is None

    def cli(self, *args: str, login: str | None = None, expect: ExitCode = ExitCode.OK) -> bytes:
        """Use the real CLI entry point. Its browser helper reads credentials on stdin."""
        env = {
            **_environment(),
            "XDG_CONFIG_HOME": str(self.work),
            "XDG_STATE_HOME": str(self.work),
            "HURON_API_URL": self.base,
            "HURON_ISSUER": self.issuer,
            "BROWSER": " ".join([*BROWSER, "%s"]),
        }
        entry = "from huron.applications.cli.main import main; main()"
        result = subprocess.run(
            [sys.executable, "-c", entry, "-o", "json", *args],
            env=env,
            cwd=ROOT,
            input=self._credentials(login) if login else b"",
            capture_output=True,
            timeout=60,
        )
        if result.returncode != expect:
            raise RuntimeError(f"CLI {args[0]} exited with {result.returncode}, expected {expect}")
        return result.stdout

    def browse(self, user: str) -> None:
        """Sign in and check native lists, details and sign-out in a fresh Chromium process."""
        subprocess.run(
            BROWSER,
            input=self._credentials(user),
            cwd=ROOT,
            env=_environment(),
            check=True,
            timeout=60,
        )

    def _credentials(self, user: str) -> bytes:
        return json.dumps(
            {
                "user": user,
                "password": self.passwords[user],
                "issuer": self.issuer,
                "origin": self.origin,
            }
        ).encode()


@contextmanager
def company(stack: PolarisStack, *, tools: bool = False) -> Generator[Pilot]:
    """Import a fresh realm with no sample accounts, mounted from a private temporary directory."""
    if not tools and not (ROOT / "web/build/index.js").is_file():
        raise RuntimeError("Build the web application before running the discovery pilot.")
    with TemporaryDirectory() as work:
        pilot = Pilot(stack, Path(work), tools=tools)
        realm = pilot.work / "company-realm.json"
        realm.write_text(json.dumps(_realm(pilot)))
        realm.chmod(0o644)  # Container UID needs read access. The parent is mode 0700.
        container = _docker(
            "run",
            "-d",
            "--rm",
            "--pull=never",
            "-p",
            "127.0.0.1::8080",
            "-v",
            f"{realm}:/opt/keycloak/data/import/{realm.name}:ro",
            KEYCLOAK,
            "start-dev",
            "--import-realm",
        )
        try:
            pilot.issuer = "http://" + _docker("port", container, "8080/tcp") + "/realms/company"
            _ready(pilot.issuer + "/.well-known/openid-configuration")
            yield pilot
        finally:
            _docker("stop", "-t", "5", container)


def free_port() -> int:
    """Pick an ephemeral loopback port for a subprocess."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@contextmanager
def run_service(
    command: list[str], env: dict[str, str], url: str, *, status: int = 200, cwd: Path = ROOT
) -> Generator[None]:
    """Start an isolated test service until the caller leaves its context."""
    with subprocess.Popen(
        command,
        cwd=cwd,
        env={**_environment(), **env},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    ) as process:
        try:
            _ready(url, process, status=status)
            yield
        finally:
            process.terminate()
            try:
                process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                process.kill()


def _realm(pilot: Pilot) -> dict[str, object]:
    realm = dict(json.loads((ROOT / "scripts/keycloak/company-realm.json").read_text()))
    realm["groups"] = [{"name": group} for group in pilot.groups.values()]
    realm["users"] = [
        {
            "id": pilot.ids[user],
            "username": user,
            "enabled": True,
            "groups": ["/" + group],
            "firstName": "Pilot",
            "lastName": user,
            "email": user + "@example.org",
            "emailVerified": True,
            "credentials": [
                {"type": "password", "value": pilot.passwords[user], "temporary": False}
            ],
        }
        for user, group in pilot.groups.items()
    ]
    for client in realm["clients"]:
        client["protocolMappers"].append(
            {
                "name": "groups",
                "protocol": "openid-connect",
                "protocolMapper": "oidc-group-membership-mapper",
                "config": {
                    "claim.name": "groups",
                    "full.path": "false",
                    "id.token.claim": "true",
                    "access.token.claim": "false",
                    "userinfo.token.claim": "false",
                },
            }
        )
        if client["clientId"] == "huron-web":
            client.update(
                secret=pilot.secret,
                redirectUris=[pilot.origin + "/auth/callback"],
                webOrigins=[pilot.origin],
            )
            client["attributes"]["post.logout.redirect.uris"] = (
                pilot.origin + "/login?status=signed-out"
            )
    if pilot.tools:
        tool = copy.deepcopy(next(c for c in realm["clients"] if c["clientId"] == "huron-cli"))
        tool["clientId"] = TOOL_CLIENT
        for mapper in tool["protocolMappers"]:
            mapper["config"]["access.token.claim"] = "true"
            if mapper["name"] == "audience":
                mapper["config"]["included.client.audience"] = TOOL_CLIENT
        realm["clients"].append(tool)
    return realm


def _environment() -> dict[str, str]:
    return {
        "PATH": os.environ["PATH"],
        "HOME": os.environ["HOME"],
        "PYTHONPATH": str(ROOT / "src"),
        "PYTHONDONTWRITEBYTECODE": "1",
    }


def _docker(*args: str) -> str:
    return subprocess.check_output(["docker", *args], text=True, timeout=60).strip()


def _ready(url: str, process: subprocess.Popen[bytes] | None = None, *, status: int = 200) -> None:
    deadline = time.monotonic() + 90
    with httpx.Client(trust_env=False, timeout=2) as client:
        while time.monotonic() < deadline:
            if process and process.poll() is not None:
                break
            try:
                if client.get(url).status_code == status:
                    return
            except httpx.HTTPError:
                pass
            time.sleep(0.5)
    raise RuntimeError(f"Pilot service failed to start at {url}")
