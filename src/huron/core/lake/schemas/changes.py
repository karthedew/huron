"""Compare resolved schema versions without confusing a parent with a previous version."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from huron.pkg.canonical import canonical_bytes


@dataclass(frozen=True, slots=True)
class Change:
    """One field or document rule, with bounded values for review."""

    path: str
    action: str
    before: str
    after: str


@dataclass(frozen=True, slots=True)
class Comparison:
    """Version numbers and a bounded record of changes to resolved constraints."""

    previous: int | None
    current: int
    items: tuple[Change, ...]
    truncated: bool = False


@dataclass(frozen=True, slots=True)
class SchemaPreview:
    """Proposed rules, changes and direct references that stay on the latest version."""

    resolved: dict[str, Any]
    comparison: Comparison
    latest_id: str | None
    catalogs: int
    pins: int
    children: int


def compare(previous: int, current: int, old: dict[str, Any], new: dict[str, Any]) -> Comparison:
    """Compare top-level fields, their constraints and the remaining document rules."""
    before, after = _rules(old), _rules(new)
    items: list[Change] = []
    for key in sorted(before.keys() | after.keys()):
        a = canonical_bytes(before[key]) if key in before else b""
        b = canonical_bytes(after[key]) if key in after else b""
        if a == b:
            continue
        if len(items) == 200:
            return Comparison(previous, current, tuple(items), True)
        action = "Added" if not a else "Removed" if not b else "Changed"
        items.append(Change(_short(key), action, _short(a.decode()), _short(b.decode())))
    return Comparison(previous, current, tuple(items))


def _short(text: str) -> str:
    return text if len(text) <= 1000 else text[:999] + "…"


def _rules(document: dict[str, Any]) -> dict[str, Any]:
    result = {
        "/" + _escape(k): v for k, v in document.items() if k not in {"properties", "required"}
    }
    for name, field in document.get("properties", {}).items():
        result["/properties/" + _escape(name)] = field
    for name in document.get("required", []):
        result["/required/" + _escape(name)] = True
    return result


def _escape(value: str) -> str:
    return value.replace("~", "~0").replace("/", "~1")
