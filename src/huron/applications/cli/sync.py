"""Remember the selected collection."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from huron.applications.cli.services import Services
from huron.applications.cli.state import WorkingCopy

__all__ = ["checkout"]


def checkout(services: Services, collection: dict[str, Any]) -> WorkingCopy:
    """Record a working copy of ``collection`` and make it current."""
    copy = WorkingCopy(
        collection_id=str(collection["id"]),
        identifier=str(collection["identifier"]),
        version=int(collection["version"]),
    )
    services.state.write_copy(copy)
    services.save_config(replace(services.config, current_collection=copy.collection_id))
    return copy
