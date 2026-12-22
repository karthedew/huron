"""Process one approved Polaris request in a separate worker process."""

from __future__ import annotations

import asyncio
import os
from contextlib import AsyncExitStack
from urllib.parse import urlsplit
from uuid import UUID

import httpx

from huron.applications.polaris.provision import PolarisProvisioner
from huron.core.lake.provision import ProvisionWorker
from huron.core.metastore.postgres import PostgresStore
from huron.pkg.clock import SystemClock

__all__ = ["main"]


async def main() -> None:
    """Run once with worker-only credentials. Keep secrets out of console errors."""
    polaris = _switch("HURON_POLARIS_ENABLED")
    provisioning = _switch("HURON_POLARIS_PROVISIONING_ENABLED")
    enabled = polaris and provisioning
    if not enabled:
        return
    try:
        async with AsyncExitStack() as stack:
            client = await stack.enter_async_context(httpx.AsyncClient(trust_env=False))
            try:
                database = os.environ["HURON_DATABASE_URL"]
                if not _database_url(database):
                    raise ValueError
                request_id = UUID(os.environ["HURON_PROVISION_REQUEST_ID"])
                adapter = _provisioner(client)
            except (KeyError, ValueError):
                raise SystemExit("Check the Polaris worker configuration.") from None
            store = PostgresStore(database, pool_size=1)
            stack.push_async_callback(store.close)
            await store.connect()
            await ProvisionWorker(store, SystemClock(), enabled, adapter).run(request_id)
    except Exception:
        # Driver diagnostics can contain connection arguments and server responses.
        raise SystemExit("Could not process the Polaris request.") from None


def _switch(name: str) -> bool:
    value = os.getenv(name, "").strip().lower()
    if value in {"", "0", "false"}:
        return False
    if value in {"1", "true"}:
        return True
    raise SystemExit("Check the Polaris worker configuration.")


def _database_url(value: str) -> bool:
    return value.startswith(("postgres://", "postgresql://")) and bool(
        urlsplit(value).path.strip("/")
    )


def _provisioner(client: httpx.AsyncClient) -> PolarisProvisioner:
    return PolarisProvisioner(
        client,
        os.environ["HURON_PROVISION_ENDPOINT"],
        os.environ["HURON_PROVISION_CLIENT_ID"],
        os.environ["HURON_PROVISION_CLIENT_SECRET"],
        os.environ["HURON_PROVISION_ROLE"],
        UUID(os.environ["HURON_PROVISION_NAMESPACE_ID"]),
        os.environ["HURON_PROVISION_FINGERPRINT"],
        os.environ["HURON_PROVISION_KIND"],
        os.environ["HURON_PROVISION_NAME"],
        os.getenv("HURON_PROVISION_LOCATION"),
    )


if __name__ == "__main__":
    asyncio.run(main())
