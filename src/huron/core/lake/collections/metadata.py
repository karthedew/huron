"""Metadata documents: merge patches and the ``metadata.json`` export."""

from __future__ import annotations

import copy
from typing import TYPE_CHECKING, Any

from huron.core.lake.collections.errors import MetadataInvalid
from huron.pkg.canonical import NotCanonicalizable, canonical_bytes

if TYPE_CHECKING:
    from huron.core.lake.collections.models import CollectionView

__all__ = [
    "EXPORT_FORMAT",
    "MAX_METADATA_BYTES",
    "check_metadata",
    "merge_patch",
    "render_export",
]

MAX_METADATA_BYTES = 1024 * 1024
EXPORT_FORMAT = 1


def merge_patch(document: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    """Apply an RFC 7396 JSON merge patch to ``document`` and return the result."""
    result = copy.deepcopy(document)
    for key, value in patch.items():
        if value is None:
            result.pop(key, None)
        elif isinstance(value, dict):
            current = result.get(key)
            result[key] = merge_patch(current if isinstance(current, dict) else {}, value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def check_metadata(document: Any) -> dict[str, Any]:
    """Return ``document`` when it is a JSON object within the size limit.

    Keep large integers. Reject nonfinite numbers, lone surrogates and null characters.
    """
    if not isinstance(document, dict):
        raise MetadataInvalid(
            "the metadata must be a JSON object",
            {
                "problems": [
                    {"path": "/", "message": "the metadata must be a JSON object", "rule": "type"}
                ]
            },
        )
    try:
        encoded = canonical_bytes(document)
    except NotCanonicalizable as error:
        raise MetadataInvalid(
            "the metadata is not valid JSON",
            {"problems": [{"path": "/", "message": str(error), "rule": "json"}]},
        ) from error
    size = len(encoded)
    if size > MAX_METADATA_BYTES:
        raise MetadataInvalid(
            "the metadata is larger than 1 MiB",
            {"problems": [{"path": "/", "message": f"{size} bytes", "rule": "size"}]},
        )
    # PostgreSQL jsonb cannot store U+0000. Check the source to allow literal escape text.
    if b"\\u0000" in encoded and _contains_nul(document):
        message = "remove the null character from the metadata"
        raise MetadataInvalid(
            message, {"problems": [{"path": "/", "message": message, "rule": "character"}]}
        )
    return document


def render_export(view: CollectionView) -> bytes:
    """Export the complete metadata record of a settled collection as canonical JSON."""
    collection = view.collection
    document = {
        "huron": EXPORT_FORMAT,
        "identifier": collection.identifier,
        "organization": view.organization,
        "catalog": view.catalog,
        "schema": view.schema.as_dict(),
        "schema_id": str(collection.schema_id) if collection.schema_id else None,
        "schema_override": collection.schema_override,
        "metadata": collection.metadata,
        "created_by": collection.created_by,
        "created_at": collection.created_at.isoformat(),
    }
    return canonical_bytes(document) + b"\n"


def _contains_nul(value: Any) -> bool:
    if isinstance(value, dict):
        return any("\x00" in key or _contains_nul(item) for key, item in value.items())
    if isinstance(value, list | tuple):
        return any(_contains_nul(item) for item in value)
    return isinstance(value, str) and "\x00" in value
