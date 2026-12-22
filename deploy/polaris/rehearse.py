"""Rehearse a local logical restore without connecting the copies to any network."""

import os
import re
import subprocess
import tempfile
import time
from pathlib import Path

import yaml

LOCAL = Path(".local/datalake")
COMPOSE = ["docker", "compose", "-p", "datalake-local", "-f", str(LOCAL / "compose.yaml")]
KUBE = [
    "kubectl",
    "--kubeconfig",
    "../lakehouse/k8s/kubeconfig",
    "--context",
    "kind-lakehouse",
    "--request-timeout=60s",
    "-n",
    "lakehouse",
]
IMAGE = "sha256:8bca9649e52d948114ccc8164b55b7ab26b64e729893e420114bb5c87bf7c7cc"
SOURCE = "postgres"
RESTORER = "rehearsal_operator"


def main() -> None:
    """Read the site and verify three databases in two disposable, socket-only servers."""
    os.umask(0o077)
    endpoint = (
        _run(["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"])
        .decode()
        .strip()
    )
    if not endpoint.startswith("unix://") or os.environ.get("DOCKER_HOST", endpoint) != endpoint:
        raise SystemExit("Select the local Docker socket")
    kube_server = _run(
        [*KUBE, "config", "view", "--minify", "-o", "jsonpath={.clusters[0].cluster.server}"]
    )
    if not re.fullmatch(rb"https://127\.0\.0\.1:[0-9]+", kube_server):
        raise SystemExit("Expected a local Lakehouse cluster")
    config = yaml.safe_load((LOCAL / "huron.yaml").read_text())
    if (
        config["instance_id"] != "e6bea5c4-2ee9-491a-ab59-94bf9f087b59"
        or yaml.safe_load((LOCAL / "compose.yaml").read_text())["name"] != "datalake-local"
    ):
        raise SystemExit("Unexpected Compose installation")
    if (
        _run([*KUBE, "get", "svc", "web", "-o", "jsonpath={.spec.selector.app}"])
        != b"datalake-proxy"
    ):
        raise SystemExit("Unexpected Lakehouse entry point")
    parent = LOCAL / "backup"
    if (
        parent.resolve() != Path.cwd() / parent
        or parent.stat().st_uid != os.getuid()
        or parent.stat().st_mode & 0o077
    ):
        raise SystemExit("Use a private backup directory")
    output = Path(tempfile.mkdtemp(dir=parent, prefix="rehearsal-"))
    print("Private rehearsal reference:", output.name, flush=True)
    _verify(output, [*COMPOSE, "exec", "-T", "postgres"], ("huron", "keycloak"))
    _verify(output, [*KUBE, "exec", "deploy/postgres", "--"], ("POLARIS",))


def _run(args: list[str], data: bytes = b"") -> bytes:
    # Database errors can contain application data or a role's password verifier.
    return subprocess.run(args, input=data, capture_output=True, check=True, timeout=120).stdout


def _dump(server: list[str], database: str) -> bytes:
    return _run([*server, "pg_dump", "-U", SOURCE, "--create", database])


def _roles(server: list[str]) -> bytes:
    return _run([*server, "pg_dumpall", "-U", SOURCE, "--roles-only"])


def _role_statements(dump: bytes) -> list[bytes]:
    return [
        line
        for line in _normalized(dump).splitlines()
        if line
        and not line.startswith(b"--")
        and not line.startswith(
            (b"CREATE ROLE rehearsal_operator;", b"ALTER ROLE rehearsal_operator ")
        )
    ]


def _normalized(dump: bytes) -> bytes:
    # Restoring flattens the leading conjunction of four existing Huron checks.
    # Permit only these literal rewrites. Compare all COPY data byte for byte.
    expressions = {
        b"backend_bindings_target": (
            b"(octet_length(deployment) >= 1) AND (octet_length(deployment) <= 64)"
        ),
        b"provision_requests_revisions": (
            b"(binding_revision >= 1) AND (binding_revision <= '9007199254740991'::bigint)"
        ),
        b"provision_requests_ids": (
            b"('00000000-0000-0000-0000-000000000000'::uuid <> id) AND "
            b"('00000000-0000-0000-0000-000000000000'::uuid <> catalog_id)"
        ),
    }
    expressions[b"provision_requests_target"] = expressions[b"backend_bindings_target"]
    for name, expression in expressions.items():
        prefix = b"\n    CONSTRAINT ck_" + name + b" CHECK (("
        dump = dump.replace(
            prefix + b"(" + expression + b") AND ", prefix + expression + b" AND ", 1
        )
    # PostgreSQL generates fresh psql safety markers on every dump.
    return re.sub(rb"^\\(?:un)?restrict [A-Za-z0-9]+$", b"", dump, flags=re.MULTILINE)


def _verify(output: Path, server: list[str], databases: tuple[str, ...]) -> None:
    roles = _roles(server)
    (output / f"{databases[0]}-roles.sql").write_bytes(roles)
    for db in databases:
        (output / f"{db}.sql").write_bytes(_dump(server, db))

    container = (
        _run(
            [
                "docker",
                "run",
                "--pull=never",
                "--network=none",
                "--rm",
                "-d",
                "--tmpfs",
                "/var/lib/postgresql",
                "-e",
                "POSTGRES_USER=" + RESTORER,
                "-e",
                "POSTGRES_HOST_AUTH_METHOD=trust",
                IMAGE,
                "-c",
                "listen_addresses=",
            ]
        )
        .decode()
        .strip()
    )
    isolated = ["docker", "exec", "-i", container]
    try:
        sql = [*isolated, "psql", "-Xq", "-v", "ON_ERROR_STOP=1", "-U", RESTORER]
        for _ in range(40):
            # The entry point runs a temporary server before it execs postgres.
            if _run([*isolated, "cat", "/proc/1/comm"]).strip() == b"postgres":
                try:
                    _run([*sql, "postgres"], b"SELECT 1;")
                    break
                except subprocess.CalledProcessError:
                    pass
            time.sleep(0.5)
        else:
            raise SystemExit("Isolated PostgreSQL did not start")
        _run([*sql, "postgres"], roles)
        if _role_statements(roles) != _role_statements(_roles(isolated)):
            raise SystemExit("Restored roles differ")
        for db in databases:
            original = (output / f"{db}.sql").read_bytes()
            _run([*sql, "postgres"], original)
            restored = _dump(isolated, db)
            if _normalized(original) != _normalized(restored):
                (output / f"{db}-restored.sql").write_bytes(restored)
                raise SystemExit(f"{db}: restored dump differs")
            if _normalized(original) != _normalized(_dump(server, db)):
                raise SystemExit(f"{db}: source changed during rehearsal")
            _run(
                [*sql, db],
                b"BEGIN; CREATE TEMP TABLE probe (id int); INSERT INTO probe VALUES (1); ROLLBACK;",
            )
            print(f"{db}: matching restore, second source read and disposable write", flush=True)
        if _normalized(roles) != _normalized(_roles(server)):
            raise SystemExit("Source roles changed during rehearsal")
    finally:
        _run(["docker", "stop", "-t", "10", container])


if __name__ == "__main__":
    main()
