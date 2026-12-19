"""Exercise Icechunk in a separate interpreter with only one temporary storage lease."""

import json
import sys
from urllib.parse import urlsplit

import icechunk
import zarr


def _snapshot() -> str:
    options = json.load(sys.stdin)
    location = urlsplit(options["prefix"])
    storage = icechunk.s3_storage(
        bucket=location.netloc,
        prefix=location.path.strip("/"),
        region="us-east-1",
        endpoint_url=options["endpoint"],
        allow_http=True,
        force_path_style=True,
        from_env=False,
        access_key_id=options["access_key_id"],
        secret_access_key=options["secret_access_key"],
        session_token=options["session_token"],
    )
    if options["write"]:
        repository = icechunk.Repository.create(storage)
        session = repository.writable_session("main")
        group = zarr.open_group(store=session.store, mode="w", zarr_format=3)
        group.attrs["temperature"] = 284
        snapshot = session.commit("Record temperature")
    else:
        repository = icechunk.Repository.open(storage)
        snapshot = repository.lookup_branch("main")
    frozen = repository.readonly_session(snapshot_id=snapshot)
    result = zarr.open_group(store=frozen.store, mode="r", zarr_format=3)
    assert result.attrs["temperature"] == 284
    return snapshot


if __name__ == "__main__":
    print(_snapshot())
