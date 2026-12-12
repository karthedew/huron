"""One managed directory per resource. Unbound resources have no row."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    import uuid


@dataclass(frozen=True, slots=True)
class Profile:
    """The stable storage identity visible to Huron."""

    name: str
    signature: str
    writer_group: str


@dataclass(frozen=True, slots=True)
class Directory:
    """A durable request and the observed ancestry on an isolated volume."""

    id: uuid.UUID
    organization_id: uuid.UUID
    catalog_id: uuid.UUID | None
    kind: str
    profile: str
    signature: str
    path: str
    state: str = "pending"
    parents: tuple[int, ...] = ()
    inode: int | None = None

    @property
    def mode(self) -> int:
        """Set the group write bit only on a collection root."""
        return 0o2770 if self.kind == "collection" else 0o2750


class DirectoryStore(Protocol):
    """Transaction-local directory requests. A resource ID also identifies the operation."""

    async def get(self, resource: uuid.UUID, *, lock: bool = False) -> Directory | None:
        """Read the directory for a resource."""
        ...

    async def bindings(self) -> tuple[Directory, ...]:
        """Return all organization reservations for startup validation."""
        ...

    async def insert(self, directory: Directory) -> None:
        """Reserve a new path for the lifetime of the resource."""
        ...

    async def pending(self, profile: Profile) -> Directory | None:
        """Return the next pending directory for this owner."""
        ...

    async def update(self, directory: Directory) -> None:
        """Record the outcome on an existing, locked row."""
        ...


class Owner(Protocol):
    """The one fenced owner of one deployment volume."""

    def prepare(self, directory: Directory) -> int:
        """Create or verify the directory and return its inode."""
        ...
