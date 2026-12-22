"""Verify a disposable Icechunk array across short leases from the trusted test driver."""

import json
import sys
import time
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

import icechunk
import numpy as np
import zarr


def _credentials() -> icechunk.S3StaticCredentials:
    print("credentials", flush=True)
    options = json.loads(sys.stdin.readline())
    expires = datetime.fromtimestamp(options.pop("expires_at_ms") / 1000, UTC)
    # Ask the engine to refresh before the authenticated renewal window closes.
    early = min(expires - timedelta(seconds=2), datetime.now(UTC) + timedelta(seconds=3))
    return icechunk.S3StaticCredentials(**options, expires_after=early)


def _snapshot() -> str:
    options = json.loads(sys.stdin.readline())
    location = urlsplit(options["prefix"])
    storage = icechunk.s3_storage(
        bucket=location.netloc,
        prefix=location.path.strip("/"),
        region="us-east-1",
        endpoint_url=options["endpoint"],
        allow_http=True,
        force_path_style=True,
        from_env=False,
        get_credentials=_credentials,
    )
    snapshot = options["snapshot"]
    values = np.arange(128 * 96, dtype="int32").reshape(128, 96)
    if snapshot is None:
        assert not icechunk.Repository.exists(storage)
        repository = icechunk.Repository.create(storage)
        session = repository.writable_session("main")
        group = zarr.open_group(store=session.store, mode="w", zarr_format=3)
        group.create_array("temperature", data=values, chunks=(32, 32))
        return session.commit("Record a multi-chunk temperature array")
    repository = icechunk.Repository.open(storage)
    assert repository.lookup_branch("main") == snapshot
    frozen = repository.readonly_session(snapshot_id=snapshot)
    result = zarr.open_group(store=frozen.store, mode="r", zarr_format=3)["temperature"]
    assert result.shape == values.shape and result.dtype == values.dtype
    assert result.chunks == (32, 32)
    # Keep this session open past the first lease. Fetch a different chunk each time.
    for row in (0, 32, 64, 96):
        if row:
            time.sleep(4.5)
        np.testing.assert_array_equal(result[row : row + 32, :], values[row : row + 32, :])
    return snapshot


if __name__ == "__main__":
    print(_snapshot())
