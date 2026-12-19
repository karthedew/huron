"""In-memory organizations."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from huron.core.lake.errors import NameTaken
from huron.pkg.errors import NotFound

if TYPE_CHECKING:
    import uuid
    from collections.abc import Collection, Sequence

    from huron.core.lake.organizations.models import Organization
    from huron.core.metastore.memory import MemoryState
    from huron.core.security.rbac import Visibility

__all__ = ["MemoryOrganizations"]


class MemoryOrganizations:
    """Organizations in a :class:`MemoryState`."""

    def __init__(self, state: MemoryState) -> None:
        self._state = state

    async def insert(self, organization: Organization) -> None:
        """Store a new organization."""
        if organization.id in self._state.organizations or any(
            o.name == organization.name for o in self._state.organizations.values()
        ):
            raise NameTaken(
                f"organization {organization.name!r} exists", {"name": organization.name}
            )
        self._state.organizations[organization.id] = organization

    async def update(self, organization: Organization) -> None:
        """Replace the display name, description and version of a stored organization."""
        stored = self._state.organizations.get(organization.id)
        if stored is None:
            raise NotFound("organization not found")
        self._state.organizations[organization.id] = replace(
            stored,
            display_name=organization.display_name,
            description=organization.description,
            version=organization.version,
        )

    async def get(self, organization_id: uuid.UUID) -> Organization | None:
        """The organization with ``organization_id``."""
        return self._state.organizations.get(organization_id)

    async def get_by_name(self, name: str) -> Organization | None:
        """The organization named ``name``."""
        return next((o for o in self._state.organizations.values() if o.name == name), None)

    async def list(
        self, ids: Collection[uuid.UUID] | None, after: str | None, limit: int
    ) -> Sequence[Organization]:
        """Organizations sorted by name."""
        rows = sorted(self._state.organizations.values(), key=lambda o: o.name)
        rows = [
            o for o in rows if (ids is None or o.id in ids) and (after is None or o.name > after)
        ]
        return rows[:limit]

    async def visible_page(
        self, visible: Visibility, after: str | None, limit: int
    ) -> Sequence[tuple[Organization, int]]:
        """List visible organizations and their visible catalog counts, in name order."""
        ids = None if visible.everything else visible.organization_ids
        rows = await self.list(ids, after, limit)
        counts = await self.visible_catalog_counts([org.id for org in rows], visible)
        return [(org, counts.get(org.id, 0)) for org in rows]

    async def delete(self, organization_id: uuid.UUID) -> None:
        """Remove an organization."""
        if self._state.organizations.pop(organization_id, None) is None:
            raise NotFound("organization not found")

    async def visible_catalog_counts(
        self, ids: Collection[uuid.UUID], visible: Visibility
    ) -> dict[uuid.UUID, int]:
        """Count visible catalogs by requested organization, omitting zero counts."""
        counts: dict[uuid.UUID, int] = {}
        wanted = set(ids)
        for catalog in self._state.catalogs.values():
            owner = catalog.organization_id
            if owner in wanted and (
                visible.everything
                or owner in visible.managed_organization_ids
                or catalog.id in visible.catalog_ids
            ):
                counts[owner] = counts.get(owner, 0) + 1
        return counts

    async def catalog_count(self, organization_id: uuid.UUID) -> int:
        """How many catalogs the organization has."""
        return sum(1 for c in self._state.catalogs.values() if c.organization_id == organization_id)
