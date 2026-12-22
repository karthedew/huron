"""Render the deployment examples offline and verify rollout and isolation constraints."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest.mock import patch

import yaml

from huron.applications.api.settings import Settings

ROOT = Path(__file__).resolve().parents[1]
CHART = "deploy/helm/huron"
SITE = ["-f", "deploy/huron.example.yaml"]
BASE = ["-f", f"{CHART}/ci/example-values.yaml"]
SCALED = [*BASE, "-f", f"{CHART}/ci/scaled-values.yaml"]
MONITORED = ["-f", "deploy/presets/full.yaml", *SCALED]
MEMORY = [*BASE, "--set", "config.store=memory,replicaCount=1,migrate.enabled=false"]


def main() -> None:
    """Exercise each deployment target and reject invalid combinations."""
    _development_databases()
    _argocd()
    _trust_bundle()
    _metrics()
    _telemetry()
    with TemporaryDirectory() as directory:
        _standalone(Path(directory))
        _presets(Path(directory))
        _guides(Path(directory))
    _site("Route", SITE, "Datalake", "/groups")
    _, polaris = _check(
        _run(
            "helm",
            "template",
            "huron",
            CHART,
            *SITE,
            "--set",
            "config.polaris_enabled=true,config.filesystem_enabled=false",
        ),
        {"api", "web"},
        scaled=False,
    )
    assert polaris.polaris_enabled and polaris.filesystem_enabled is False
    assert not polaris.polaris_provisioning_enabled
    assert not polaris.active_raw_profiles
    _, provisioning = _check(
        _run(
            "helm",
            "template",
            "huron",
            CHART,
            *SITE,
            "--set",
            "config.polaris_enabled=true,config.polaris_provisioning_enabled=true",
        ),
        {"api", "web"},
        scaled=False,
    )
    assert provisioning.polaris_enabled and provisioning.polaris_provisioning_enabled
    _site(
        "Ingress",
        [
            *SITE,
            "-f",
            "deploy/kubernetes.yaml",
            "--set-string",
            "config.datalake_name= Polar Lake ,config.groups_pointer=/company/teams~1lake",
        ],
        "Polar Lake",
        "/company/teams~1lake",
    )
    for options, components in (
        ([*BASE, "--set", "web.enabled=false"], {"api"}),
        (BASE, {"api", "web"}),
        (MEMORY, {"api", "web"}),
        (SCALED, {"api", "web", "worker"}),
    ):
        _run("helm", "lint", CHART, *options)
        _check(
            _run("helm", "template", "huron", CHART, *options),
            components,
            options == SCALED,
            memory=options == MEMORY,
        )
    _check(
        _run(
            "helm",
            "template",
            "huron",
            CHART,
            *SCALED,
            "--set",
            "config.pool_min_size=8,database.maxConnections=118",
            "--set-json",
            "config.pool_acquire_timeout_seconds=0.25",
        ),
        {"api", "web", "worker"},
        scaled=True,
        pool_min_size=8,
        pool_acquire_timeout_seconds=0.25,
    )
    for path, components in (
        ("openshift", {"api"}),
        ("overlays/scaled", {"api", "web"}),
        ("overlays/hybrid", {"api", "web", "worker"}),
    ):
        _check(_run("kubectl", "kustomize", f"deploy/{path}"), components, "web" in components)
    shared = "web.sessions.provider=valkey,web.sessions.existingSecret=huron-sessions"
    for options, override, message in (
        (SITE, "config.groups_pointer=/bad~x", "groups_pointer"),
        (SITE, "config.group_directory_url=https://groups.example.org", "group_directory_url"),
        (SITE, "config.platform_admin_group=", "platform_admin_group"),
        (SITE, "config.authorization_revision=0", "authorization_revision"),
        (SITE, "config.authorization_revision=9007199254740992", "authorization_revision"),
        (SITE, "config.authorization_revision=true", "authorization_revision"),
        (SITE, "config.filesystem_enabled=true", "raw_profiles"),
        (SITE, "config.polaris_enabled=invalid", "polaris_enabled"),
        (SITE, "config.polaris_provisioning_enabled=invalid", "polaris_provisioning_enabled"),
        (SITE, "web.extraEnv[0].name=huron_polaris_provisioning_enabled", "is reserved"),
        (SITE, "extraEnv[0].name=HURON_PROVISION_CLIENT_SECRET", "separate worker"),
        (SITE, "web.extraEnv[0].name=huron_provision_client_secret", "separate worker"),
        (SITE, "config.authorization_mode=directory", "groups_pointer"),
        (SITE, "web.oidc.clientId=unlisted", "company_client_ids"),
        (SITE, "web.oidc.clientSecret=inline", "clientSecret"),
        (SITE, "trustBundle.postgres=true", "trustBundle.existingConfigMap"),
        (SITE, "config.datalake_name= ", "datalake_name"),
        (SITE, "config.datalake_name=<title>", "datalake_name"),
        (SITE, "config.datalake_name=" + "a" * 81, "datalake_name"),
        (SITE, "web.extraEnv[0].name=PUBLIC_DATALAKE_NAME", "is reserved"),
        (SITE, "config.log_format=text", "log_format"),
        (SITE, "extraEnv[0].name=HURON_TELEMETRY_ENABLED", "is reserved"),
        (SITE, "telemetry.traces=true", "telemetry.endpoint"),
        (
            SITE,
            "telemetry.logs=true,telemetry.endpoint=https://otel,config.log_format=console",
            "config.log_format",
        ),
        (MONITORED, "telemetry.headersSecret=otel-auth", "https"),
        (MONITORED, "telemetry.sampleRatio=-1", "sampleRatio"),
        (MONITORED, "telemetry.sampleRatio=2", "sampleRatio"),
        (MONITORED, "extraEnv[0].name=otel_exporter_otlp_endpoint", "is reserved"),
        (MONITORED, "extraEnv[0].name=HURON_LOG_FORMAT", "is reserved"),
        (MONITORED, "extraEnv[0].name=HURON_METRICS_TOKEN", "is reserved"),
        (MONITORED, "web.extraEnv[0].name=HURON_WEB_METRICS_TOKEN", "is reserved"),
        (SITE, "extraEnv[0].name=OTEL_EXPORTER_OTLP_HEADERS,extraEnv[0].value=x", "a Secret"),
        (SITE, r"podLabels.huron\.io/metrics=true", "huron.io/metrics"),
        *[
            (MONITORED, f"telemetry.endpoint={url}", "endpoint")
            for url in (
                "grpc://otel",
                "https://x@otel",
                "http://otel:65536",
                "https://otel/path",
                "http://otel?query",
                "https://otel#x",
            )
        ],
        (BASE, "web.replicaCount=2", "web.sessions.provider"),
        (BASE, "web.autoscaling.enabled=true", "web.sessions.provider"),
        (BASE, "autoscaling.enabled=true", "database.maxConnections"),
        (BASE, "config.cache.provider=valkey", "cacheSecret"),
        (BASE, "worker.enabled=true", "config.search.ranking"),
        (BASE, "config.cache_url=redis://placeholder", "cache_url"),
        (BASE, "config.search.ranking=hybrid", "config.search.endpoint"),
        (BASE, "extraEnv[0].name=HURON_CACHE_URL,extraEnv[0].value=inline", "a Secret"),
        (BASE, "extraEnv[0].name=huron_cache_url,extraEnv[0].value=inline", "a Secret"),
        (
            BASE,
            "extraEnv[0].name=HURON_POLARIS_READER_SOLAR,extraEnv[0].value=x",
            "a Secret",
        ),
        (BASE, "extraEnv[0].name=huron_reader_solar,extraEnv[0].value=x", "a Secret"),
        (
            BASE,
            "extraEnv[0].name=HURON_POLARIS_READER_SOLAR,"
            "extraEnv[0].valueFrom.configMapKeyRef.name=reader",
            "a Secret",
        ),
        (
            BASE,
            "web.extraEnv[0].name=HURON_POLARIS_READER_SOLAR,"
            "web.extraEnv[0].valueFrom.secretKeyRef.name=reader",
            "API only",
        ),
        (BASE, "config.polaris_readers[0].client_secret=x", "client_secret"),
        (BASE, "config.search.endpoint=https://user@host", "endpoint"),
        (BASE, "config.pool_min_size=0", "pool_min_size"),
        (BASE, "config.pool_acquire_timeout_seconds=0", "pool_acquire_timeout_seconds"),
        (BASE, "config.pool_acquire_timeout_seconds=-1", "pool_acquire_timeout_seconds"),
        (BASE, "config.pool_acquire_timeout_seconds=NaN", "pool_acquire_timeout_seconds"),
        (SCALED, "config.pool_min_size=9", "must not exceed config.pool_size"),
        (MEMORY, "replicaCount=2", "PostgreSQL for multiple API pods"),
        (MEMORY, f"{shared},web.replicaCount=2", "PostgreSQL for multiple web pods"),
        (MEMORY, f"{shared},web.autoscaling.enabled=true", "PostgreSQL for multiple web pods"),
        (SCALED, "database.maxConnections=117", "118 connections"),
        (SCALED, "web.autoscaling.minReplicas=9", "minReplicas"),
        (SCALED, "web.sessions.existingSecret=huron-cache", "separate Secrets"),
        (SCALED, "web.extraEnv[0].name=HURON_WEB_SESSION_PROVIDER", "web.sessions"),
        (SCALED, "web.extraEnv[0].name=huron_web_session_provider", "web.sessions"),
        (SCALED, "web.sessions.timeoutMs=600001", "timeoutMs"),
    ):
        output = _run("helm", "template", "huron", CHART, *options, "--set", override, reject=True)
        assert message in output, output
    for key in (
        "HURON_POOL_SIZE",
        "HURON_POOL_MIN_SIZE",
        "HURON_POOL_ACQUIRE_TIMEOUT_SECONDS",
        "HURON_STORE",
        "HURON_FILESYSTEM_ENABLED",
        "HURON_RAW_PROFILES",
        "HURON_POLARIS_ENABLED",
        "HURON_POLARIS_PROVISIONING_ENABLED",
        "HURON_POLARIS_READERS",
        "HURON_CONFIG_FILE",
        "HURON_DATALAKE_NAME",
        "WEB_CONCURRENCY",
        "UVICORN_WORKERS",
    ):
        for name in (key, key.lower()):
            for options in (MEMORY, SCALED):
                output = _run(
                    "helm",
                    "template",
                    "huron",
                    CHART,
                    *options,
                    "--set",
                    f"extraEnv[0].name={name},extraEnv[0].value=override",
                    reject=True,
                )
                assert f"{name} is reserved" in output, output
    print("Deployment renders and configuration checks passed")


def _run(*args: str, reject: bool = False) -> str:
    proc = subprocess.run(args, cwd=ROOT, capture_output=True, text=True, check=False)
    if bool(proc.returncode) != reject:
        raise RuntimeError(f"{args!r} returned {proc.returncode}: {proc.stderr}")
    return proc.stderr if reject else proc.stdout


def _development_databases() -> None:
    """Require separate, explicitly prepared volumes for both PostgreSQL 18 stacks."""
    for filename, volume in (
        ("docker-compose.yml", "postgres18-data"),
        ("docker-compose.app.yml", "postgres18-demo"),
    ):
        stack = yaml.safe_load((ROOT / filename).read_text())
        database = stack["services"]["postgres"]
        assert database["image"] == "postgres:18", filename
        assert database["volumes"] == [f"{volume}:/var/lib/postgresql"], filename
        assert "PGDATA" not in database["environment"], filename
        assert "postgres-data" not in stack["volumes"], filename
        assert stack["volumes"][volume] == {
            "name": "${COMPOSE_PROJECT_NAME}_" + volume,
            "external": True,
        }, filename
        probe = database["healthcheck"]["test"][1]
        assert "pg_isready -h 127.0.0.1" in probe, filename


def _argocd() -> None:
    """Only the Huron Application tracks site changes. Data services use pinned charts."""
    directory = ROOT / "deploy/argocd"
    apps = {p.stem: yaml.safe_load(p.read_text()) for p in directory.glob("*.yaml")}
    assert set(apps) == {"huron", "postgres", "sessions", "cache"}
    apps["collector"] = yaml.safe_load((ROOT / "deploy/monitoring/argocd.yaml").read_text())
    for component, app in apps.items():
        assert app["kind"] == "Application"
        spec = app["spec"]
        assert spec["destination"]["namespace"] == "huron"
        assert "FailOnSharedResource=true" in spec["syncPolicy"]["syncOptions"]
        assert "sources" not in spec
        source = spec["source"]
        if component == "huron":
            assert app["metadata"]["name"] == "huron" and source["path"] == CHART
            assert not yaml.safe_load((ROOT / CHART / "Chart.yaml").read_text()).get("dependencies")
            paths = [(ROOT / CHART / f).resolve() for f in source["helm"]["valueFiles"]]
            assert paths == [ROOT / SITE[1]]
            continue
        assert "automated" not in spec["syncPolicy"]
        if component == "collector":
            assert app["metadata"]["name"] == "huron-telemetry"
            manifest = ROOT / source["path"] / "collector.yaml"
            assert manifest == ROOT / "deploy/monitoring/collector/collector.yaml"
            kinds = {item["kind"] for item in yaml.safe_load_all(manifest.read_text())}
            assert "OpenTelemetryCollector" in kinds
            assert not kinds & {"Deployment", "Secret", "Job"}
            continue
        assert re.fullmatch(r"\d+\.\d+\.\d+", source["targetRevision"])
        values = source["helm"]["valuesObject"]
        name = "huron-postgres18" if component == "postgres" else f"huron-{component}"
        assert app["metadata"]["name"] == values["fullnameOverride"] == name
        if component == "postgres":
            assert source["repoURL"] == "https://cloudnative-pg.github.io/charts/"
            assert source["chart"] == "cluster"
            assert source["targetRevision"] == "0.9.0"
            _postgres_cluster(values)
        else:
            assert source["repoURL"] == "https://valkey.io/valkey-helm/"
            assert source["chart"] == "valkey"
            assert values["persistence"]["enabled"] == (component == "sessions")
            assert values["tls"]["enabled"] and values["auth"]["enabled"]


def _postgres_cluster(values: dict[str, Any]) -> None:
    """Keep fresh PostgreSQL 18 installs separate from the old cluster and its owner Secret."""
    assert values["version"]["postgresql"] == "18"
    cluster = values["cluster"]
    # An image catalog would take precedence over the pinned image in the cluster chart.
    assert not values.get("imageCatalog") and not cluster.get("imageCatalogRef")
    assert re.fullmatch(
        r"ghcr\.io/cloudnative-pg/postgresql:18\.\d+-\d{12}-standard-trixie@sha256:[0-9a-f]{64}",
        cluster["imageName"],
    )
    assert cluster["annotations"]["argocd.argoproj.io/sync-options"] == "Prune=false,Delete=false"
    assert cluster["enableSuperuserAccess"] is False
    assert cluster["postgresql"]["pg_hba"] == ["hostnossl huron huron all reject"]
    init = cluster["initdb"]
    assert init["database"] == init["owner"] == "huron"
    assert init["secret"]["name"] == "huron-postgres18-owner"
    assert "CREATE EXTENSION IF NOT EXISTS pg_trgm" in init["postInitApplicationSQL"]


def _trust_bundle() -> None:
    output = _run(
        "helm",
        "template",
        "huron",
        CHART,
        *SCALED,
        "--set",
        "trustBundle.existingConfigMap=public-roots,trustBundle.postgres=true",
    )
    checked = set()
    for resource in yaml.safe_load_all(output):
        if not resource or resource["kind"] not in {"Deployment", "Job"}:
            continue
        pod = resource["spec"]["template"]["spec"]
        container = pod["containers"][0]
        name = container["name"]
        checked.add(name)
        env = {item["name"]: item.get("value") for item in container["env"]}
        mount = next(m for m in container["volumeMounts"] if m["name"] == "trust-bundle")
        volume = next(v for v in pod["volumes"] if v["name"] == mount["name"])
        assert mount["readOnly"] and volume["configMap"]["name"] == "public-roots"
        path = mount["mountPath"] + "/" + volume["configMap"]["items"][0]["path"]
        if name == "web":
            assert env["NODE_EXTRA_CA_CERTS"] == path and "PGSSLMODE" not in env
        else:
            assert env["PGSSLROOTCERT"] == path and env["PGSSLMODE"] == "verify-full"
            if name != "migrate":
                assert env["SSL_CERT_FILE"] == path
    assert checked == {"migrate", "worker", "web", "api"}


def _standalone(directory: Path) -> None:
    """Check release isolation, secrets, and the shared site settings without an engine."""
    command = [sys.executable, "deploy/standalone/render.py"]
    site = yaml.safe_load((ROOT / SITE[1]).read_text())
    for target in ("podman", "swarm"):
        bundle = directory / target
        _run(*command, target, SITE[1], str(bundle))
        _run("sh", "-n", str(bundle / "apply.sh"))
        app = yaml.safe_load((bundle / f"{target}.yaml").read_text())
        job = yaml.safe_load((bundle / "migrate.yaml").read_text())
        config = yaml.safe_load((bundle / "huron.yaml").read_text())
        assert config["groups_pointer"] == site["config"]["groups_pointer"]
        assert config["authorization_revision"] == site["config"]["authorization_revision"] == 1
        assert app["services"].keys() == {"api", "web"}
        api, web = app["services"]["api"], app["services"]["web"]
        assert web["environment"]["PUBLIC_DATALAKE_NAME"] == config["datalake_name"]
        assert web["environment"]["HURON_API_URL"] == "http://api:8080"
        assert web["secrets"] == ["huron-web-oidc.HURON_WEB_OIDC_CLIENT_SECRET"]
        assert api["secrets"] == ["huron-db.HURON_DATABASE_URL"]
        assert all(s == {"external": True} for s in app["secrets"].values())
        assert job["services"].keys() == {"migrate"}
        assert job["services"]["migrate"]["image"] == api["image"]
        assert job["services"]["migrate"]["command"] == ["alembic", "upgrade", "head"]
        config_path = api["environment"]["HURON_CONFIG_FILE"]
        if target == "podman":
            assert api["ports"] == ["127.0.0.1:8080:8080"]
            assert api["volumes"] == [f"./huron.yaml:{config_path}:ro,z"]
        else:
            assert job["services"]["migrate"]["deploy"]["restart_policy"]["condition"] == "none"
            mount = api["configs"][0]
            assert mount["target"] == config_path
            assert app["configs"][mount["source"]]["file"] == "./huron.yaml"

    site["config"].update(
        datalake_name="Ocean",
        cache={"provider": "valkey"},
        log_format="json",
        authorization_revision=9007199254740991,
    )
    site["telemetry"] = {"logs": True, "endpoint": "https://otel", "headersSecret": "otel-auth"}
    site["cacheSecret"] = "huron-cache"
    site["web"]["sessions"] = {"provider": "valkey", "existingSecret": "huron-sessions"}
    site["web"]["replicaCount"] = 2
    site["standalone"] = {"network": "ocean", "publishPorts": False}
    site["migrate"]["enabled"] = False
    path, bundle = directory / "site.yaml", directory / "scaled"
    path.write_text(yaml.safe_dump(site))
    _run(*command, "swarm", str(path), str(bundle))
    scaled = yaml.safe_load((bundle / "swarm.yaml").read_text())
    config = yaml.safe_load((bundle / "huron.yaml").read_text())
    assert config["authorization_revision"] == site["config"]["authorization_revision"]
    assert scaled["networks"]["default"] == {"name": "ocean", "external": True}
    assert not (bundle / "migrate.yaml").exists()
    assert scaled["configs"].keys().isdisjoint(app["configs"])
    assert "ports" not in scaled["services"]["api"]
    assert "huron-cache.HURON_CACHE_URL" in scaled["services"]["api"]["secrets"]
    assert "otel-auth.OTEL_EXPORTER_OTLP_HEADERS" in scaled["services"]["api"]["secrets"]
    assert scaled["services"]["api"]["environment"]["OTEL_LOGS_EXPORTER"] == "otlp"
    replicas = scaled["services"]["web"]
    assert replicas["deploy"]["replicas"] == 2
    assert "huron-sessions.HURON_WEB_SESSION_KEY" in replicas["secrets"]
    assert "one web replica" in _run(*command, "podman", str(path), str(bundle), reject=True)


def _guides(directory: Path) -> None:
    """Keep the public YAML reference complete and exercise its copyable examples."""
    docs = ROOT / "docs/deployment"
    reference = (docs / "configuration.md").read_text()
    presets = (docs / "presets.md").read_text()
    schema = json.loads((ROOT / CHART / "values.schema.json").read_text())

    def check_fields(node: dict[str, Any], prefix: str) -> None:
        if "$ref" in node:
            node = schema["definitions"][node["$ref"].split("/")[-1]]
        if "properties" not in node:
            assert f"`{prefix}`" in reference, f"Document {prefix} in configuration.md"
        for name, child in node.get("properties", {}).items():
            check_fields(child, f"{prefix}.{name}" if prefix else name)

    check_fields(schema, "")
    example = directory / "guide.yaml"
    profiles = {}
    for block in re.findall(r"^```yaml\n(.*?)^```", reference + "\n" + presets, re.M | re.S):
        values = yaml.safe_load(block)
        if "valueFiles" in values:  # Argo CD source.helm, not a Helm values file.
            assert (ROOT / CHART / values["valueFiles"][0]).is_file()
            continue
        if values.get("config", {}).get("raw_profiles"):
            profiles["raw"] = values
            continue
        if values.get("config", {}).get("polaris_readers"):
            profiles["polaris"] = values
            continue
        example.write_text(block)
        if "image" in values:
            _site("Route", ["-f", str(example)], "Datalake", "/groups")
            continue
        output = _run("helm", "template", "huron", CHART, *SITE, "-f", str(example))
        objects = {(r["kind"], r["metadata"]["name"]): r for r in yaml.safe_load_all(output) if r}
        _configuration(objects, objects["Deployment", "huron"]["spec"]["template"]["spec"])

    _profiles(directory, profiles["raw"], profiles["polaris"])


def _profiles(directory: Path, raw: dict[str, Any], native: dict[str, Any]) -> None:
    """Check each combination from the guide and keep both credentials in the API."""
    example = directory / "profile.yaml"
    for files, polaris in ((True, False), (False, True), (True, True)):
        enabled = [values for values, active in ((raw, files), (native, polaris)) if active]
        combined = {
            "config": {k: v for values in enabled for k, v in values["config"].items()},
            "extraEnv": [entry for values in enabled for entry in values["extraEnv"]],
        }
        example.write_text(yaml.safe_dump(combined))
        output = _run("helm", "template", "huron", CHART, *SITE, "-f", str(example))
        objects = {(r["kind"], r["metadata"]["name"]): r for r in yaml.safe_load_all(output) if r}
        pod = objects["Deployment", "huron"]["spec"]["template"]["spec"]
        settings = _configuration(objects, pod)
        assert bool(settings.active_raw_profiles) == files
        assert settings.polaris_enabled == bool(settings.polaris_readers) == polaris
        assert not settings.polaris_provisioning_enabled
        for entry in combined["extraEnv"]:
            assert entry in pod["containers"][0]["env"]
            assert output.count(entry["valueFrom"]["secretKeyRef"]["name"]) == 1
        if files and polaris:
            _portable_readers(directory, combined)


def _portable_readers(directory: Path, profile: dict[str, Any]) -> None:
    site = yaml.safe_load((ROOT / SITE[1]).read_text())
    site["config"].update(profile["config"])
    site["extraEnv"] = profile["extraEnv"]
    source = directory / "combined.yaml"
    source.write_text(yaml.safe_dump(site))
    for target in ("podman", "swarm"):
        bundle = directory / f"combined-{target}"
        _run(sys.executable, "deploy/standalone/render.py", target, str(source), str(bundle))
        services = yaml.safe_load((bundle / f"{target}.yaml").read_text())["services"]
        migration = (bundle / "migrate.yaml").read_text()
        for entry in profile["extraEnv"]:
            ref = entry["valueFrom"]["secretKeyRef"]
            secret = f"{ref['name']}.{ref['key']}"
            assert secret in services["api"]["secrets"]
            assert secret not in services["web"]["secrets"] and secret not in migration


def _presets(directory: Path) -> None:
    """Changing observability must keep the same catalog and data services on every target."""
    for preset in ("minimal", "standard", "full"):
        options = ["-f", f"deploy/presets/{preset}.yaml", *SITE]
        metrics = preset != "minimal"
        export = preset == "full"
        for ingress in ([], ["-f", "deploy/kubernetes.yaml"]):
            output = _run("helm", "template", "huron", CHART, *options, *ingress)
            objects, api = _check(output, {"api", "web"}, scaled=False)
            assert api.log_format == "json" and api.telemetry_enabled == export
            assert api.cache.provider == "disabled"
            assert {k for k, _ in objects} <= {
                "ConfigMap",
                "Deployment",
                "Service",
                "Job",
                "PodDisruptionBudget",
                "Ingress" if ingress else "Route",
            }
            for service in ("huron", "huron-web"):
                pod = objects["Deployment", service]["spec"]["template"]
                assert ("huron.io/metrics" in pod["metadata"]["labels"]) == metrics
        for target in ("podman", "swarm"):
            bundle = directory / f"{preset}-{target}"
            _run(
                sys.executable,
                "deploy/standalone/render.py",
                target,
                SITE[1],
                str(bundle),
                "--preset",
                preset,
            )
            stack = yaml.safe_load((bundle / f"{target}.yaml").read_text())
            assert stack["services"].keys() == {"api", "web"}
            assert (bundle / "huron.yaml").read_text() == objects["ConfigMap", "huron"]["data"][
                "huron.yaml"
            ]
            env = stack["services"]["api"]["environment"]
            assert ("OTEL_EXPORTER_OTLP_ENDPOINT" in env) == export
            assert ("huron-api-metrics.HURON_METRICS_TOKEN" in stack["secrets"]) == metrics
            assert ("huron-web-metrics.HURON_WEB_METRICS_TOKEN" in stack["secrets"]) == metrics
            if export:
                assert env["OTEL_TRACES_EXPORTER"] == env["OTEL_LOGS_EXPORTER"] == "otlp"

    # Site settings override a preset, even for a CLI-only installation.
    overrides = directory / "override.yaml"
    overrides.write_text("web: {enabled: false}\ntelemetry: {logs: false}\nmetricsSecret: ''\n")
    output = _run(
        "helm",
        "template",
        "huron",
        CHART,
        "-f",
        "deploy/presets/full.yaml",
        *SITE,
        "-f",
        str(overrides),
    )
    objects, _ = _check(output, {"api"}, scaled=False)
    api_pod = objects["Deployment", "huron"]["spec"]["template"]
    env = {v["name"]: v.get("value") for v in api_pod["spec"]["containers"][0]["env"]}
    assert "HURON_METRICS_TOKEN" not in env
    assert env["OTEL_LOGS_EXPORTER"] == "none" and env["OTEL_TRACES_EXPORTER"] == "otlp"

    output = _run("helm", "template", "huron", CHART, *SITE, "--set", "web.route.timeout=90s")
    routes = {
        r["metadata"]["name"]: r["metadata"]["annotations"]["haproxy.router.openshift.io/timeout"]
        for r in yaml.safe_load_all(output)
        if r and r["kind"] == "Route"
    }
    assert routes == {"huron": "60s", "huron-web": "90s"}


def _metrics() -> None:
    """Only advertise pods with scrape credentials. Keep the worker's previous default."""
    for options, secrets in (
        (SITE, {}),
        (
            MONITORED,
            {
                "api": "huron-api-metrics",
                "web": "huron-web-metrics",
                "worker": "huron-worker-metrics",
            },
        ),
        (
            SCALED,
            {"api": "huron-api-metrics", "web": "huron-web-metrics", "worker": "huron-api-metrics"},
        ),
        (
            [*SCALED, "--set", "worker.metricsSecret="],
            {"api": "huron-api-metrics", "web": "huron-web-metrics"},
        ),
        (
            [*SCALED, "--set", "metricsSecret=,web.metricsSecret=,worker.metricsSecret=tasks"],
            {"worker": "tasks"},
        ),
    ):
        output = _run("helm", "template", "huron", CHART, *options)
        for obj in yaml.safe_load_all(output):
            if not obj or obj["kind"] not in {"Deployment", "NetworkPolicy"}:
                continue
            if obj["kind"] == "NetworkPolicy":
                if obj["metadata"]["name"] == "huron-worker":
                    assert bool(obj["spec"].get("ingress")) == ("worker" in secrets)
                continue
            template = obj["spec"]["template"]
            container = template["spec"]["containers"][0]
            name = container["name"]
            token = "HURON_WEB_METRICS_TOKEN" if name == "web" else "HURON_METRICS_TOKEN"
            env = {v["name"]: v for v in container["env"]}
            label = template["metadata"]["labels"].get("huron.io/metrics")
            assert label == ("true" if name in secrets else None)
            assert (token in env) == (name in secrets)
            if name in secrets:
                assert env[token]["valueFrom"]["secretKeyRef"] == {
                    "name": secrets[name],
                    "key": token,
                }
            if name == "worker":
                assert bool(container.get("ports")) == ("worker" in secrets)


def _telemetry() -> None:
    """Verify API-only exports, independent signal selection and secret references."""
    _run("helm", "lint", CHART, *MONITORED)
    minimal = _run("helm", "template", "huron", CHART, *SITE)
    assert "OTEL_" not in minimal and "HURON_TELEMETRY_ENABLED" not in minimal
    for flags, traces, logs, ratio in (
        ("config.datalake_name=Ocean", "otlp", "otlp", "1"),
        ("telemetry.traces=false", "none", "otlp", "1"),
        (
            "telemetry.logs=false,telemetry.sampleRatio=0,config.log_format=console",
            "otlp",
            "none",
            "0",
        ),
    ):
        output = _run("helm", "template", "huron", CHART, *MONITORED, "--set", flags)
        objects, api = _check(output, {"api", "worker", "web"}, scaled=True)
        assert api.log_format == ("json" if logs == "otlp" else "console")
        for (kind, _), obj in objects.items():
            if kind not in {"Deployment", "Job"}:
                continue
            container = obj["spec"]["template"]["spec"]["containers"][0]
            env = {
                v["name"]: v["value"]
                for v in container["env"]
                if v["name"].startswith(("OTEL_", "HURON_TELEMETRY_"))
            }
            if container["name"] != "api":
                assert not env
                continue
            assert env == {
                "HURON_TELEMETRY_ENABLED": "true",
                "OTEL_SERVICE_NAME": "huron-api",
                "OTEL_EXPORTER_OTLP_ENDPOINT": "http://huron-telemetry-collector:4318",
                "OTEL_EXPORTER_OTLP_PROTOCOL": "http/json",
                "OTEL_TRACES_SAMPLER_ARG": ratio,
                "OTEL_TRACES_EXPORTER": traces,
                "OTEL_LOGS_EXPORTER": logs,
            }
    output = _run(
        "helm",
        "template",
        "huron",
        CHART,
        *MONITORED,
        "--set",
        "telemetry.endpoint=https://otel,telemetry.headersSecret=otel-auth",
        "--set-json",
        "telemetry.sampleRatio=0.25",
    )
    objects, _ = _check(output, {"api", "worker", "web"}, scaled=True)
    pod = objects["Deployment", "huron"]["spec"]["template"]["spec"]
    env = {item["name"]: item for item in pod["containers"][0]["env"]}
    assert env["OTEL_TRACES_SAMPLER_ARG"]["value"] == "0.25"
    assert env["OTEL_EXPORTER_OTLP_HEADERS"]["valueFrom"]["secretKeyRef"] == {
        "name": "otel-auth",
        "key": "OTEL_EXPORTER_OTLP_HEADERS",
    }
    assert output.count("otel-auth") == 1


def _site(kind: str, options: list[str], name: str, pointer: str) -> None:
    """Exercise public routes and the same site identity in the API and web."""
    _run("helm", "lint", CHART, *options)
    output = _run("helm", "template", "huron", CHART, *options)
    objects, api = _check(output, {"api", "web"}, scaled=False)
    assert api.authorization_mode == "oidc_groups" and api.groups_pointer == pointer
    assert api.authorization_revision == 1
    assert api.platform_admin_group == "datalake-admins"
    web = objects["Deployment", "huron-web"]["spec"]["template"]["spec"]["containers"][0]
    env = {v["name"]: v for v in web["env"]}
    assert env["PUBLIC_DATALAKE_NAME"]["value"] == api.datalake_name == name
    assert env["HURON_WEB_OIDC_ISSUER"]["value"] == api.company_issuer
    assert env["HURON_WEB_OIDC_CLIENT_ID"]["value"] in api.company_client_ids
    secret = env["HURON_WEB_OIDC_CLIENT_SECRET"]["valueFrom"]["secretKeyRef"]
    assert secret["name"] == "huron-web-oidc"
    hook = objects["Job", "huron-migrate"]["metadata"]["annotations"]
    assert hook["helm.sh/hook"] == "pre-install,pre-upgrade"
    kinds = {k for k, _ in objects}
    assert not kinds & {"Secret", "StatefulSet", "PersistentVolumeClaim"}
    assert kinds & {"Route", "Ingress"} == {kind}
    hosts = {
        "huron": api.issuer.removeprefix("https://"),
        "huron-web": env["ORIGIN"]["value"].removeprefix("https://"),
    }
    for service, host in hosts.items():
        spec = objects[kind, service]["spec"]
        if kind == "Route":
            assert spec["host"] == host and spec["to"]["name"] == service
            assert spec["tls"]["insecureEdgeTerminationPolicy"] == "Redirect"
        else:
            rule = spec["rules"][0]
            assert rule["host"] == host and host in spec["tls"][0]["hosts"]
            assert rule["http"]["paths"][0]["backend"]["service"]["name"] == service


def _check(
    output: str,
    components: set[str],
    scaled: bool,
    *,
    memory: bool = False,
    pool_min_size: int = 1,
    pool_acquire_timeout_seconds: float = 8.0,
) -> tuple[dict[tuple[str, str], Any], Settings]:
    resources = [r for r in yaml.safe_load_all(output) if r]
    objects = {(r["kind"], r["metadata"]["name"]): r for r in resources}
    assert len(resources) == len(objects)
    deployed: set[str] = set()
    configurations: dict[str, Settings] = {}
    for (kind, name), manifest in objects.items():
        if kind != "Deployment":
            continue
        spec = manifest["spec"]
        labels = spec["template"]["metadata"]["labels"]
        pod = spec["template"]["spec"]
        container = pod["containers"][0]
        component = container["name"]
        deployed.add(component)
        assert not pod["automountServiceAccountToken"]
        assert container["securityContext"]["runAsNonRoot"]
        assert container["securityContext"]["readOnlyRootFilesystem"]
        assert spec["selector"]["matchLabels"].items() <= labels.items()
        assert pod["topologySpreadConstraints"][0]["labelSelector"]["matchLabels"].items() <= (
            labels.items()
        )
        for volume in pod["volumes"]:
            assert set(volume) <= {"name", "configMap", "emptyDir"}
            if "configMap" in volume:
                assert ("ConfigMap", volume["configMap"]["name"]) in objects
        if scaled:
            policy = objects["NetworkPolicy", f"huron-{component}"]["spec"]
            assert policy["podSelector"]["matchLabels"].items() <= labels.items()
            assert spec["strategy"]["rollingUpdate"] == {"maxSurge": 1, "maxUnavailable": 0}
            if component == "web":
                assert container["resources"]["requests"] == {"cpu": "350m", "memory": "384Mi"}
                assert container["resources"]["limits"]["memory"] == "768Mi"
            if component == "api":
                assert container["resources"]["requests"]["cpu"] == "500m"
        if component in {"api", "worker"}:
            configurations[component] = _configuration(objects, pod)
        if component == "worker":
            assert "huron.applications.indexer" in container["command"]
            assert container["ports"][0]["containerPort"] == 9090
            continue
        _service(objects, name, labels, pod, scaled)
    assert deployed == components
    api = configurations["api"]
    assert api.store == ("memory" if memory else "postgres")
    deployment = objects["Deployment", "huron"]["spec"]
    if memory:
        assert deployment["replicas"] == 1 and deployment["strategy"] == {"type": "Recreate"}
        assert objects["Deployment", "huron-web"]["spec"]["strategy"] == {"type": "Recreate"}
    else:
        assert deployment["strategy"]["type"] == "RollingUpdate"
    assert api.pool_size == (8 if scaled else 10)
    assert api.pool_min_size == pool_min_size
    assert api.pool_acquire_timeout_seconds == pool_acquire_timeout_seconds
    if "worker" in configurations:
        assert api.search.ranking == "hybrid"
        assert api.search == configurations["worker"].search
    else:
        assert api.search.ranking == "lexical"
    return objects, api


def _configuration(objects: dict[tuple[str, str], Any], pod: dict[str, Any]) -> Settings:
    """Parse each pod's generated configuration with the real settings model, in isolation."""
    container = pod["containers"][0]
    config_map = next(v["configMap"]["name"] for v in pod["volumes"] if v["name"] == "config")
    raw = objects["ConfigMap", config_map]["data"]["huron.yaml"]
    config = yaml.safe_load(raw)
    assert "authorization_revision" in config
    assert not {"database_url", "metrics_token", "cache_url"}.intersection(config)
    assert {"pool_size", "pool_min_size", "pool_acquire_timeout_seconds"} <= config.keys()
    env: dict[str, str] = {}
    for source in container.get("envFrom", []):
        if "configMapRef" in source:
            env.update(objects["ConfigMap", source["configMapRef"]["name"]]["data"])
    for entry in container["env"]:
        if "value" in entry and entry["name"] != "HURON_CONFIG_FILE":
            env[entry["name"]] = entry["value"]
    with TemporaryDirectory() as directory:
        path = Path(directory) / "huron.yaml"
        path.write_text(
            raw.replace(
                "replace-with-the-service-instance-uuid", "0192b6a0-0000-7000-8000-000000000001"
            )
        )
        env["HURON_CONFIG_FILE"] = str(path)
        with patch.dict(os.environ, env, clear=True):
            return Settings()


def _service(
    objects: dict[tuple[str, str], Any],
    name: str,
    labels: dict[str, str],
    pod: dict[str, Any],
    scaled: bool,
) -> None:
    container = pod["containers"][0]
    service = objects["Service", name]["spec"]
    assert service["selector"].items() <= labels.items()
    assert container["readinessProbe"]["httpGet"]["path"] == "/readyz"
    for probe in ("startupProbe", "livenessProbe"):
        assert container[probe]["httpGet"]["path"] == "/healthz"
    budget = objects["PodDisruptionBudget", name]["spec"]
    assert budget["selector"]["matchLabels"].items() <= labels.items()
    assert budget["maxUnavailable"] == 1
    if scaled:
        hpa = objects["HorizontalPodAutoscaler", name]["spec"]
        assert hpa["scaleTargetRef"]["name"] == name
        assert hpa["maxReplicas"] >= hpa["minReplicas"] >= 2
        assert "replicas" not in objects["Deployment", name]["spec"]
        if container["name"] == "web":
            env = {v["name"]: v for v in container["env"]}
            assert env["HURON_WEB_SESSION_PROVIDER"]["value"] == "valkey"
            for key in ("HURON_WEB_SESSION_KEY", "HURON_WEB_SESSION_URL"):
                assert env[key]["valueFrom"]["secretKeyRef"]["key"] == key


if __name__ == "__main__":
    main()
