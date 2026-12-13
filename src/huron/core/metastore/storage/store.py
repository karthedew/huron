"""The persistent and in-memory directory queues."""

from __future__ import annotations

from typing import TYPE_CHECKING

from huron.core.lake.errors import NameTaken
from huron.core.lake.storage.models import Directory
from huron.core.metastore.rows import unique

if TYPE_CHECKING:
    import uuid

    import asyncpg

    from huron.core.lake.storage.models import Profile
    from huron.core.metastore.memory import MemoryState
    from huron.core.metastore.rows import Db


class MemoryDirectories:
    """Transactional directory reservations in memory."""

    def __init__(self, state: MemoryState) -> None:
        self._rows = state.directories

    async def get(self, resource: uuid.UUID, *, lock: bool = False) -> Directory | None:
        """Serialized transactions already hold the lock."""
        return self._rows.get(resource)

    async def bindings(self) -> tuple[Directory, ...]:
        """Return all organization reservations."""
        return tuple(d for d in self._rows.values() if d.kind == "organization")

    async def insert(self, directory: Directory) -> None:
        """Keep both the profile and its paths exclusive."""
        d = directory
        if d.id in self._rows or any(
            (row.profile, row.path) == (d.profile, d.path)
            or (
                row.kind == d.kind == "organization"
                and (row.profile == d.profile or row.signature == d.signature)
            )
            for row in self._rows.values()
        ):
            raise NameTaken("this storage profile or path is already reserved")
        self._rows[d.id] = d

    async def pending(self, profile: Profile) -> Directory | None:
        """Return the oldest pending request."""
        return next(
            (
                d
                for d in self._rows.values()
                if d.profile == profile.name
                and d.signature == profile.signature
                and d.state == "pending"
            ),
            None,
        )

    async def update(self, directory: Directory) -> None:
        """Record an observed outcome."""
        self._rows[directory.id] = directory


class PostgresDirectories:
    """A queue on the same connection as every catalog change."""

    def __init__(self, connection: Db) -> None:
        self._db = connection

    async def get(self, resource: uuid.UUID, *, lock: bool = False) -> Directory | None:
        """Read a reservation and optionally serialize a state change."""
        sql = "select * from huron.directories where id=$1"
        return _directory(await self._db.fetchrow(sql + (" for update" if lock else ""), resource))

    async def bindings(self) -> tuple[Directory, ...]:
        """Return all organization reservations."""
        rows = await self._db.fetch("select * from huron.directories where kind='organization'")
        return tuple(d for row in rows if (d := _directory(row)) is not None)

    async def insert(self, directory: Directory) -> None:
        """Persist a reservation without calling the filesystem."""
        d = directory
        await unique(
            lambda: self._db.execute(
                "insert into huron.directories (id,organization_id,catalog_id,kind,"
                "profile,signature,path,state,parents) values($1,$2,$3,$4,$5,$6,$7,$8,$9)",
                d.id,
                d.organization_id,
                d.catalog_id,
                d.kind,
                d.profile,
                d.signature,
                d.path,
                d.state,
                list(d.parents),
            ),
            d.profile,
        )

    async def pending(self, profile: Profile) -> Directory | None:
        """Return one operation for the matching deployment identity."""
        return _directory(
            await self._db.fetchrow(
                "select * from huron.directories where profile=$1 and signature=$2"
                " and state='pending' order by id limit 1",
                profile.name,
                profile.signature,
            )
        )

    async def update(self, directory: Directory) -> None:
        """Keep the original path and identity binding fixed."""
        await self._db.execute(
            "update huron.directories set state=$2,inode=$3 where id=$1",
            directory.id,
            directory.state,
            str(directory.inode) if directory.inode is not None else None,
        )


def _directory(row: asyncpg.Record | None) -> Directory | None:
    if row is None:
        return None
    return Directory(
        row["id"],
        row["organization_id"],
        row["catalog_id"],
        row["kind"],
        row["profile"],
        row["signature"],
        row["path"],
        row["state"],
        tuple(row["parents"]),
        int(row["inode"]) if row["inode"] is not None else None,
    )
