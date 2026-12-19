"""Only approved native registrations and safe descriptive fields cross this port."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, Protocol

if TYPE_CHECKING:
    from uuid import UUID

    from huron.core.lake.bindings.models import NativeTarget

__all__ = ["BrowseKind", "NativeDetail", "NativePage", "NativeReader", "Reader", "Registration"]

type BrowseKind = Literal["namespace", "iceberg", "icechunk"]


@dataclass(frozen=True, slots=True)
class NativePage:
    """One bounded upstream page. Its token never goes to a caller."""

    names: tuple[str, ...]
    token: str | None = None


@dataclass(frozen=True, slots=True)
class NativeDetail:
    """Metadata that a caller with current access can inspect."""

    name: str
    table_uuid: str | None = None
    format_version: int | None = None
    current_schema_id: int | None = None
    last_updated_ms: str | None = None
    current_snapshot_id: str | None = None


class NativeReader(Protocol):
    """Read the children of one native catalog or namespace without delegation."""

    async def listing(
        self, target: NativeTarget, kind: BrowseKind, limit: int, token: str | None
    ) -> NativePage:
        """Read a page of candidates, including entries with no detail access."""
        ...

    async def detail(
        self, target: NativeTarget, kind: BrowseKind, name: str
    ) -> NativeDetail | None:
        """Read the exact child, or return None if the service denies access."""
        ...


@dataclass(frozen=True, slots=True)
class Registration:
    """Operator approval of a local namespace and its individual native grants."""

    namespace_id: UUID
    target: NativeTarget
    icechunk: tuple[str, ...] = ()
    iceberg: tuple[tuple[str, str], ...] = ()
    verifier: NativeReader | None = None


@dataclass(frozen=True, slots=True)
class Reader:
    """One catalog's independent identity evidence and restricted reader."""

    catalog_id: UUID
    target: NativeTarget
    namespaces: tuple[Registration, ...]
    client: NativeReader
