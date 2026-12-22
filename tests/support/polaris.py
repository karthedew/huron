"""Run the isolated Polaris companion services in a fresh Compose project."""

from __future__ import annotations

import asyncio
import json
import os
import re
import secrets
import subprocess
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

import asyncpg
import httpx
from alembic import command

from tests.support.postgres import alembic_config

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Iterator

COMPOSE = Path(__file__).resolve().parents[2] / "deploy" / "polaris" / "compose.yaml"
MANAGEMENT = "/api/management/v1"
SERVER = "lakehouse/polaris:generic-table"
ADMIN = "lakehouse/polaris-admin-tool:generic-table"
STORAGE = "rustfs/rustfs:1.0.0-beta.8"
STORAGE_ID = "df6c9c7205c6c4f600bd8c620846e2082bbdbedb1eb90c121f56fe661ec642d3"
IMAGES = {
    "postgres:18.6": "8bca9649e52d948114ccc8164b55b7ab26b64e729893e420114bb5c87bf7c7cc",
    SERVER: "3618400cc31287dd12528836c598979cfff07a382601338e3db19c9ec8f35670",
    ADMIN: "5e0278173a3655f3b203e6be84156017f79f2a238255503a06a8522281b8dc72",
}


@dataclass(frozen=True)
class PolarisLogin:
    """One disposable client and its requested role in the test realm."""

    role: str
    client_id: str
    client_secret: str = field(repr=False)


class PolarisStack:
    """A disposable PostgreSQL server and one local Polaris realm."""

    def __init__(
        self, directory: Path, *, vending_failure: bool = False, storage: bool = False
    ) -> None:
        self._override: tuple[str, ...] = ()
        if vending_failure or storage:
            overlay = "polaris-tools.yaml" if storage else "polaris-vending.yaml"
            self._override = ("--file", str(Path(__file__).with_name(overlay)))
        self._directory = directory
        self._address = ""
        self._project = "huron-polaris-" + secrets.token_hex(8)
        self._secret = {
            name: secrets.token_hex(24)
            for name in [
                "postgres",
                "huron_owner",
                "huron_runtime",
                "polaris_owner",
                "polaris_runtime",
                "root",
            ]
        }
        self._file("admin", self._secret["postgres"])
        self._file(
            "root",
            json.dumps({"HURON": {"client-id": "fixture", "client-secret": self._secret["root"]}}),
        )
        for role in ("owner", "runtime"):
            self._file(role, "quarkus.datasource.password=" + self._secret["polaris_" + role])
        if storage:
            key, secret = secrets.token_hex(10), secrets.token_hex(20)
            self._secret.update(storage_key=key, storage_secret=secret)
            self._file("storage.env", f"RUSTFS_ACCESS_KEY={key}\nRUSTFS_SECRET_KEY={secret}\n")
            self._file("provider.env", f"AWS_ACCESS_KEY_ID={key}\nAWS_SECRET_ACCESS_KEY={secret}\n")

    def compose(self, *args: str, database: str = "shared") -> str:
        """Run a command for this project without reading a developer environment file."""
        env = {
            **os.environ,
            "POLARIS_TEST_SECRETS": str(self._directory),
            "POLARIS_DATABASE": database,
        }
        result = subprocess.run(
            [
                "docker",
                "compose",
                "--project-name",
                self._project,
                "--env-file",
                "/dev/null",
                "--file",
                str(COMPOSE),
                *self._override,
                *args,
            ],
            capture_output=True,
            text=True,
            timeout=120,
            env=env,
        )
        if result.returncode:
            # Do not attach private startup logs or secrets to test failures.
            raise RuntimeError(f"Polaris fixture command {args[0]} failed ({result.returncode})")
        return result.stdout.strip()

    def dsn(self, role: str, database: str = "shared") -> str:
        """Return a database address for one isolated role."""
        if not self._address:
            self._address = self.compose("port", "db", "5432")
        return f"postgresql://{role}:{self._secret[role]}@{self._address}/{database}"

    def start(self, database: str = "shared") -> None:
        """Start only the runtime, including after a database restore."""
        self.compose(
            "up",
            "--detach",
            "--no-deps",
            "--wait",
            "--wait-timeout",
            "85",
            "polaris",
            database=database,
        )

    def stop(self) -> None:
        """Release all runtime connections before a backup."""
        self.compose("stop", "polaris")

    @property
    def endpoint(self) -> str:
        """Return the current loopback endpoint after any runtime recreation."""
        return "http://" + self.compose("port", "polaris", "8181")

    def storage_environment(self) -> dict[str, str]:
        """Pass only the disposable provider credentials to a local test server."""
        return {
            "AWS_ACCESS_KEY_ID": self._secret["storage_key"],
            "AWS_SECRET_ACCESS_KEY": self._secret["storage_secret"],
            "AWS_EC2_METADATA_DISABLED": "true",
            "AWS_REGION": "us-east-1",
        }

    async def prepare_decision_role(self) -> None:
        """Create a read-only role on this stack's database for the private listener."""
        password = secrets.token_hex(24)
        self._secret["huron_decisions"] = password
        async with self.connection("postgres") as db:
            await db.execute(f"create role huron_decisions login password '{password}'")
            await db.execute("""
                grant connect on database shared to huron_decisions;
                grant usage on schema huron to huron_decisions;
                grant select on huron.authorization_config,huron.grants,huron.user_grants,
                    huron.catalogs,huron.namespaces,huron.backend_bindings to huron_decisions
            """)

    def create_bucket(self, bucket: str) -> str:
        """Create an isolated bucket and return its loopback service endpoint."""
        endpoint = "http://" + self.compose("port", "storage", "9000")
        assert (
            object_status(
                endpoint + "/" + bucket + "/",
                "PUT",
                self._secret["storage_key"],
                self._secret["storage_secret"],
            )
            == 200
        )
        return endpoint

    @contextmanager
    def client(self, login: PolarisLogin | None = None) -> Iterator[httpx.Client]:
        """Connect to the temporary service after obtaining fresh fixture credentials."""
        if login is None:
            login = PolarisLogin("ALL", "fixture", self._secret["root"])
        with httpx.Client(
            base_url=self.endpoint, headers={"Polaris-Realm": "HURON"}, trust_env=False, timeout=15
        ) as client:
            response = client.post(
                "/api/catalog/v1/oauth/tokens",
                data={
                    "grant_type": "client_credentials",
                    "scope": f"PRINCIPAL_ROLE:{login.role}",
                    "client_id": login.client_id,
                    "client_secret": login.client_secret,
                },
            )
            response.raise_for_status()
            client.headers["Authorization"] = "Bearer " + response.json()["access_token"]
            yield client

    @asynccontextmanager
    async def connection(
        self, role: str, database: str = "shared"
    ) -> AsyncIterator[asyncpg.Connection]:
        """Open one connection and release it before the next migration or restart."""
        db = await asyncpg.connect(self.dsn(role, database))
        try:
            yield db
        finally:
            await db.close()

    def initialize(self) -> None:
        """Create the two installations. Each migration runs as its own schema owner."""
        asyncio.run(self._prepare("shared"))
        command.upgrade(alembic_config(self.dsn("huron_owner")), "head")
        self.compose("run", "--rm", "--no-deps", "bootstrap")
        asyncio.run(self._grant_runtime_access())

    def restore(self) -> None:
        """Restore the shared database into a fresh database with the same cluster roles."""
        address = urlsplit(self.dsn("postgres"))
        password_file = self._directory / "pgpass"
        password_file.touch(mode=0o600)
        password_file.write_text(
            f"127.0.0.1:{address.port}:*:postgres:{self._secret['postgres']}\n"
        )
        env = {
            "PATH": os.environ["PATH"],
            "PGHOST": "127.0.0.1",
            "PGPORT": str(address.port),
            "PGUSER": "postgres",
            "PGPASSFILE": str(password_file),
        }
        archive = self._directory / "shared.dump"
        toc = self._directory / "restore.list"
        subprocess.run(
            ["pg_dump", "-Fc", "-d", "shared", "-f", archive], env=env, check=True, timeout=60
        )
        asyncio.run(self._prepare("restored"))
        entries = subprocess.check_output(
            ["pg_restore", "-l", archive], env=env, text=True, timeout=10
        )
        # The prepared schema and extension already have the correct owner.
        toc.write_text(
            "".join(
                line
                for line in entries.splitlines(keepends=True)
                if " SCHEMA - huron " not in line and " EXTENSION - pg_trgm " not in line
            )
        )
        subprocess.run(
            ["pg_restore", "--exit-on-error", "-d", "restored", "-L", toc, archive],
            env=env,
            check=True,
            timeout=60,
        )

    async def _prepare(self, database: str) -> None:
        roles = ("huron_owner", "huron_runtime", "polaris_owner", "polaris_runtime")
        async with self.connection("postgres") as db:
            if database == "shared":
                for role in roles:
                    schema = role.split("_")[0]
                    # All names are constants. Generated passwords contain only hex digits.
                    await db.execute(
                        f"create role {role} login password '{self._secret[role]}';"
                        f"alter role {role} set search_path = {schema}"
                    )
            else:
                await db.execute("create database restored template template0")
        async with self.connection("postgres", database) as db:
            await db.execute(f"""
                revoke all on database {database} from public;
                revoke all on schema public from public;
                grant connect on database {database} to {", ".join(roles)};
                create schema huron authorization huron_owner;
                grant create on database {database} to huron_owner;
                set role huron_owner;
                create extension pg_trgm with schema huron;
                reset role
            """)
            if database == "shared":
                await db.execute("create schema polaris authorization polaris_owner")
            else:
                await db.execute("revoke create on database restored from huron_owner")

    async def _grant_runtime_access(self) -> None:
        async with self.connection("postgres") as db:
            await db.execute("revoke create on database shared from huron_owner")
            await db.execute("""
                grant usage on schema huron to huron_runtime;
                grant usage on all sequences in schema huron to huron_runtime;
                grant select,insert,update(state,observed) on huron.provision_requests
                    to huron_runtime;
                grant select,insert on huron.schemas,huron.users,huron.audit,huron.assets,
                    huron.concept_maps,huron.relationships to huron_runtime;
                grant select,insert,update on huron.authorization_config,huron.backend_bindings,
                    huron.directories,huron.search_revisions,huron.signing_keys to huron_runtime;
                grant select,insert,delete on huron.grants,huron.user_grants,
                    huron.search_documents to huron_runtime;
                grant select on huron.asset_search,huron.collection_search,
                    huron.asset_projection,huron.collection_projection to huron_runtime;
                grant select,insert,update,delete on huron.search_pending to huron_runtime;
                grant select,insert,update,delete on huron.organizations,huron.catalogs,
                    huron.namespaces,huron.collections,huron.search_jobs to huron_runtime;

                grant usage on schema polaris to polaris_runtime;
                grant usage on all sequences in schema polaris to polaris_runtime;
                grant select on polaris.version to polaris_runtime;
                grant select,insert,update,delete on polaris.entities,polaris.grant_records,
                    polaris.principal_authentication_data,polaris.policy_mapping_record,
                    polaris.events,polaris.scan_metrics_report,polaris.commit_metrics_report
                    to polaris_runtime
            """)

    def _file(self, name: str, body: str) -> None:
        path = self._directory / name
        path.write_text(body)
        # The host directory is private. Compose mounts a single file for each container user.
        path.chmod(0o444)


@contextmanager
def polaris_stack(
    *, vending_failure: bool = False, storage: bool = False
) -> Iterator[PolarisStack]:
    """Start both installations and remove all project volumes and secrets on exit."""
    endpoint = subprocess.check_output(
        ["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"],
        text=True,
        timeout=10,
    ).strip()
    if not endpoint.startswith("unix://") or not os.getenv("DOCKER_HOST", endpoint).startswith(
        "unix://"
    ):
        raise RuntimeError("Run the Polaris fixture with a local Docker socket")
    images = {**IMAGES, STORAGE: STORAGE_ID} if storage else IMAGES
    for image, image_id in images.items():
        actual = subprocess.check_output(
            ["docker", "image", "inspect", "--format", "{{.Id}}", image], text=True, timeout=20
        ).strip()
        if actual != "sha256:" + image_id:
            raise RuntimeError(f"Unexpected image for {image}")
    with TemporaryDirectory(prefix="huron-polaris-") as private:
        stack = PolarisStack(Path(private), vending_failure=vending_failure, storage=storage)
        try:
            services = ["db", "storage"] if storage else ["db"]
            stack.compose("up", "--detach", "--wait", "--wait-timeout", "60", *services)
            stack.initialize()
            stack.start()
            yield stack
        finally:
            stack.compose("down", "--volumes", "--timeout", "8")


def object_status(url: str, method: str, key: str, secret: str, token: str | None = None) -> int:
    """Sign a local storage request without exposing any credential in process arguments."""
    assert urlsplit(url).hostname == "127.0.0.1"
    config = "user = " + json.dumps(f"{key}:{secret}") + "\n"
    if token:
        config += "header = " + json.dumps("x-amz-security-token: " + token) + "\n"
    args = [
        "curl",
        "-q",
        "--config",
        "-",
        "--noproxy",
        "*",
        "--silent",
        "--max-time",
        "8",
        "--aws-sigv4",
        "aws:amz:us-east-1:s3",
        "--request",
        method,
        "--write-out",
        "%{http_code}",
    ]
    if method == "PUT" and token:
        args += ["--data-binary", "fixture measurement"]
    response = subprocess.check_output([*args, url], input=config, text=True, timeout=10)
    status = int(response[-3:])
    if status == 400:
        error = re.search(r"<Code>([A-Za-z]+)</Code>", response)
        code = error.group(1) if error else None
        assert code == "InvalidRequest", f"Unexpected S3 code {code}"
    return status


def create_native_catalog(root: httpx.Client, name: str) -> None:
    """Give the test catalog a new directory on the disposable volume."""
    base = f"file:///home/polaris/{name}"
    catalog = {
        "name": name,
        "type": "INTERNAL",
        "properties": {"default-base-location": base},
        "storageConfigInfo": {"storageType": "FILE", "allowedLocations": [base]},
    }
    root.post(f"{MANAGEMENT}/catalogs", json={"catalog": catalog}).raise_for_status()


def create_principal(root: httpx.Client, name: str) -> PolarisLogin:
    """Create a client with one empty principal role."""
    path = f"{MANAGEMENT}/principals"
    created = root.post(path, json={"principal": {"name": name}}).raise_for_status()
    credentials = created.json()["credentials"]
    assign_principal_role(root, name, name)
    return PolarisLogin(name, credentials["clientId"], credentials["clientSecret"])


def assign_principal_role(root: httpx.Client, principal: str, name: str) -> None:
    """Give an existing principal a new role it can select independently."""
    role = {"principalRole": {"name": name}}
    root.post(f"{MANAGEMENT}/principal-roles", json=role).raise_for_status()
    root.put(f"{MANAGEMENT}/principals/{principal}/principal-roles", json=role).raise_for_status()


def grant_native_access(
    root: httpx.Client, principal: PolarisLogin, catalog: str, grants: list[dict[str, object]]
) -> None:
    """Add a catalog role to the principal with only the requested grants."""
    path = f"{MANAGEMENT}/catalogs/{catalog}/catalog-roles"
    assignment = f"{MANAGEMENT}/principal-roles/{principal.role}/catalog-roles/{catalog}"
    role = {"catalogRole": {"name": principal.role}}
    root.post(path, json=role).raise_for_status()
    root.put(assignment, json=role).raise_for_status()
    for grant in grants:
        root.put(f"{path}/{principal.role}/grants", json={"grant": grant}).raise_for_status()
