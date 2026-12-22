"""Run the Huron-enabled Polaris fork and decision service on private loopback ports."""

import asyncio
import json
import os
import secrets
import sys
import time
from collections.abc import Generator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from uuid import uuid4

import httpx

from huron.applications.polaris.access import S3Lease
from tests.support.polaris import PolarisLogin, create_principal, grant_native_access, object_status
from tests.support.polaris_pilot import GROUPS, TOOL_CLIENT, Pilot, free_port, run_service
from tests.support.polaris_tools import BUCKET, create_s3_catalog

REPOS = "/api/catalog/polaris/v1/sky/namespaces/lab/icechunk-repositories"
DETAIL = REPOS + "/grid"
PREFIX = f"s3://{BUCKET}/sky/lab/grid/"
GRANTS = "organizations/earth/grants/"
REALM = {"Polaris-Realm": "HURON"}


class Tool:
    """An engine client that supplies a company access token only to Polaris."""

    def __init__(self, client: httpx.Client, write: bool) -> None:
        self.client = client
        self.mode = "read-write" if write else "read"

    async def issue(self) -> S3Lease:
        """Check the exact registration prefix and original provider lifetime."""
        return self._lease(self._request(False))

    async def renew(self, lease: S3Lease) -> S3Lease:
        """Renew only a current lease from this session."""
        if lease._session is not self or lease.expires_at_ms <= time.time() * 1000:
            raise RuntimeError("Renewal outside the original session")
        return self._lease(self._request(True))

    def assert_denied(self) -> None:
        """Require denial at both credential endpoints."""
        for refresh in (False, True):
            response = self._request(refresh)
            assert response.status_code == 403
            if "storage-access-configs" in response.text:
                raise AssertionError("The denied request contained storage credentials")

    def _request(self, refresh: bool) -> httpx.Response:
        headers = {"Polaris-Icechunk-Repository-Access-Delegation": "vended-credentials"}
        return self.client.get(
            DETAIL + ("/credentials" if refresh else ""),
            headers={} if refresh else headers,
            params={"access-mode": self.mode},
        )

    def _lease(self, response: httpx.Response) -> S3Lease:
        grants = response.raise_for_status().json()["storage-access-configs"]
        if len(grants) != 1 or grants[0]["prefix"] != PREFIX:
            raise AssertionError("Unexpected storage scope")
        keys = grants[0]["config"]
        expires = int(keys["s3.session-token-expires-at-ms"])
        assert 0 < expires - time.time() * 1000 <= 12000
        return S3Lease(
            keys["s3.access-key-id"],
            keys["s3.secret-access-key"],
            keys["s3.session-token"],
            expires,
            PREFIX,
            self,
        )


class Adapter:
    """Keep the operator, reader, tools and decision listener on distinct credentials."""

    def __init__(self, pilot: Pilot) -> None:
        self.pilot = pilot
        self.storage = pilot.stack.create_bucket(BUCKET)
        self.native = f"http://127.0.0.1:{free_port()}"
        self.management = f"http://127.0.0.1:{free_port()}"
        self.listener = f"http://127.0.0.1:{free_port()}"
        self.secret = secrets.token_hex(32)
        self.bootstrap = secrets.token_hex(32)
        self.approvals = pilot.work / "decisions.json"
        self.stack = ExitStack()

    @contextmanager
    def services(self) -> Generator[None]:
        """Create a separate registration, metadata principal, Huron binding and role mapping."""
        asyncio.run(self.pilot.stack.prepare_decision_role())
        with self.stack:
            self.stack.enter_context(
                run_service(
                    _command(),
                    self._environment(),
                    self.management + "/q/health/ready",
                    cwd=self.pilot.work,
                )
            )
            self.operator = self._operator()
            create_s3_catalog(self.operator, "sky", self.storage, internal=self.storage)
            self.original = self._register()
            metadata = _reader(self.operator)
            with self.pilot.api():
                self.admin = self._account("admin")
                profile = self._bind(metadata)
            self.stack.enter_context(self.pilot.api(profile, metadata.client_secret))
            self.reader = self._account("reader")
            yield

    @contextmanager
    def decisions(self) -> Generator[None]:
        """Start a fresh private listener with the read-only database role and original pins."""
        command = [
            sys.executable,
            "-m",
            "uvicorn",
            "huron.applications.decisions:create_app",
            "--factory",
            "--no-access-log",
            "--no-proxy-headers",
            "--port",
            self.listener.rsplit(":", 1)[1],
        ]
        env = self.pilot.settings("huron_decisions")
        env.update(HURON_DECISION_SECRET=self.secret, HURON_DECISION_FILE=str(self.approvals))
        with run_service(command, env, self.listener, status=404):
            yield

    def tool(self, user: str, *, write: bool = False) -> Tool:
        """Use a dedicated audience for the tool's signed bearer."""
        return Tool(self._client(self.native, self._company_token(user, TOOL_CLIENT)), write)

    def discover(self) -> httpx.Response:
        """Use the Reader's original API login even after revocation."""
        return self.reader.get("catalogs/sky/native?kind=icechunk&path=lab")

    def revoke_reader(self) -> None:
        """Remove the only effective Reader grant without changing the signed claims."""
        self.admin.put(
            GRANTS + "reader",
            json={
                "ldap_groups": [],
                "previous_groups": [GROUPS["reader"]],
            },
        ).raise_for_status()

    def replace_registration(self, *, moved: bool) -> None:
        """Reuse the name at the original or a different prefix, retaining the old approval."""
        self.operator.delete(DETAIL).raise_for_status()
        location = PREFIX.rstrip("/") + "-moved/" if moved else PREFIX
        assert self._register(location) != self.original

    def sample(self, lease: S3Lease, method: str = "GET", *, sibling: bool = False) -> int:
        """Try one storage operation on the registered or an adjacent prefix."""
        name = "grid-other" if sibling else "grid"
        return object_status(
            f"{self.storage}/{BUCKET}/sky/lab/{name}/sample",
            method,
            lease.access_key_id,
            lease.secret_access_key,
            lease.session_token,
        )

    def _environment(self) -> dict[str, str]:
        return {
            **self.pilot.stack.storage_environment(),
            "AWS_ENDPOINT_URL_STS": self.storage,
            "POLARIS_BOOTSTRAP_CREDENTIALS": "HURON,trial," + self.bootstrap,
            "POLARIS_HURON_DECISION_SECRET": self.secret,
            "POLARIS_HURON_DECISION_URL": self.listener + "/private/v1/decisions",
            "POLARIS_AUTHORIZATION_TYPE": "huron",
            "POLARIS_AUTHENTICATION_TYPE": "mixed",
            "POLARIS_AUTHENTICATION_CREDENTIAL_MODE": "external",
            "POLARIS_OIDC_PRINCIPAL_MAPPER_NAME_CLAIM_PATH": "sub",
            "POLARIS_REALM_CONTEXT_REALMS": "HURON",
            "POLARIS_REALM_CONTEXT_REQUIRE_HEADER": "true",
            "POLARIS_PERSISTENCE_TYPE": "in-memory",
            "POLARIS_SECRETS_MANAGER_TYPE": "in-memory",
            "QUARKUS_HTTP_HOST": "127.0.0.1",
            "QUARKUS_HTTP_PORT": self.native.rsplit(":", 1)[1],
            "QUARKUS_MANAGEMENT_HOST": "127.0.0.1",
            "QUARKUS_MANAGEMENT_PORT": self.management.rsplit(":", 1)[1],
            "QUARKUS_HTTP_ACCESS_LOG_ENABLED": "false",
            "QUARKUS_LOG_FILE_ENABLED": "false",
            "QUARKUS_OIDC_TENANT_ENABLED": "true",
            "QUARKUS_OIDC_AUTH_SERVER_URL": self.pilot.issuer,
            "QUARKUS_OIDC_TOKEN_ISSUER": self.pilot.issuer,
            "QUARKUS_OIDC_CLIENT_ID": TOOL_CLIENT,
            "QUARKUS_OIDC_TOKEN_AUDIENCE": TOOL_CLIENT,
        }

    def _operator(self) -> httpx.Client:
        auth = httpx.post(
            self.native + "/api/catalog/v1/oauth/tokens",
            headers=REALM,
            data={
                "client_id": "trial",
                "client_secret": self.bootstrap,
                "scope": "PRINCIPAL_ROLE:ALL",
                "grant_type": "client_credentials",
            },
            trust_env=False,
            timeout=15,
        )
        return self._client(self.native, auth.raise_for_status().json()["access_token"])

    def _company_token(self, user: str, client: str) -> str:
        result = httpx.post(
            self.pilot.issuer + "/protocol/openid-connect/token",
            data={
                "client_id": client,
                "grant_type": "password",
                "scope": "openid profile email",
                "username": user,
                "password": self.pilot.passwords[user],
            },
            trust_env=False,
            timeout=15,
        )
        key = "access_token" if client == TOOL_CLIENT else "id_token"
        return str(result.raise_for_status().json()[key])

    def _account(self, user: str) -> httpx.Client:
        base = self.pilot.base + "/api/v1/"
        exchange = httpx.post(
            base + "auth/exchange",
            json={"company_token": self._company_token(user, "huron-cli")},
            trust_env=False,
            timeout=15,
        )
        return self._client(base, exchange.raise_for_status().json()["huron_token"])

    def _client(self, base: str, token: str) -> httpx.Client:
        headers = {"Authorization": "Bearer " + token}
        if base == self.native:
            headers.update(REALM)
        return self.stack.enter_context(
            httpx.Client(
                base_url=base,
                headers=headers,
                trust_env=False,
                timeout=15,
            )
        )

    def _register(self, location: str = PREFIX) -> str:
        body = {"name": "grid", "location": location, "properties": {}}
        self.operator.post(REPOS, json=body).raise_for_status()
        record = self.operator.get(DETAIL).raise_for_status()
        assert record.json()["repository"]["location"] == location
        return record.headers["Polaris-Icechunk-Registration-Id"]

    def _bind(self, metadata: PolarisLogin) -> dict[str, object]:
        self.admin.post("organizations", json={"name": "earth"}).raise_for_status()
        for role, user in (("reader", "reader"), ("contributor", "writer")):
            self.admin.put(GRANTS + role, json={"ldap_groups": [GROUPS[user]]}).raise_for_status()
        cat = self.admin.post(
            "organizations/earth/catalogs",
            json={
                "name": "sky",
                "backend": "polaris",
            },
        ).raise_for_status()
        ns = self.admin.post(
            "catalogs/sky/namespaces",
            json={
                "name": "lab",
                "backend": "polaris",
            },
        ).raise_for_status()
        root = {"deployment": "trial", "realm": "HURON", "catalog": "sky", "identity": str(uuid4())}
        child = {"namespace": ["lab"], "identity": str(uuid4())}
        for scope, target in (
            ("", {**root, "namespace": []}),
            ("/namespaces/lab", {**root, **child}),
        ):
            path = "catalogs/sky" + scope + "/binding"
            tag = self.admin.get(path).raise_for_status().headers["etag"]
            self.admin.put(path, headers={"If-Match": tag}, json=target).raise_for_status()
        tag = (
            self.admin.get("catalogs/sky/namespaces/lab/binding").raise_for_status().headers["etag"]
        )
        self.approvals.write_text(
            json.dumps(
                {
                    "instance_id": self.pilot.instance,
                    "deployment": "trial",
                    "audience": TOOL_CLIENT,
                    "client_ids": [TOOL_CLIENT],
                    "registrations": [
                        {
                            "realm": "HURON",
                            "catalog": "sky",
                            "namespace": ["lab"],
                            "name": "grid",
                            "format": "icechunk",
                            "registration_id": self.original,
                            "table_uuid": None,
                            "location": PREFIX,
                            "binding_fingerprint": tag.strip('"'),
                        }
                    ],
                }
            )
        )
        return {
            **root,
            "catalog_id": cat.json()["id"],
            "endpoint": self.native,
            "role": metadata.role,
            "client_id": metadata.client_id,
            "client_secret_env": "HURON_POLARIS_READER_TRIAL",
            "namespaces": [{**child, "namespace_id": ns.json()["id"], "icechunk": ["grid"]}],
        }


def _reader(root: httpx.Client) -> PolarisLogin:
    login = create_principal(root, "metadata")
    namespace = {"type": "namespace", "namespace": ["lab"]}
    grant_native_access(
        root,
        login,
        "sky",
        [
            {"type": "catalog", "privilege": "NAMESPACE_LIST"},
            {**namespace, "privilege": "TABLE_LIST"},
            {**namespace, "privilege": "NAMESPACE_READ_PROPERTIES"},
            {
                "type": "table",
                "namespace": ["lab"],
                "tableName": "grid",
                "privilege": "TABLE_READ_PROPERTIES",
            },
        ],
    )
    return login


def _command() -> list[str]:
    return [
        str(Path(os.environ["JAVA_HOME"]) / "bin/java"),
        '-Dpolaris.features."ENABLE_ICECHUNK_REPOSITORIES"=true',
        '-Dpolaris.features."ENFORCE_CATALOG_CONFIG_AUTHORIZATION"=true',
        '-Dpolaris.features."SUPPORTED_CATALOG_STORAGE_TYPES"=["S3"]',
        '-Dpolaris.features."SKIP_CREDENTIAL_SUBSCOPING_INDIRECTION"=false',
        '-Dpolaris.features."STORAGE_CREDENTIAL_DURATION_SECONDS"=12',
        '-Dpolaris.features."STORAGE_CREDENTIAL_CACHE_DURATION_SECONDS"=0',
        '-Dpolaris.features."INCLUDE_PRINCIPAL_NAME_IN_SUBSCOPED_CREDENTIAL"=true',
        "-Dpolaris.readiness.ignore-severe-issues=true",
        "-jar",
        str(Path(os.environ["HURON_TEST_POLARIS_JAR"]).resolve(strict=True)),
    ]
