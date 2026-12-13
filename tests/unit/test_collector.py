"""The monitoring example keeps Huron scrape credentials separate and routes each signal."""

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

MANIFEST = Path(__file__).resolve().parents[2] / "deploy/monitoring/collector/collector.yaml"
OBJECTS: dict[str, Any] = {obj["kind"]: obj for obj in yaml.safe_load_all(MANIFEST.read_text())}
COLLECTOR = OBJECTS["OpenTelemetryCollector"]
SPEC = COLLECTOR["spec"]
CONFIG = SPEC["config"]
MOUNTS = {mount["name"]: mount for mount in SPEC["volumeMounts"]}
SECRETS = {
    source["secret"]["name"]: source["secret"]
    for volume in SPEC["volumes"]
    for source in volume["projected"]["sources"]
}


def test_only_the_release_api_can_send_otlp_to_the_collector() -> None:
    """The collector uses one HTTP receiver behind a same-namespace ingress rule."""
    assert {obj["metadata"]["namespace"] for obj in OBJECTS.values()} == {"huron"}
    policy = OBJECTS["NetworkPolicy"]["spec"]
    assert policy["podSelector"]["matchLabels"] == COLLECTOR["metadata"]["labels"]
    (rule,) = policy["ingress"]
    assert rule["ports"] == [{"protocol": "TCP", "port": 4318}]
    (source,) = rule["from"]
    assert source == {
        "podSelector": {
            "matchLabels": {
                "app.kubernetes.io/name": "huron",
                "app.kubernetes.io/instance": "huron",
                "app.kubernetes.io/component": "api",
            }
        }
    }
    assert CONFIG["receivers"]["otlp"]["protocols"] == {"http": {"endpoint": "0.0.0.0:4318"}}


def test_discovery_can_watch_pods_without_reading_secrets() -> None:
    """Only the service account in the Huron namespace receives the pod role."""
    assert SPEC["replicas"] == 1
    account = OBJECTS["ServiceAccount"]["metadata"]
    assert SPEC["serviceAccount"] == account["name"]
    binding = OBJECTS["RoleBinding"]
    assert binding["subjects"] == [{"kind": "ServiceAccount", **account}]
    assert binding["roleRef"]["kind"] == "Role"
    assert binding["roleRef"]["name"] == OBJECTS["Role"]["metadata"]["name"]
    assert OBJECTS["Role"]["rules"] == [
        {"apiGroups": [""], "resources": ["pods"], "verbs": ["list", "watch"]}
    ]


@pytest.mark.parametrize(
    ("component", "port", "number"),
    [("api", "http", "8080"), ("web", "http", "3000"), ("worker", "metrics", "9090")],
)
def test_only_the_matching_scrape_job_can_send_its_token(
    component: str, port: str, number: str
) -> None:
    """Check the targets that receive each credential, including sidecars and unready pods."""
    jobs = CONFIG["receivers"]["prometheus"]["config"]["scrape_configs"]
    (job,) = (job for job in jobs if job["job_name"] == f"huron-{component}")
    assert job["metrics_path"] == "/metrics"
    assert job["follow_redirects"] is False
    (discovery,) = job["kubernetes_sd_configs"]
    assert discovery["role"] == "pod"
    assert discovery["namespaces"] == {"own_namespace": True}
    (selector,) = discovery["selectors"]
    assert selector["role"] == "pod" and selector["field"] == "status.phase=Running"
    assert set(selector["label"].split(",")) == {
        "app.kubernetes.io/name=huron",
        "app.kubernetes.io/instance=huron",
        "huron.io/metrics=true",
    }
    labels = {
        "ready": "true",
        "controller_kind": "ReplicaSet",
        "label_app_kubernetes_io_component": component,
        "container_init": "false",
        "container_name": component,
        "container_port_name": port,
        "container_port_number": number,
        "container_port_protocol": "TCP",
    }
    keep, *tags = job["relabel_configs"]
    assert keep["action"] == "keep"
    assert {tag["target_label"] for tag in tags} == {"pod", "namespace", "release"}
    assert _matches(keep, labels)
    for key in labels:
        assert not _matches(keep, {**labels, key: "other"})
    assert MOUNTS["credentials"]["readOnly"]
    secret = SECRETS[f"huron-{component}-metrics"]
    assert not secret.get("optional")
    token = "HURON_WEB_METRICS_TOKEN" if component == "web" else "HURON_METRICS_TOKEN"
    assert secret["items"] == [{"key": token, "path": component}]
    assert job["authorization"] == {
        "type": "Bearer",
        "credentials_file": f"{MOUNTS['credentials']['mountPath']}/{component}",
    }


def test_greptime_credentials_come_from_the_mounted_secret() -> None:
    """The application pods need no GreptimeDB credentials."""
    assert {v["name"]: v["valueFrom"]["secretKeyRef"] for v in SPEC["env"]} == {
        "GREPTIME_HOST": {"name": "huron-greptime", "key": "host"},
        "GREPTIME_DATABASE": {"name": "huron-greptime", "key": "database"},
    }
    auth = CONFIG["extensions"]["basic_auth/greptime"]["client_auth"]
    assert set(auth) == {"username_file", "password_file"}
    for item in SECRETS["huron-greptime"]["items"]:
        assert auth[f"{item['key']}_file"] == f"{MOUNTS['credentials']['mountPath']}/{item['path']}"


@pytest.mark.parametrize("signal", ["traces", "logs", "metrics"])
def test_each_signal_uses_its_own_greptime_headers_and_persistent_queue(signal: str) -> None:
    """Keep the trace pipeline header out of native logs and metrics."""
    pipeline = CONFIG["service"]["pipelines"][signal]
    assert pipeline["receivers"] == (["prometheus"] if signal == "metrics" else ["otlp"])
    assert pipeline["processors"] == ["memory_limiter", "batch"]
    assert pipeline["exporters"] == [f"otlp_http/{signal}"]
    exporter = CONFIG["exporters"][pipeline["exporters"][0]]
    assert exporter["endpoint"] == "https://${env:GREPTIME_HOST}/v1/otlp"
    assert exporter["auth"]["authenticator"] == "basic_auth/greptime"
    headers = {"x-greptime-db-name": "${env:GREPTIME_DATABASE}"}
    if signal == "traces":
        headers["x-greptime-pipeline-name"] = "greptime_trace_v2"
        headers["x-greptime-trace-table-name"] = "huron_traces_v2"
    if signal == "logs":
        headers["x-greptime-log-table-name"] = "huron_logs"
    assert exporter["headers"] == headers
    assert exporter["retry_on_failure"]["enabled"]
    queue = exporter["sending_queue"]
    assert queue["enabled"] and 0 < queue["queue_size"] < 1000
    assert {"basic_auth/greptime", queue["storage"]} <= set(CONFIG["service"]["extensions"])
    assert SPEC["mode"] == "statefulset"
    (claim,) = SPEC["volumeClaimTemplates"]
    mount = MOUNTS[claim["metadata"]["name"]]
    assert CONFIG["extensions"][queue["storage"]]["directory"] == mount["mountPath"]


def _matches(rule: dict[str, Any], labels: dict[str, str]) -> bool:
    metadata = {f"__meta_kubernetes_pod_{key}": value for key, value in labels.items()}
    joined = rule.get("separator", ";").join(metadata[key] for key in rule["source_labels"])
    return re.fullmatch(rule["regex"], joined) is not None
