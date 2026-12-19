"""PostgreSQL catalogs."""

from __future__ import annotations

from typing import TYPE_CHECKING

from huron.core.lake.catalogs.models import Catalog, CatalogView
from huron.core.lake.listing import ListOrder, Position
from huron.core.lake.schemas.models import SchemaRef
from huron.core.metastore.rows import Db, unique
from huron.core.metastore.sorting import ListingSql
from huron.pkg.errors import Conflict, NotFound

if TYPE_CHECKING:
    import uuid
    from collections.abc import Collection, Sequence


__all__ = ["PostgresCatalogs"]

_COLUMNS = (
    "id, organization_id, name, display_name, description, schema_id, version,"
    " created_at, created_by"
)


class PostgresCatalogs:
    """Catalogs in table ``huron.catalogs``."""

    def __init__(self, connection: Db) -> None:
        self._db = connection

    async def insert(self, catalog: Catalog) -> None:
        """Store a new catalog."""
        c = catalog
        status = await unique(
            lambda: self._db.execute(
                f"insert into huron.catalogs ({_COLUMNS})"
                " values ($1, $2, $3, $4, $5, $6, $7, $8, $9)",
                c.id,
                c.organization_id,
                c.name,
                c.display_name,
                c.description,
                c.schema_id,
                c.version,
                c.created_at,
                c.created_by,
            ),
            c.name,
        )
        if status != "INSERT 0 1":
            raise Conflict("could not create the catalog")

    async def get(self, catalog_id: uuid.UUID) -> Catalog | None:
        """The catalog with ``catalog_id``."""
        row = await self._db.fetchrow(
            f"select {_COLUMNS} from huron.catalogs where id = $1", catalog_id
        )
        return None if row is None else Catalog(**row)

    async def get_by_name(self, name: str) -> Catalog | None:
        """The catalog named ``name``."""
        row = await self._db.fetchrow(
            f"select {_COLUMNS} from huron.catalogs where name = $1", name
        )
        return None if row is None else Catalog(**row)

    async def list(
        self,
        organization_id: uuid.UUID | None,
        visible: tuple[Collection[uuid.UUID], Collection[uuid.UUID]] | None,
        after: Position,
        limit: int,
        ordering: ListOrder | None = None,
    ) -> Sequence[Catalog]:
        """Catalogs in the requested order."""
        orgs, ids = (None, None) if visible is None else (list(visible[0]), list(visible[1]))
        sorting = ListingSql(ordering or ListOrder(), 4)
        rows = await self._db.fetch(
            f"select {_COLUMNS} from huron.catalogs"
            " where ($1::uuid is null or organization_id = $1)"
            " and ($2::uuid[] is null or organization_id = any($2) or id = any($3::uuid[]))"
            + sorting.clause(),
            organization_id,
            orgs,
            ids,
            *sorting.values(after, limit),
        )
        return [Catalog(**row) for row in rows]

    async def update(self, catalog: Catalog) -> None:
        """Replace the stored row."""
        c = catalog
        status = await self._db.execute(
            "update huron.catalogs set display_name = $2, description = $3, schema_id = $4,"
            " version = $5 where id = $1",
            c.id,
            c.display_name,
            c.description,
            c.schema_id,
            c.version,
        )
        if status != "UPDATE 1":
            raise NotFound("catalog not found")

    async def delete(self, catalog_id: uuid.UUID) -> None:
        """Remove a catalog."""
        status = await self._db.execute("delete from huron.catalogs where id = $1", catalog_id)
        if status != "DELETE 1":
            raise NotFound("catalog not found")

    async def views(self, catalogs: Sequence[Catalog]) -> Sequence[CatalogView]:
        """Attach the owner, exact schema reference, namespace count and storage flag in order."""
        if not catalogs:
            return ()
        # Use the supplied assignment, including an uncommitted preview.
        rows = await self._db.fetch(
            """select o.name as owner, s.name, s.version, d.id is not null as storage,
                      (select count(*) from huron.namespaces where catalog_id = c.id) as total
               from unnest($1::uuid[], $2::uuid[], $3::uuid[])
                   with ordinality as c(id, owner, schema_id, position)
               join huron.organizations o on o.id = c.owner
               join huron.schemas s on s.id = c.schema_id
               left join huron.directories d on d.id = c.id
               order by c.position""",
            [c.id for c in catalogs],
            [c.organization_id for c in catalogs],
            [c.schema_id for c in catalogs],
        )
        return tuple(
            CatalogView(
                c,
                row["owner"],
                SchemaRef(c.schema_id, row["name"], row["version"]),
                row["total"],
                row["storage"],
            )
            for c, row in zip(catalogs, rows, strict=True)
        )

    async def namespace_count(self, catalog_id: uuid.UUID) -> int:
        """How many namespaces the catalog has."""
        count: int = await self._db.fetchval(
            "select count(*) from huron.namespaces where catalog_id = $1", catalog_id
        )
        return count
