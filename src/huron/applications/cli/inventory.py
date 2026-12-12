"""What the service records about a catalog, for ``tree`` and catalog browsing."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from huron.applications.cli.client import ApiClient

__all__ = ["walk_namespaces"]


def walk_namespaces(api: ApiClient, catalog: str, parent: str) -> Iterator[dict[str, Any]]:
    """Every namespace below ``parent`` (a path; empty for the top), each before its children."""
    for namespace in api.pages(f"/api/v1/catalogs/{catalog}/namespaces", {"parent": parent}):
        yield namespace
        if namespace["namespace_count"]:
            yield from walk_namespaces(api, catalog, namespace["path"])
