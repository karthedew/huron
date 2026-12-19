"""Entry points for the two separately deployed Raw services."""

from __future__ import annotations

import argparse
import asyncio

import uvicorn

from huron.applications.api.settings import Settings
from huron.applications.storage.owner import run_owner
from huron.applications.storage.reader import Reader


def main() -> None:
    """Start one profile in a pod with exactly one mount and service identity."""
    parser = argparse.ArgumentParser()
    parser.add_argument("service", choices=["owner", "reader"])
    parser.add_argument("profile")
    args = parser.parse_args()
    settings = Settings()
    config = settings.active_raw_profiles.get(args.profile)
    if config is None:
        parser.error("choose an active storage profile")
    if args.service == "owner":
        asyncio.run(
            run_owner(settings.database_url, config.identity(args.profile), config.volume())
        )
    else:
        reader = Reader(config.volume(), config.reader_secret())
        uvicorn.run(reader.app, host="127.0.0.1", port=8091, access_log=False)


if __name__ == "__main__":
    main()
