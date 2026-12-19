"""PostgreSQL organizations."""

from __future__ import annotations

from typing import TYPE_CHECKING

from huron.core.lake.organizations.models import Organization
from huron.core.metastore.rows import Db, unique
from huron.pkg.errors import Conflict, NotFound

if TYPE_CHECKING:
    import uuid
    from collections.abc import Collection, Sequence

    from huron.core.security.rbac import Visibility

__all__ = ["PostgresOrganizations"]

_COLUMNS = "id, name, display_name, description, version, created_at, created_by"


class PostgresOrganizations:
    """Organizations in table ``huron.organizations``."""

    def __init__(self, connection: Db) -> None:
        self._db = connection

    async def insert(self, organization: Organization) -> None:
        """Store a new organization."""
        o = organization
        status = await unique(
            lambda: self._db.execute(
                f"insert into huron.organizations ({_COLUMNS}) values ($1, $2, $3, $4, $5, $6, $7)",
                o.id,
                o.name,
                o.display_name,
                o.description,
                o.version,
                o.created_at,
                o.created_by,
            ),
            o.name,
        )
        if status != "INSERT 0 1":
            raise Conflict("could not create the organization")

    async def update(self, organization: Organization) -> None:
        """Replace the display name, description and version of a stored organization."""
        status = await self._db.execute(
            "update huron.organizations set display_name = $2, description = $3, version = $4"
            " where id = $1",
            organization.id,
            organization.display_name,
            organization.description,
            organization.version,
        )
        if status != "UPDATE 1":
            raise NotFound("organization not found")

    async def get(self, organization_id: uuid.UUID) -> Organization | None:
        """The organization with ``organization_id``."""
        row = await self._db.fetchrow(
            f"select {_COLUMNS} from huron.organizations where id = $1", organization_id
        )
        return None if row is None else Organization(**row)

    async def get_by_name(self, name: str) -> Organization | None:
        """The organization named ``name``."""
        row = await self._db.fetchrow(
            f"select {_COLUMNS} from huron.organizations where name = $1", name
        )
        return None if row is None else Organization(**row)

    async def list(
        self, ids: Collection[uuid.UUID] | None, after: str | None, limit: int
    ) -> Sequence[Organization]:
        """Organizations sorted by name."""
        rows = await self._db.fetch(
            f"select {_COLUMNS} from huron.organizations"
            " where ($1::uuid[] is null or id = any($1))"
            " and ($2::text is null or name > $2) order by name limit $3",
            None if ids is None else list(ids),
            after,
            limit,
        )
        return [Organization(**row) for row in rows]

    async def visible_page(
        self, visible: Visibility, after: str | None, limit: int
    ) -> Sequence[tuple[Organization, int]]:
        """Count visible catalogs only for the organizations on this page."""
        rows = await self._db.fetch(
            f"""select page.*, (
                   select count(*) from huron.catalogs c where c.organization_id = page.id
                   and ($1::uuid[] is null or page.id = any($4::uuid[]) or c.id = any($5::uuid[]))
                ) as total
                from (select {_COLUMNS} from huron.organizations
                      where ($1::uuid[] is null or id = any($1))
                      and ($2::text is null or name > $2) order by name limit $3) page
                order by page.name""",
            None if visible.everything else list(visible.organization_ids),
            after,
            limit,
            list(visible.managed_organization_ids),
            list(visible.catalog_ids),
        )
        result = []
        for row in rows:
            values = dict(row)
            count = values.pop("total")
            result.append((Organization(**values), count))
        return result

    async def delete(self, organization_id: uuid.UUID) -> None:
        """Remove an organization."""
        status = await self._db.execute(
            "delete from huron.organizations where id = $1", organization_id
        )
        if status != "DELETE 1":
            raise NotFound("organization not found")

    async def visible_catalog_counts(
        self, ids: Collection[uuid.UUID], visible: Visibility
    ) -> dict[uuid.UUID, int]:
        """Count visible catalogs by requested organization, omitting zero counts."""
        if not ids:
            return {}
        rows = await self._db.fetch(
            """select organization_id, count(*) as total
               from huron.catalogs where organization_id = any($1::uuid[])
                 and ($2 or organization_id = any($3::uuid[]) or id = any($4::uuid[]))
               group by organization_id""",
            list(ids),
            visible.everything,
            list(visible.managed_organization_ids),
            list(visible.catalog_ids),
        )
        return {row["organization_id"]: row["total"] for row in rows}

    async def catalog_count(self, organization_id: uuid.UUID) -> int:
        """How many catalogs the organization has."""
        count: int = await self._db.fetchval(
            "select count(*) from huron.catalogs where organization_id = $1", organization_id
        )
        return count
