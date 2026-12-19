"""Recover lexical projections separately from published collection embeddings."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from huron.core.metastore.postgres import lock_key

if TYPE_CHECKING:
    import uuid

    from huron.core.metastore.rows import Db


@dataclass(frozen=True, slots=True)
class Job:
    """A lease is valid only while the same source version and token remain."""

    id: uuid.UUID
    version: int
    lease: uuid.UUID
    text: str


class IndexQueue:
    """Claim briefly, release locks during inference, then verify the lease again."""

    def __init__(self, db: Db) -> None:
        self._db = db

    async def claim(self) -> Job | None:
        """Recover an abandoned job after one minute. Skip other workers' locks."""
        row = await self._db.fetchrow(_CLAIM)
        return Job(**row) if row else None

    async def retry(self, job: Job) -> bool:
        """Delay a failed lease for up to five minutes without delaying newer work."""
        result = await self._db.execute(
            """update huron.search_jobs set lease=null,
               next_attempt=now()+least(300,power(2,least(attempts,9)))*interval '1 second'
               where id=$1 and version=$2 and lease=$3""",
            job.id,
            job.version,
            job.lease,
        )
        return result == "UPDATE 1"

    async def complete(self, job: Job, model: str, vector: tuple[float, ...]) -> bool:
        """Install a compatible result once. A stale, removed or superseded job does nothing."""
        async with self._db.transaction():
            await self._lock_catalogs("collection", [job.id])
            row = await self._db.fetchrow(
                _COMPLETE, job.id, job.version, job.lease, model, list(vector)
            )
        return row is not None

    async def rebuild(self, batch_size: int = 500) -> int:
        """Reproject all current descriptions and collections, including drafts, in PostgreSQL."""
        if not 1 <= batch_size <= 10000:
            raise ValueError("choose a batch size between 1 and 10000")
        count = 0
        for kind in ("asset", "collection"):
            after = None
            while batch := await self._db.fetch(_BATCH.format(kind=kind), after, batch_size):
                ids = [row["id"] for row in batch]
                async with self._db.transaction():
                    await self._lock_catalogs(kind, ids)
                    # Order this repair with the independent source invalidator.
                    await self._db.execute(_LOCK, kind, ids)
                    await self._project(kind, ids)
                count += len(ids)
                after = ids[-1]
        return count

    async def repair(self) -> bool:
        """Repair one batch of missed lexical writes without contacting the model."""
        for kind in ("asset", "collection"):
            rows = await self._db.fetch(
                "select id from huron.search_pending where kind=$1 order by id limit 500", kind
            )
            if rows:
                return await self._repair(kind, [row["id"] for row in rows])
        return False

    async def reindex(self, batch_size: int = 500) -> int:
        """Rebuild lexical rows, invalidate leases and return the number of embedding jobs."""
        await self.rebuild(batch_size)
        after = None
        count = 0
        while batch := await self._db.fetch(_PUBLISHED, after, batch_size):
            ids = [row["id"] for row in batch]
            async with self._db.transaction():
                await self._lock_catalogs("collection", ids)
                count += len(await self._db.fetch(_REINDEX, ids))
            after = ids[-1]
        return count

    async def _lock_catalogs(self, kind: str, ids: list[uuid.UUID]) -> None:
        # A schema edit can hold the catalog's revision while visiting the next
        # collection. Take the same catalog locks, in UUID order, before any
        # row locks. Include the old catalog for orphaned projections.
        owners = await self._db.fetch(
            f"select catalog_id from huron.{kind}s where id=any($1::uuid[]) "
            "union select catalog_id from huron.search_documents "
            "where kind=$2 and id=any($1::uuid[]) and catalog_id is not null order by 1",
            ids,
            kind,
        )
        await self._db.executemany(
            "select pg_advisory_xact_lock($1)",
            [(lock_key("catalog", row["catalog_id"]),) for row in owners],
        )

    async def _repair(self, kind: str, ids: list[uuid.UUID]) -> bool:
        async with self._db.transaction():
            await self._lock_catalogs(kind, ids)
            remaining = await self._db.fetch(
                "select id from huron.search_pending where kind=$1 and id=any($2::uuid[]) "
                "order by id for update skip locked",
                kind,
                ids,
            )
            if remaining:
                await self._project(kind, [row["id"] for row in remaining])
            return bool(remaining)

    async def _project(self, kind: str, ids: list[uuid.UUID]) -> None:
        await self._db.execute(
            "delete from huron.search_documents where kind=$1 and id=any($2::uuid[])", kind, ids
        )
        await self._db.execute(
            f"insert into huron.search_documents select * from huron.{kind}_projection "
            "where id=any($1::uuid[])",
            ids,
        )
        await self._db.execute(
            "delete from huron.search_pending where kind=$1 and id=any($2::uuid[])", kind, ids
        )


# Include pending deletions and orphaned rows after an offline restore. Bound each
# arm so a small batch never sorts the full catalog.
_BATCH = """
    (select id from huron.{kind}s where ($1::uuid is null or id>$1)
      order by id limit $2)
    union
    (select id from huron.search_pending where kind='{kind}' and ($1::uuid is null or id>$1)
      order by id limit $2)
    union
    (select id from huron.search_documents where kind='{kind}' and ($1::uuid is null or id>$1)
      order by id limit $2)
    order by id limit $2
"""
_LOCK = """
    insert into huron.search_pending(kind,id)
    select $1,id from unnest($2::uuid[]) id order by id
    on conflict (kind,id) do update set id=excluded.id
"""

# No document, label list, grants or arbitrary JSON leaves PostgreSQL. Even within
# the allowlist, accept primitive strings only and bound every field before transport.
_CLAIM = """
    with pending as (
      select id from huron.search_jobs where next_attempt<=now()
      order by next_attempt,id limit 1 for update skip locked
    ), job as (
      update huron.search_jobs set lease=gen_random_uuid(),attempts=attempts+1,
        next_attempt=now()+interval '60 seconds'
      where id in (select id from pending) returning id,version,lease
    )
    select j.id,j.version,j.lease,concat_ws(chr(10),c.identifier,
       left(huron.search_text(c.metadata->'title'),512),
       left(huron.search_text(c.metadata->'description'),4096),
       left((select string_agg(huron.search_text(item),' ' order by ord)
             from jsonb_array_elements(case when jsonb_typeof(c.metadata->'keywords')='array'
               then c.metadata->'keywords' else '[]'::jsonb end)
               with ordinality as t(item,ord) where ord<=64),1024),
       left(huron.search_text(c.metadata->'instrument'),256),
       left(huron.search_text(c.metadata->'mission'),256)) as text
    from job j join huron.collections c on c.id=j.id and c.version=j.version
    where c.state<>'draft'
"""

# Take the source lock before the job lock, in the same order as the write trigger.
_COMPLETE = """
    with current_source as (
      select id,catalog_id from huron.collections where id=$1 and version=$2
      and state<>'draft' for update
    ), saved as (
      update huron.search_jobs j set embedding=$5::real[],model=$4,next_attempt=null,lease=null
      from current_source c where j.id=c.id and j.version=$2 and j.lease=$3
      returning c.catalog_id
    )
    update huron.search_revisions set semantic=gen_random_uuid()
    where kind='collection' and not draft and owner in (select catalog_id from saved)
    returning owner
"""

_PUBLISHED = """
    select id from huron.collections where ($1::uuid is null or id>$1) and state<>'draft'
    order by id limit $2
"""
_REINDEX = """
    with batch as (
      select c.id,c.catalog_id,c.version from huron.collections c
      where c.id=any($1::uuid[]) and c.state<>'draft'
      order by c.id for update
    ), queued as (
      insert into huron.search_jobs(id,version,queued_at,next_attempt)
      select id,version,now(),now() from batch
      on conflict (id) do update set version=excluded.version,queued_at=now(),next_attempt=now(),
          attempts=0,lease=null,model=null,embedding=null
    ), changed as (
      update huron.search_revisions set semantic=gen_random_uuid()
      where kind='collection' and not draft and owner in (select catalog_id from batch)
    )
    select id from batch order by id
"""
