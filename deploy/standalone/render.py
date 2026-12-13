"""Render a portable Podman or Swarm bundle from the Huron Helm chart, without a cluster."""

from __future__ import annotations

import argparse
import hashlib
import re
import shutil
import subprocess
from ipaddress import IPv4Address
from pathlib import Path
from typing import Any

import yaml

HERE = Path(__file__).resolve().parent
CHART = HERE.parent / "helm/huron"
# Setting an entrypoint to read external secrets replaces the image's default command.
COMMANDS = {
    "api": [
        "uvicorn",
        "huron.applications.api.main:app",
        "--host",
        "0.0.0.0",
        "--port",
        "8080",
        "--proxy-headers",
    ],
    "web": ["node", "build/index.js"],
}
HEALTH = {
    "api": [
        "python",
        "-c",
        "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=3)",
    ],
    "web": [
        "node",
        "-e",
        "fetch('http://127.0.0.1:3000/healthz').then(r => process.exit(r.ok ? 0 : 1))",
    ],
}
Manifest = dict[str, Any]


def main() -> None:
    """Write a bundle to a fresh directory. Never read or create a credential."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", choices=("podman", "swarm"))
    parser.add_argument("values", type=Path, help="Site values, e.g. deploy/huron.example.yaml")
    parser.add_argument("output", type=Path, help="New directory for the standalone bundle")
    parser.add_argument(
        "--preset",
        choices=("minimal", "standard", "full"),
        help="Apply these monitoring defaults before the site file",
    )
    args = parser.parse_args()
    try:
        _render(args.target, args.values, args.output, args.preset)
    except (ValueError, OSError, yaml.YAMLError, subprocess.CalledProcessError) as error:
        parser.error(str(error))


def _render(target: str, values: Path, output: Path, preset: str | None) -> None:
    # Reuse the chart's schema, guards, image tags, defaults, web settings and secret references.
    command = ["helm", "template", "huron", str(CHART)]
    if preset:
        command.extend(["-f", str(HERE.parent / "presets" / f"{preset}.yaml")])
    rendered = subprocess.check_output([*command, "-f", str(values.resolve())], text=True)
    objects = [item for item in yaml.safe_load_all(rendered) if item]
    site = yaml.safe_load(values.read_text())
    options = site.get("standalone") or {}
    if (site.get("trustBundle") or {}).get("existingConfigMap"):
        raise ValueError("trustBundle requires a Kubernetes ConfigMap")
    if any(item["kind"] == "HorizontalPodAutoscaler" for item in objects):
        raise ValueError("use fixed replica counts outside Kubernetes")
    config = next(o for o in objects if o["kind"] == "ConfigMap")["data"]["huron.yaml"]
    digest = hashlib.sha256(config.encode()).hexdigest()[:16]
    ports = {
        obj["metadata"]["labels"]["app.kubernetes.io/component"]: obj["spec"]["ports"][0]["port"]
        for obj in objects
        if obj["kind"] == "Service"
    }
    if not options.get("publishPorts", True):
        ports.clear()
    if len(set(ports.values())) != len(ports):
        raise ValueError("use distinct service.port and web.service.port values")
    swarm = target == "swarm"
    app = _stack(options.get("network"))
    migration = _stack(options.get("network"))
    for obj in objects:
        if obj["kind"] not in {"Deployment", "Job"}:
            continue
        spec = obj["spec"]
        container = spec["template"]["spec"]["containers"][0]
        name = container["name"]
        stack = migration if name == "migrate" else app
        service = _service(container, stack)
        stack["services"][name] = service
        if name == "web" and not site["web"].get("apiUrl"):
            # The DNS name and container port stay constant when the published port changes.
            service["environment"]["HURON_API_URL"] = "http://api:8080"
        if name in {"api", "worker"}:
            _mount_config(service, app, swarm, digest)
        if name in ports:
            port = container["ports"][0]["containerPort"]
            publish = f"{ports[name]}:{port}"
            if not swarm:
                address = IPv4Address(options.get("bindAddress", "127.0.0.1"))
                publish = f"{address}:{publish}"
            service["ports"] = [publish]
        _lifecycle(service, name, swarm, spec.get("replicas", 1))

    output.mkdir(parents=True, exist_ok=False)
    (output / "huron.yaml").write_text(config)
    for filename, manifest in ((f"{target}.yaml", app), ("migrate.yaml", migration)):
        if manifest["services"]:
            (output / filename).write_text(
                yaml.safe_dump(manifest, sort_keys=False, allow_unicode=True)
            )
            print(
                f"{filename} requires external secrets: {', '.join(manifest['secrets']) or 'none'}"
            )
    shutil.copy(HERE / f"{target}.sh", output / "apply.sh")
    print(f"Review {output} and run sh apply.sh there after you create the secrets.")


def _stack(network: str | None) -> Manifest:
    stack: Manifest = {"version": "3.8", "services": {}, "secrets": {}}
    if network:
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", network):
            raise ValueError("invalid standalone.network")
        stack["networks"] = {"default": {"external": True, "name": network}}
    return stack


def _service(container: Manifest, stack: Manifest) -> Manifest:
    env: dict[str, str] = {}
    mounts = []
    commands = []
    for entry in container["env"]:
        key = entry["name"]
        if not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]*", key):
            raise ValueError("invalid environment variable name")
        if "value" in entry:
            # Compose expands dollars. The chart already escapes them in the public name.
            value = entry["value"]
            env[key] = value if key == "PUBLIC_DATALAKE_NAME" else value.replace("$", "$$")
            continue
        ref = entry.get("valueFrom", {}).get("secretKeyRef")
        if not ref or ref.get("optional"):
            raise ValueError(f"use a literal or required secretKeyRef for {key}")
        secret = f"{ref['name']}.{ref['key']}"
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}", secret):
            raise ValueError(f"use a valid external secret name of at most 64 characters for {key}")
        stack["secrets"][secret] = {"external": True}
        mounts.append(secret)
        # Assign separately from export so a read failure stops the shell. Never eval the value.
        commands.extend(
            [f'{key}="$$(cat /run/secrets/{secret})"', f'test -n "$${key}"', f"export {key}"]
        )
    service: Manifest = {"image": container["image"], "read_only": True, "tmpfs": ["/tmp"]}
    if env:
        service["environment"] = env
    if mounts:
        service["secrets"] = mounts
        service["entrypoint"] = ["/bin/sh", "-ec", "\n".join([*commands, 'exec "$$@"']), "huron"]
    if mounts or "command" in container:
        service["command"] = container.get("command") or COMMANDS[container["name"]]
    return service


def _mount_config(service: Manifest, app: Manifest, swarm: bool, digest: str) -> None:
    path = service["environment"]["HURON_CONFIG_FILE"]
    if swarm:
        # Swarm configs are immutable. A content change needs a new source name.
        source = f"huron-{digest}"
        app["configs"] = {source: {"file": "./huron.yaml"}}
        service["configs"] = [{"source": source, "target": path}]
    else:
        service["volumes"] = [f"./huron.yaml:{path}:ro,z"]
        service["labels"] = {"dev.huron.config-sha256": digest}


def _lifecycle(service: Manifest, name: str, swarm: bool, replicas: int) -> None:
    if name in HEALTH:
        service["healthcheck"] = {
            "test": ["CMD", *HEALTH[name]],
            "interval": "15s",
            "timeout": "5s",
            "retries": 4,
            "start_period": "30s",
        }
    if swarm:
        service["deploy"] = {
            "replicas": replicas,
            "restart_policy": {"condition": "none" if name == "migrate" else "any"},
        }
    elif replicas != 1:
        raise ValueError(f"use one {name} replica for Podman")
    elif name != "migrate":
        service["restart"] = "unless-stopped"


if __name__ == "__main__":
    main()
