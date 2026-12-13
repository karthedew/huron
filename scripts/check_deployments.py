"""Render the deployment examples offline and verify rollout and isolation constraints."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest.mock import patch

import yaml

from huron.applications.api.settings import Settings

ROOT = Path(__file__).resolve().parents[1]
CHART = "deploy/helm/huron"
BASE = ["-f", f"{CHART}/ci/example-values.yaml"]
SCALED = [*BASE, "-f", f"{CHART}/ci/scaled-values.yaml"]
MEMORY = [*BASE, "--set", "config.store=memory,replicaCount=1,migrate.enabled=false"]


def main() -> None:
    """Exercise both deployment formats and reject invalid Helm combinations."""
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
        (BASE, "web.replicaCount=2", "web.sessions.provider"),
        (BASE, "web.autoscaling.enabled=true", "web.sessions.provider"),
        (BASE, "autoscaling.enabled=true", "database.maxConnections"),
        (BASE, "config.cache.provider=valkey", "cacheSecret"),
        (BASE, "worker.enabled=true", "config.search.ranking"),
        (BASE, "config.cache_url=redis://placeholder", "cache_url"),
        (BASE, "config.search.ranking=hybrid", "config.search.endpoint"),
        (BASE, "extraEnv[0].name=HURON_CACHE_URL,extraEnv[0].value=inline", "a Secret"),
        (BASE, "extraEnv[0].name=huron_cache_url,extraEnv[0].value=inline", "a Secret"),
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
        "HURON_CONFIG_FILE",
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


def _check(
    output: str,
    components: set[str],
    scaled: bool,
    *,
    memory: bool = False,
    pool_min_size: int = 1,
    pool_acquire_timeout_seconds: float = 8.0,
) -> None:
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


def _configuration(objects: dict[tuple[str, str], Any], pod: dict[str, Any]) -> Settings:
    """Parse each pod's generated configuration with the real settings model, in isolation."""
    container = pod["containers"][0]
    config_map = next(v["configMap"]["name"] for v in pod["volumes"] if v["name"] == "config")
    raw = objects["ConfigMap", config_map]["data"]["huron.yaml"]
    config = yaml.safe_load(raw)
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
