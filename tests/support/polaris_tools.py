"""Shared RustFS trials for the legacy broker and the Polaris Huron adapter."""

import asyncio
import json
import os
import time
from pathlib import Path
from typing import Protocol

import httpx
import pytest

from huron.applications.polaris.access import S3Lease
from tests.support.polaris import MANAGEMENT

BUCKET = "huron-tools"


class LeaseSource(Protocol):
    """An authenticated client bound to one registration and access mode."""

    async def issue(self) -> S3Lease:
        """Request an initial credential."""
        ...

    async def renew(self, lease: S3Lease) -> S3Lease:
        """Refresh the original credential before it expires."""
        ...


def create_s3_catalog(root: httpx.Client, name: str, endpoint: str, *, internal: str) -> None:
    """Prepare a fresh catalog in the trial bucket using the provider's RustFS address."""
    location = f"s3://{BUCKET}/{name}/"
    catalog = {
        "name": name,
        "type": "INTERNAL",
        "properties": {
            "default-base-location": location,
            "polaris.config.allow.client-specified.table.location": "true",
            "polaris.config.enable.credential.vending": "true",
        },
        "storageConfigInfo": {
            "storageType": "S3",
            "allowedLocations": [location],
            "endpoint": endpoint,
            "endpointInternal": internal,
            "stsEndpoint": internal,
            "region": "us-east-1",
            "pathStyleAccess": True,
            "kmsUnavailable": True,
            "stsUnavailable": False,
        },
    }
    root.post(MANAGEMENT + "/catalogs", json={"catalog": catalog}).raise_for_status()
    root.post(
        f"/api/catalog/v1/{name}/namespaces", json={"namespace": ["lab"], "properties": {}}
    ).raise_for_status()


async def engine_snapshot(
    endpoint: str, access: LeaseSource, *, snapshot: str | None = None
) -> str:
    """Write or read an array in a fresh process that can request a new lease."""
    script = Path(__file__).with_name("polaris_icechunk.py")
    native = await asyncio.create_subprocess_exec(
        os.environ["HURON_TEST_ICECHUNK_PYTHON"],
        "-B",
        "-I",
        str(script),
        env={"AWS_EC2_METADATA_DISABLED": "true", "TOKIO_WORKER_THREADS": "2"},
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    assert native.stdin and native.stdout
    try:
        async with asyncio.timeout(45):
            lease = await access.issue()
            config = {"endpoint": endpoint, "prefix": lease.prefix, "snapshot": snapshot}
            native.stdin.write(json.dumps(config).encode() + b"\n")
            rotations = 0
            renewed = time.monotonic()
            while (line := await native.stdout.readline()) == b"credentials\n":
                if time.monotonic() - renewed >= 3:
                    updated = await access.renew(lease)
                    if updated.prefix != lease.prefix:
                        pytest.fail("Storage renewal changed the prefix")
                    if updated.access_key_id == lease.access_key_id:
                        pytest.fail("Storage renewal reused the previous access key")
                    if updated.secret_access_key == lease.secret_access_key:
                        pytest.fail("Storage renewal reused the previous signing key")
                    if updated.expires_at_ms <= lease.expires_at_ms:
                        pytest.fail("Storage renewal did not extend the lease")
                    renewed = time.monotonic()
                    rotations += 1
                    lease = updated
                keys = {
                    "access_key_id": lease.access_key_id,
                    "secret_access_key": lease.secret_access_key,
                    "session_token": lease.session_token,
                    "expires_at_ms": lease.expires_at_ms,
                }
                native.stdin.write(json.dumps(keys).encode() + b"\n")
                await native.stdin.drain()
            assert line and await native.wait() == 0, "Icechunk engine did not verify the array"
            if snapshot is not None:
                assert rotations >= 2
            print(f"Icechunk engine completed with {rotations} credential renewals")
            return line.decode().strip()
    finally:
        native.stdin.close()
        if native.returncode is None:
            native.kill()
            await native.wait()
